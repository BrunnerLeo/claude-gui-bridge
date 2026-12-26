"""Compare local skill sizes with v0.2.3. Optional dev dependency: tiktoken.

No provider calls. tiktoken may download the public encoding on first use.
"""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='HEAD', help='Git revision to compare with the working tree')
    parser.add_argument('--bytes', action='store_true', help='Compare bytes without tiktoken')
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


if __name__ == '__main__':
    main()
