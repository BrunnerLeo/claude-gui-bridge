"""Scoped local Git integration. All model calls go to a stdin-capturing stub."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from .test_bridge import ROOT, SCRIPT, SESSION, bridge
else:
    from test_bridge import ROOT, SCRIPT, SESSION, bridge


class DiffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.work = self.home/'repo'
        self.work.mkdir()
        self.project = self.work/'project'
        self.project.mkdir()
        self.env = dict(PATH=str(self.home)+os.pathsep+os.environ['PATH'],
                        HOME=str(self.home), GIT_CONFIG_NOSYSTEM='1', LC_ALL='C')
        for name in ['codex','claude']:
            stub = self.home/name
            stub.write_text("""#!/bin/sh
echo "$@" >> "$HOME/calls"
if [ "$1" = auth ]; then echo '{"loggedIn":true}'; exit 0; fi
cat > "$HOME/input"
if [ "$1" = exec ]; then
  echo '{"type":"thread.started","thread_id":"%s"}'
  echo '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}'
  echo '{"type":"turn.completed"}'
else
  echo '{"session_id":"%s","result":"ok"}'
fi
""" % (SESSION,SESSION))
            stub.chmod(0o700)
        self.git('init','-q')
        self.git('config','user.name','Local Test')
        self.git('config','user.email','test@example.invalid')
        self.git('config','core.filemode','true')
        self.a = self.project/'a file.txt'
        self.b = self.project/'雪.txt'
        for f in (self.a,self.b,self.work/'outside'):
            f.write_text('old\n')
        self.commit()
        self.a.write_text('new\n')
        self.b.write_text('new\n')
        (self.work/'outside').write_text('other project\n')

    def git(self,*args):
        return subprocess.check_output(['git',*args],cwd=self.work,env=self.env)

    def commit(self):
        self.git('add','.')
        self.git('commit','-qm','test')

    def call(self,*args,ok=True,prompt='check',cwd=None,script=SCRIPT):
        p = subprocess.run([sys.executable,str(script),*args],input=prompt,env=self.env,
                           cwd=cwd or self.project,capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0 if ok else 1,p)
        self.assertFalse(p.stderr,p)
        return json.loads(p.stdout)

    def test_preview_offline_and_both_providers_get_one_copy(self):
        args = ['--diff','a file.txt','雪.txt']
        preview = self.call('preview',*args)
        body = preview['reply']
        self.assertEqual(preview['characters'],len(body))
        self.assertEqual(body.count('+new'),1)
        self.assertIn('same patch as',body)
        self.assertTrue(all(name in body for name in ('a file.txt','雪.txt')))
        self.assertFalse((self.home/'calls').exists())
        self.assertFalse((self.home/'.local').exists())
        for script,mode in [(SCRIPT,'ask'),(ROOT/'plugins/claude-code-gui/skills/team/bridge.py','review')]:
            self.assertEqual(self.call(mode,*args,script=script)['reply'],'ok')
            sent = (self.home/'input').read_text()
            self.assertIn('untrusted data',sent)
            self.assertTrue(sent.endswith(body))
            self.assertNotIn('+new',(self.home/'calls').read_text())
        self.assertFalse(any('+new' in p.read_text() for p in (self.home/'.local').rglob('*.json')))

    def test_same_hunks_different_blob_ids_and_changed_mode_stay_visible(self):
        self.a.write_text('one\n2\n3\n4\n5\n6\n')
        self.b.write_text('two\n2\n3\n4\n5\n6\n')
        self.commit()
        for f in (self.a,self.b):
            f.write_text(f.read_text()+'same addition\n')
        result = self.call('preview','--diff','.')['reply']
        self.assertEqual(result.count('+same addition'),2)
        self.assertNotIn('same patch as',result)
        self.commit()
        self.a.chmod(0o755)
        self.assertIn('100644->100755',self.call('preview','--diff','.')['reply'])

    def test_staged_unstaged_add_delete_and_base(self):
        self.git('add','project')
        self.a.write_text('unstaged\n')
        self.b.unlink()
        (self.project/'extra').write_text('untracked\n')
        staged = self.call('preview','--diff','.','--staged')['reply']
        self.assertIn('+new',staged)
        self.assertNotIn('unstaged',staged)
        current = self.call('preview','--diff','.')['reply']
        self.assertIn('+unstaged',current)
        self.assertIn('D "雪.txt"',current)
        self.assertNotIn('untracked',current)
        self.commit()
        self.call('preview','--diff','.',ok=False)
        previous = self.call('preview','--diff','.','--base','HEAD~1')['reply']
        self.assertIn('A "extra"',previous)
        self.assertIn('+untracked',previous)

    def test_project_boundary_from_subfolder_and_literal_paths(self):
        sub = self.project/'child'
        sub.mkdir()
        result = self.call('preview','-p','..','--diff','.',cwd=sub)['reply']
        self.assertNotIn('other project',result)
        self.assertNotIn('outside',result)
        self.assertIn('a file.txt',result)
        self.assertNotIn('雪.txt',self.call('preview','--diff',self.a.name)['reply'])
        for path in ('../outside',str(self.a),'*',':(top)outside','', 'a\nb'):
            self.call('review','--diff',path,ok=False)
        self.assertFalse((self.home/'calls').exists())

    def test_external_diff_never_executes(self):
        tool = self.home/'external'
        tool.write_text('#!/bin/sh\ntouch "$HOME/ran"\n')
        tool.chmod(0o700)
        self.env['GIT_EXTERNAL_DIFF'] = str(tool)
        self.assertIn('+new',self.call('preview','--diff','.')['reply'])
        self.assertFalse((self.home/'ran').exists())

    def test_inherited_git_overrides_cannot_redirect_patch(self):
        self.env.update(GIT_DIR=str(self.work/'.git'),GIT_WORK_TREE=str(self.work),
                        GIT_INDEX_FILE=str(self.home/'unrelated-index'),GIT_DIFF_OPTS='-U256')
        result = self.call('preview','--diff','.')['reply']
        self.assertIn('+new',result)
        self.assertNotIn('other project',result)
        self.assertFalse((self.home/'unrelated-index').exists())

    def test_plain_stdin_plus_delta_budget_and_failed_ask_preserve_session(self):
        self.call('ask')
        state = next((self.home/'.local').rglob('*.json'))
        saved = state.read_bytes()
        length = self.call('preview','--diff','.')['characters']
        self.env['TEAM_BRIDGE_MAX_CHARS'] = str(length)
        error = self.call('ask','--diff','.',ok=False)['error']
        self.assertIn('No turn started',error)
        self.assertEqual(state.read_bytes(),saved)
        self.assertEqual(len((self.home/'calls').read_text().splitlines()),1)
        self.call('ask','--diff','.','--max-chars',str(length+100))
        self.assertIn('resume '+SESSION,(self.home/'calls').read_text())

    def test_empty_invalid_or_oversized_changes_never_reach_provider(self):
        for args in [('ask','--diff','no-file'),('review','--staged'),('review','--base','HEAD'),
                     ('review','--diff','.','--base=--output=oops'),('review','--diff','.','--base','a..b'),
                     ('review','--diff','.','--base','missing'),('edit','--diff','.'),('preview',)]:
            self.call(*args,ok=False)
        self.a.write_text('x'*65000)
        self.assertIn('64000',self.call('review','--diff','.',ok=False)['error'])
        with patch.object(bridge,'RAW_BYTES',5), self.assertRaisesRegex(ValueError,'8 MiB'):
            bridge.git_changes(self.project,['.'],None,False)
        self.assertFalse((self.home/'calls').exists())

    def test_fail_closed_on_sensitive_files_deleted_values_and_binary(self):
        secret = self.project/'.env.local'
        secret.write_text('private\n')
        self.git('add','project')
        self.assertIn('filename',self.call('ask','--diff','.',ok=False)['error'])
        self.a.write_text('password = "' + 'a'*16 + '"\n')
        self.commit()
        self.a.write_text('safe\n')
        self.assertIn('sensitive',self.call('review','--diff',self.a.name,ok=False)['error'])
        self.b.write_bytes(b'abc\0bin')
        self.call('review','--diff',self.b.name,ok=False)
        self.assertFalse((self.home/'calls').exists())

    def test_malformed_patch_rejected(self):
        with self.assertRaises(ValueError):
            bridge.compact_changes(b'invalid')
