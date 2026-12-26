"""Compare local skill sizes with v0.2.3. Optional dev dependency: tiktoken.

No provider calls. tiktoken may download the public encoding on first use.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def compare_patches(tip, limit, count, row):
    """Run the shipped patch compactor over committed changes. Never send text."""
    spec = importlib.util.spec_from_file_location('bridge', ROOT/'plugins/claude-code-gui/skills/team/bridge.py')
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    commits = subprocess.check_output(['git','rev-list','--first-parent','--max-count='+str(limit),
                                      '--end-of-options',tip,'--','plugins'],cwd=ROOT,text=True)
    before = after = 0
    for ref in commits.splitlines():
        scope = [ref+'^',ref,'--','plugins']
        full = subprocess.check_output(['git','diff','--no-ext-diff','--no-textconv','--no-color',
                                        *scope],cwd=ROOT)
        patch = subprocess.check_output([*bridge.DIFF_COMMAND,*scope],cwd=ROOT)
        old, new = count(full), count(bridge.compact_changes(patch).encode())
        before += old
        after += new
        row('plugin diff '+ref[:8],old,new)
    if before:
        row('all plugin diffs',before,after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='HEAD', help='Git revision to compare with the working tree')
    parser.add_argument('--bytes', action='store_true', help='Compare bytes without tiktoken')
    parser.add_argument('--history',type=int,default=0,help='Benchmark this many recent plugin changes')
    parser.add_argument('--tip',default='HEAD',help='Last plugin commit for --history')
    args = parser.parse_args()
    if args.bytes:
        count = len
        unit = 'bytes'
    else:
        try:
            import tiktoken
        except ImportError:
            parser.error('Install tiktoken in a development environment or use --bytes')
        enc = tiktoken.get_encoding('o200k_base')
        unit = enc.name + ' tokens'
        def count(data):
            return len(enc.encode(data.decode('utf-8'), disallowed_special=()))

    def row(label, old, new):
        print(f'{label:<35} {old:>6} {new:>6} {(old-new)/old:>7.1%}')

    print(f'{unit:<35} {"base":>6} {"local":>6} {"saved":>7}')
    before = after = 0
    for skill in sorted(ROOT.glob('plugins/*/skills/*/SKILL.md')):
        path = skill.relative_to(ROOT)
        base = subprocess.check_output(['git', 'show', f'{args.base}:{path.as_posix()}'], cwd=ROOT)
        old, new = count(base), count(skill.read_bytes())
        row('/'.join((path.parts[1],path.parts[3])), old, new)
        before += old
        after += new
    row('all skill files', before, after)
    # Identical example reply, synthetic UUIDs. No user messages or account data.
    reply = 'LINK023'
    sample = dict(request_id='79a81727-b8a5-4131-92e1-a07c485535f8',status='ok',
                  session='7d358cf1-8561-4142-8ea1-b01e3d455ac9',reply=reply,
                  channel='efficiency023',mode='ask')
    row('example JSON vs quiet reply', count(json.dumps(sample).encode()), count(reply.encode()))
    if args.history > 0:
        compare_patches(args.tip,args.history,count,row)


if __name__ == '__main__':
    main()
