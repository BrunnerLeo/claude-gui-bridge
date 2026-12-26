"""Build the Codex store candidate from the reviewed local runtime. Never upload it."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import struct
from urllib.parse import urlsplit
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
LISTING = Path('release/codex')
LOCAL = Path('plugins/claude-code-gui')
SOURCES = {
    'LICENSE': Path('LICENSE'),
    'plugin.json': LISTING / 'plugin.json',
    'assets/icon.png': LISTING / 'assets/icon.png',
    'assets/icon-dark.png': LISTING / 'assets/icon-dark.png',
    'skills/team/SKILL.md': LOCAL / 'skills/team/SKILL.md',
    'skills/team/bridge.py': LOCAL / 'skills/team/bridge.py',
    'skills/control-claude/SKILL.md': LOCAL / 'skills/control-claude/SKILL.md',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def luminance(color):
    require(re.fullmatch(r'#[0-9a-fA-F]{6}', color), 'Expected #RRGGBB')
    def linear(channel):
        c = channel / 255
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    return sum(k * linear(c) for k, c in zip((.2126, .7152, .0722), bytes.fromhex(color[1:])))


def validate(files):
    """Check the store-specific contract. Remote scans and attestations remain separate."""
    require(set(files) == set(SOURCES), 'Unexpected or missing package files')
    m = json.loads(files['plugin.json'])
    require(m['$schema'] == 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json', 'Schema')
    require(m['name'] == 'brunner-code-bridge', 'Store ID')
    require(re.fullmatch(r'\d+\.\d+\.\d+', m['version']), 'Version')
    require(m['license'] == 'MIT' and b'MIT License' in files['LICENSE'], 'License')
    ext = m['extensions']['com.openai']
    require(ext['requires_local_executor'] is True, 'Desktop executor required')
    require(not {'apps', 'mcpServers', 'interface', 'skills'}.intersection(m)
            and 'apps' not in ext, 'Unexpected component binding')
    ui = ext['interface']
    require(ui['developerName'] == m['author']['name'] == 'Leo Brunner', 'Publisher')
    require(ui['category'] == 'Developer Tools', 'Category')
    for key, limit in [('displayName',30), ('shortDescription',30),
                       ('developerName',80), ('longDescription',4000)]:
        value = ui[key]
        require(isinstance(value, str) and value.strip() and len(value) <= limit, key)
        require(key == 'longDescription' or value.isprintable(), key)
    for key in ('websiteURL', 'supportURL', 'privacyPolicyURL', 'termsOfServiceURL'):
        url = urlsplit(ui[key])
        require(url.scheme == 'https' and url.netloc == 'github.com' and len(ui[key]) <= 1024
                and url.path.startswith('/BrunnerLeo/claude-gui-bridge'), key)
    for key, bg, expected in [('brandColor','#FFFFFF','./assets/icon.png'),
                              ('brandColorDark','#212121','./assets/icon-dark.png')]:
        hi, lo = sorted((luminance(bg), luminance(ui[key])), reverse=True)
        require((hi + .05) / (lo + .05) >= 2, key+' has insufficient contrast')
        suffix = 'Dark' if key.endswith('Dark') else ''
        require(ui['logo'+suffix] == ui['composerIcon'+suffix] == expected, 'Icon paths')
        data = files[expected[2:]]
        require(data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
                and len(data) <= 5*1024*1024, 'PNG type or size')
        w,h = struct.unpack('>II', data[16:24])
        require(256 <= w == h <= 4096, 'Square PNG dimensions')
    review, pub = ext['review'], ext['publication']
    require(review['commerce'] is False and review['commerce_description'].strip(), 'Commerce')
    require(pub['countries'] == [] and pub['release_notes'].strip(), 'Publication')
    for values, limit, length in [(ui['defaultPrompt'],3,128), (ui['capabilities'],20,120),
                                   (review['prompts'],20,4000)]:
        require(isinstance(values,list) and 0 < len(values) <= limit, 'Item count')
        require(all(isinstance(x,str) and x.strip() and x.isprintable() and len(x) <= length
                    for x in values), 'Invalid prompt or capability')
        require(len(set(' '.join(x.casefold().split()) for x in values)) == len(values), 'Duplicate')
    require(all('@' not in text for text in ui['defaultPrompt']), 'Unexpected mention')
    for name in ('team','control-claude'):
        text = files[f'skills/{name}/SKILL.md'].decode('utf-8')
        require(text.startswith(f'---\nname: {name}\ndescription: ') and '\n---\n' in text,
                'Skill header: ' + name)
        require('[From Codex via claude-code-gui, not the user]' in text, 'Missing sender label')
    return m


def package(root=ROOT):
    files = {}
    for entry, relative in SOURCES.items():
        path = root / relative
        require(path.is_file() and path.resolve() == root.resolve()/relative, 'Bad source: ' + entry)
        files[entry] = path.read_bytes()
    manifest = validate(files)
    require(manifest['version'] == json.loads((root / LOCAL / 'plugin.json').read_text())['version'],
            'Store and local versions differ')
    require(files['skills/team/bridge.py'] == (root / 'plugins/codex-team/skills/team/bridge.py').read_bytes(),
            'Provider helpers differ')
    # Stable paths, ordering, dates and modes across machines and Git hash formats.
    output = io.BytesIO()
    with ZipFile(output, 'w') as archive:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name, date_time=(1980,1,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    with ZipFile(output) as archive:
        require(archive.testzip() is None and len(archive.namelist()) == len(files), 'Corrupt ZIP')
        unpacked = {name:archive.read(name) for name in archive.namelist()}
        require(unpacked == files and validate(unpacked) == manifest, 'Round-trip mismatch')
    return manifest['name'] + '-' + manifest['version'] + '.zip', output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ROOT/'dist/codex')
    dest = parser.parse_args().out
    name, data = package()
    dest.mkdir(parents=True,exist_ok=True)
    (dest/name).write_bytes(data)
    digest = hashlib.sha256(data).hexdigest() + '  ' + name + '\n'
    (dest/(name+'.sha256')).write_text(digest)
    print(dest/name)
    print(digest, end='')


if __name__ == '__main__':
    main()
