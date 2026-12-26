"""Release checks use only the source tree, never live credentials or a dashboard."""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('build_store',ROOT/'tools/build_store.py')
store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.name, self.archive = store.package()
        with ZipFile(io.BytesIO(self.archive)) as z:
            self.files = {name:z.read(name) for name in z.namelist()}
        self.manifest = json.loads(self.files['plugin.json'])
        self.ext = self.manifest['extensions']['com.openai']

    def test_exact_package_and_reproducibility(self):
        self.assertEqual(self.name,'brunner-code-bridge-' + self.manifest['version'] + '.zip')
        self.assertEqual((self.name,self.archive),store.package())
        self.assertEqual(set(self.files),{'plugin.json','LICENSE','assets/icon.png','assets/icon-dark.png',
                        'skills/control-claude/SKILL.md','skills/team/SKILL.md','skills/team/bridge.py'})
        for name,value in self.files.items():
            if name.startswith('skills/'):
                self.assertEqual(value,(ROOT/store.LOCAL/name).read_bytes())
        local = json.loads((ROOT/store.LOCAL/'plugin.json').read_text())
        self.assertEqual(self.ext['interface']['defaultPrompt'],
                         local['extensions']['com.openai']['interface']['defaultPrompt'])

    def test_no_extra_or_hidden_bindings(self):
        for name in ('.app.json','.codex-plugin/plugin.json','mcp.json','private.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                store.validate({**self.files,name:b'{}'})
        for owner in (self.manifest,self.ext):
            owner['apps'] = './.app.json'
            with self.assertRaises(ValueError):
                self.validate_changed()
            del owner['apps']

    def validate_changed(self):
        store.validate({**self.files,'plugin.json':json.dumps(self.manifest).encode()})

    def test_unsafe_metadata_and_broken_icons_rejected(self):
        ui = self.ext['interface']
        for field,value in [('shortDescription','x'*31),('brandColor','#ffffff'),
                            ('brandColorDark','#212121'),('logo','../outside.png'),
                            ('supportURL','http://example.invalid'),('defaultPrompt',['a','a'])]:
            previous = ui[field]
            ui[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate_changed()
            ui[field] = previous
        with self.assertRaises(ValueError):
            store.validate({**self.files,'assets/icon-dark.png':b'broken'})
        self.ext['requires_local_executor'] = False
        with self.assertRaises(ValueError):
            self.validate_changed()

    def test_no_symlinks_in_package_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'LICENSE').symlink_to(ROOT/'LICENSE')
            with self.assertRaisesRegex(ValueError,'Bad source'):
                store.package(root)
