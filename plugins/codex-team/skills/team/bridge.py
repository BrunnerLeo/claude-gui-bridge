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
import tempfile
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


class UntrustedProject(RuntimeError):
    pass


class TurnError(RuntimeError):
    def __init__(self, message, session=None):
        super().__init__(message)
        self.session = session


def project_root(project=None):
    """Use a declared workspace boundary, never infer it from a parent checkout."""
    cwd = Path.cwd().resolve()
    selected = project if project is not None else os.environ.get('CLAUDE_PROJECT_DIR')
    if selected is None or (project is None and selected == ''):
        return cwd
    if not selected:
        raise ValueError('--project requires a directory')
    source = '--project' if project is not None else 'CLAUDE_PROJECT_DIR'
    try:
        root = Path(selected).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f'{source} must name an existing project directory') from error
    if not root.is_dir() or not cwd.is_relative_to(root):
        raise ValueError(f'{source} must be the current directory or an ancestor. '
                         'Pass --project with the intended project root.')
    return root


def valid_id(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value.lower():
        raise ValueError('Invalid session UUID')
    return value.lower()


def saved_session(path, identity):
    try:
        state = json.loads(path.read_text())
        if not isinstance(state, dict) or any(state.get(k) != v for k, v in identity.items()):
            raise ValueError('Unexpected state metadata')
        return valid_id(state.get('session'))
    except (ValueError, RecursionError) as error:
        raise ValueError('Invalid, mismatched or legacy session state. Inspect it or use --new.') from error


def save_session(path, identity, session):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            json.dump(dict(identity, session=session), tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def reported_session(output):
    # Recover an ID even from a partial JSONL stream or failed CLI exit.
    if output.lstrip().startswith('{') and '\n' in output.strip():
        try:
            result = json.loads(output)
            if isinstance(result, dict) and 'session_id' in result:
                return valid_id(result['session_id'])
        except (ValueError, RecursionError):
            pass
    for line in output.splitlines():
        try:
            event = json.loads(line)
            if isinstance(event, dict):
                key = 'thread_id' if event.get('type') == 'thread.started' else 'session_id'
                return valid_id(event.get(key))
        except (ValueError, RecursionError):
            continue
    return None


# A separate process holds the inherited flock while waiting for the CLI.
# Even a CLI that closes unknown descriptors cannot drop this lock.
GUARD = """import subprocess, sys
try:
    sys.exit(subprocess.call(sys.argv[1:], close_fds=True))
except OSError as exc:
    sys.exit(str(exc))
"""


def run(args, data, timeout, lock_fd=None):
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
        inherited = () if lock_fd is None else (lock_fd,)
        if inherited:
            args = [sys.executable, '-I', '-S', '-c', GUARD, *args]
        child = subprocess.Popen(args, text=True, errors='replace', pass_fds=inherited,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=True,
                                 env=dict(os.environ, TEAM_BRIDGE_ACTIVE='1'))
        with child:
            if cancelled:
                stop()
            try:
                out, err = child.communicate(data, timeout=timeout)
            except subprocess.TimeoutExpired as error:
                stop()
                out = (error.stdout or b'').decode(errors='replace')
            except BaseException:
                stop()
                raise
            if cancelled:
                child.wait()
                raise TurnError('Interrupted. Inspect session and worktree before retrying.', reported_session(out))
            if child.returncode:
                message = err.strip()[-1200:] or f'CLI exited with status {child.returncode}'
                if not out.strip() and 'not inside a trusted directory' in err.lower():
                    raise UntrustedProject(
                        'Codex requires a trusted project. Run the bridge inside a trusted '
                        'Git checkout or open this folder in Codex and review its trust prompt.')
                raise TurnError(message, reported_session(out))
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
        if not isinstance(result, dict):
            raise ValueError('Expected a Claude result object')
        if result.get('is_error') or result.get('permission_denials'):
            raise RuntimeError('Claude failed or requires approval')
        session, reply = result.get('session_id'), result.get('result')
    else:
        events = [json.loads(line) for line in output.splitlines() if line.strip()]
        messages, sessions = [], []
        for event in events:
            if not isinstance(event, dict) or not isinstance(event.get('type'), str):
                raise ValueError('Invalid Codex event')
            kind = event['type']
            if kind == 'thread.started':
                sessions.append(valid_id(event.get('thread_id')))
            if 'item' in event or kind.startswith('item.'):
                item = event.get('item')
                if not isinstance(item, dict) or not isinstance(item.get('type'), str):
                    raise ValueError('Invalid Codex item')
                if mode == 'ask' and item['type'] not in ('agent_message', 'reasoning'):
                    raise RuntimeError('Unexpected activity in ask mode. Inspect the thread before retrying.')
                if (kind == 'item.completed' and item['type'] == 'agent_message'
                        and item.get('phase') in (None, 'final_answer')):
                    messages.append(item.get('text'))
        if not events or events[-1]['type'] != 'turn.completed' or len(sessions) != 1:
            raise RuntimeError('No unambiguous completed Codex turn')
        session, reply = sessions[0], messages[-1] if messages else None
    if not isinstance(reply, str) or not reply.strip():
        raise ValueError('Expected a nonempty text reply')
    return valid_id(session), reply


def check_auth(binary, target):
    if target == 'claude':
        auth = subprocess.run([binary, 'auth', 'status'], capture_output=True, text=True, timeout=20)
        info = json.loads(auth.stdout or '{}')
        if auth.returncode or not isinstance(info, dict) or info.get('loggedIn') is not True:
            raise RuntimeError('Claude CLI login unavailable. Sign in or request explicit user approval for Desktop.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['doctor', 'ask', 'review', 'edit'])
    parser.add_argument('--project', metavar='DIR',
                        help='Session and lock root containing the working directory '
                             '(default: CLAUDE_PROJECT_DIR, then current directory)')
    parser.add_argument('--channel', default='team')
    parser.add_argument('--new', action='store_true')
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('--target', choices=['claude','codex'], default=TARGET)
    args = parser.parse_args()
    target = args.target
    if os.environ.get('TEAM_BRIDGE_ACTIVE'):
        raise RuntimeError('Nested handoff blocked')
    binary = executable(target)
    root = project_root(args.project)
    if args.mode == 'doctor':
        check_auth(binary, target)
        return dict(project=str(root), binary=binary, version=run([binary,'--version'], '', 20).strip())
    prompt = sys.stdin.read().strip()
    if not prompt or args.timeout < 1:
        raise ValueError('Provide a task on stdin and a positive timeout')
    store = Path.home() / '.local/state/claude-codex-team'
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    project = hashlib.sha256(os.fsencode(root)).hexdigest()
    # Keep read-only and editing sessions separate so access cannot carry over.
    key = hashlib.sha256(json.dumps([project,target,args.channel,args.mode]).encode()).hexdigest()
    path = store / (key + '.json')
    identity = dict(project=str(root), target=target, channel=args.channel, mode=args.mode)
    with (store / (project + '.lock')).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another bridge turn is running in this project')
        previous = saved_session(path, identity) if path.exists() and not args.new else None
        check_auth(binary, target)
        scope = {'ask':'Answer from supplied context only. Do not use tools.',
                 'review':'Review only. Do not change files. Re-read relevant files this turn. Never rely on earlier file contents.',
                 'edit':'Edit only the requested files. Report changed files and checks.'}[args.mode]
        task = (f'Peer request from {"Claude" if target=="codex" else "Codex"}. {scope} '
                'Do not delegate, invoke a bridge, push, approve requests or change permissions. '
                'Return blockers to the user.\n\n' + prompt)
        # Retire an ask pointer before launch. Only a verified reply can restore
        # it, even if the bridge dies before parsing or cannot write new state.
        quarantine = None
        if previous and args.mode == 'ask':
            quarantine = path.with_suffix(f'.{uuid.uuid4().hex}.quarantine')
            path.replace(quarantine)
        session = previous
        try:
            output = run(command(binary, target, args.mode, previous), task, args.timeout,
                         lock_fd=lock.fileno())
            session = reported_session(output) or previous
            session, reply = parse(target, output, args.mode)
            if previous and previous != session:
                raise RuntimeError('Unexpected session change.')
            save_session(path, identity, session)
        except UntrustedProject:
            if quarantine:
                quarantine.replace(path)
            raise
        except (RuntimeError, ValueError, OSError, RecursionError, subprocess.SubprocessError) as error:
            session = getattr(error, 'session', None) or session
            message = f'{error} Work may already exist. Inspect the session and worktree before retrying.'
            if quarantine:
                message += ' Saved ask pointer quarantined.'
            if previous:
                message += ' Use --new if a fresh conversation is needed.'
            raise TurnError(message, session) from error
        if quarantine:
            try:
                quarantine.unlink()
            except OSError:
                pass  # An inactive pointer cannot be resumed.
        return dict(session=session,reply=reply,channel=args.channel,mode=args.mode)


if __name__ == '__main__':
    response = dict(request_id=str(uuid.uuid4()), status='ok')
    try:
        response.update(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        if isinstance(error, TurnError) and error.session:
            response['session'] = error.session
        response.update(status='error',error=str(error) or 'Invalid CLI response')
    print(json.dumps(response,ensure_ascii=False))
    sys.exit(int(response['status'] != 'ok'))
