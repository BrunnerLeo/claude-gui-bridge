"""One bounded turn with the other agent. Python 3.9+, macOS/Linux."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import uuid

TARGET = 'codex' if (Path(__file__).resolve().parents[2] / '.claude-plugin').is_dir() else 'claude'


def executable(target):
    home = Path.home()
    found = shutil.which(target)
    if found:
        return found
    choices = [home / '.local/bin' / target, Path('/opt/homebrew/bin') / target]
    if target == 'claude':
        root = home / 'Library/Application Support/Claude/claude-code'
        choices.extend(sorted(root.glob('*/*/claude.app/Contents/MacOS/claude'),
                              key=lambda p: p.stat().st_mtime, reverse=True))
    else:
        choices.append(Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'))
    for path in choices:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise RuntimeError(f'{target} CLI unavailable')


def run(args, data, timeout):
    # Install before spawning. A signal during Popen is handled as soon as
    # the process group ID is available, without interrupting Popen itself.
    child = None
    cancelled = False

    def stop(*_):
        nonlocal cancelled
        cancelled = True
        if child is not None and child.returncode is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    handlers = {sig: signal.signal(sig, stop) for sig in
                (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        child = subprocess.Popen(args, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=True,
                                 env=dict(os.environ, TEAM_BRIDGE_ACTIVE='1'))
        with child:
            if cancelled:
                stop()
            try:
                out, err = child.communicate(data, timeout=timeout)
            except subprocess.TimeoutExpired:
                stop()
            except BaseException:
                stop()
                raise
            if cancelled:
                child.wait()
                raise RuntimeError('Interrupted. Inspect session and worktree before retrying.')
            if child.returncode:
                raise RuntimeError((err.strip() or out.strip() or 'CLI failed')[-1200:])
            return out
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def command(binary, target, mode, session):
    if target == 'codex':
        args = [binary, 'exec', '--ignore-user-config',
                '-c', 'features.apps=false', '-c', 'features.plugins=false',
                '--sandbox', 'workspace-write' if mode == 'edit' else 'read-only',
                '--json']
        # --no-subagents itself is only valid for a fresh local thread.
        args += ['--disable', 'multi_agent', '--disable', 'multi_agent_v2']
        if mode == 'ask':
            args += ['--web-search', 'disabled']
            for feature in ('shell_tool', 'unified_exec', 'view_image', 'image_generation'):
                args += ['--disable', feature]
        return args + (['resume', session] if session else ['--no-subagents']) + ['-']
    tools = {'ask': '', 'review': 'Read,Glob,Grep', 'edit': 'Read,Glob,Grep,Edit,Write'}[mode]
    args = [binary, '-p', '--restricted', '--strict-mcp-config', '--output-format', 'json',
            '--permission-mode', 'dontAsk', '--tools', tools]
    if tools:
        args += ['--allowedTools', tools]
    return args + (['--resume', session] if session else [])


def parse(target, output, mode=None):
    if target == 'claude':
        result = json.loads(output)
        if result.get('is_error') or result.get('permission_denials'):
            raise RuntimeError(result.get('result') or 'Claude failed or requires approval')
        session, reply = result['session_id'], result['result']
    else:
        events = [json.loads(line) for line in output.splitlines() if line.strip()]
        if not events or events[-1]['type'] != 'turn.completed':
            raise RuntimeError('No completed Codex turn')
        session = next(e['thread_id'] for e in events if e['type'] == 'thread.started')
        if mode == 'ask' and any(e.get('item', {}).get('type') not in
                                 (None, 'agent_message', 'reasoning') for e in events):
            raise RuntimeError('Unexpected activity in ask mode. Inspect the thread before retrying.')
        messages = [e['item'] for e in events if e['type'] == 'item.completed'
                    and e['item']['type'] == 'agent_message']
        reply = next((m['text'] for m in reversed(messages)
                      if m.get('phase') in (None, 'final_answer')), '')
    if not reply.strip():
        raise RuntimeError('Empty answer')
    return str(uuid.UUID(session)), reply


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['doctor', 'ask', 'review', 'edit'])
    parser.add_argument('--channel', default='team')
    parser.add_argument('--new', action='store_true')
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('--target', choices=['claude','codex'], default=TARGET)
    args = parser.parse_args()
    target = args.target
    if os.environ.get('TEAM_BRIDGE_ACTIVE'):
        raise RuntimeError('Nested handoff blocked')
    binary = executable(target)
    if target == 'claude':
        auth = subprocess.run([binary, 'auth', 'status'], capture_output=True, text=True, timeout=20)
        if not json.loads(auth.stdout or '{}').get('loggedIn'):
            raise RuntimeError('Claude CLI signed out. Use control-claude in Desktop.')
    if args.mode == 'doctor':
        return dict(binary=binary, version=run([binary,'--version'], '', 20).strip())
    prompt = sys.stdin.read().strip()
    if not prompt or args.timeout < 1:
        raise ValueError('Provide a task on stdin and a positive timeout')
    root = Path.cwd().resolve()
    store = Path.home() / '.local/state/claude-codex-team'
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    project = hashlib.sha256(os.fsencode(root)).hexdigest()
    # Keep read-only and editing sessions separate so access cannot carry over.
    key = hashlib.sha256(json.dumps([project,target,args.channel,args.mode]).encode()).hexdigest()
    path = store / (key + '.json')
    with (store / (project + '.lock')).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another bridge turn is running in this directory')
        previous = json.loads(path.read_text())['session'] if path.exists() and not args.new else None
        scope = {'ask':'Answer from supplied context only. Do not use tools.',
                 'review':'Review only. Do not change files. Re-read relevant files this turn. Never rely on earlier file contents.',
                 'edit':'Edit only the requested files. Report changed files and checks.'}[args.mode]
        task = (f'Peer request from {"Claude" if target=="codex" else "Codex"}. {scope} '
                'Do not delegate, invoke a bridge, push, approve requests or change permissions. '
                'Return blockers to the user.\n\n' + prompt)
        try:
            output = run(command(binary,target,args.mode,previous), task, args.timeout)
            session, reply = parse(target,output,args.mode)
        except RuntimeError as error:
            if previous:
                raise RuntimeError(f'{error} Check the existing thread for partial work. '
                                   'If unavailable, use --new for a fresh conversation.') from error
            raise
        if previous and previous != session:
            raise RuntimeError('Unexpected session change. Inspect before retrying.')
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(session=session)))
        tmp.replace(path)
        return dict(session=session,reply=reply,channel=args.channel,mode=args.mode)


if __name__ == '__main__':
    response = dict(request_id=str(uuid.uuid4()), status='ok')
    try:
        response.update(main())
    except (OSError, RuntimeError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
        response.update(status='error',error=str(error) or 'Invalid CLI response')
    print(json.dumps(response,ensure_ascii=False))
    sys.exit(int(response['status'] != 'ok'))
