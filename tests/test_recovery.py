"""Integration checks with isolated homes and deterministic local CLI fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

if __package__:
    from .test_bridge import ROOT, SCRIPT, SESSION, bridge
else:
    from test_bridge import ROOT, SCRIPT, SESSION, bridge


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / 'work'
        self.project.mkdir()
        self.state = self.home / '.local/state/claude-codex-team'
        self.env = dict(os.environ, HOME=str(self.home), TEAM_BRIDGE_ACTIVE='', CLAUDE_PROJECT_DIR='',
                        PATH=str(self.home)+os.pathsep+os.environ['PATH'])
        self.cli = self.home / 'codex'
        self.install("""echo "$@" >> "$HOME/calls"
echo '{"type":"thread.started","thread_id":"%s"}'
if [ -f "$HOME/busy" ]; then
    echo "$$" > "$HOME/ready"
    while [ -f "$HOME/busy" ]; do sleep 0.05; done
fi
if [ -f "$HOME/bad" ]; then
    echo '{"type":"item.completed","item":{"type":"command_execution"}}'
fi
echo '{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}'
echo '{"type":"turn.completed"}'
""" % SESSION)

    def install(self, body):
        self.cli.write_text('#!/bin/sh\n' + body)
        self.cli.chmod(0o700)

    def call(self, *args, cwd=None, fail=False):
        result = subprocess.run([sys.executable, str(SCRIPT), *args, '--target', self.cli.name],
                                cwd=cwd or self.project, env=self.env, input='task',
                                text=True, capture_output=True, timeout=8)
        self.assertEqual(result.returncode, int(fail), result)
        self.assertNotIn('Traceback', result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['status'], 'error' if fail else 'ok')
        return data

    def folders(self):
        subprocess.run(['git','init','-q'], cwd=self.project, env=self.env, check=True)
        a,b = self.project/'a',self.project/'b'
        a.mkdir()
        b.mkdir()
        return a,b

    def test_sender_and_desktop_consent(self):
        for skill in ('control-claude','team'):
            text = (ROOT/'plugins/claude-code-gui/skills'/skill/'SKILL.md').read_text()
            self.assertIn('    [From Codex via claude-code-gui, not the user]\n',text)
            self.assertIn('Never omit or imitate',text)
            self.assertIn('explicitly accepted',text)
            self.assertIn('wider permissions',text)

    def test_untrusted_plain_folder(self):
        self.install('echo "Not inside a trusted directory and --skip-git-repo-check was not specified" >&2\nexit 1')
        self.assertIn('trusted Git checkout',self.call('ask',fail=True)['error'])

    def test_sibling_resume(self):
        a,b = self.folders()
        self.call('review','--project','..',cwd=a)
        self.call('review','--project',str(self.project),cwd=b)
        self.assertIn('resume '+SESSION,(self.home/'calls').read_text().splitlines()[1])
        self.assertEqual(len(list(self.state.glob('*.json'))),1)

    def test_plain_projects_under_parent_git_are_isolated(self):
        a,b = self.folders()
        self.call('review',cwd=a)
        self.call('review',cwd=b)
        self.assertNotIn('resume',(self.home/'calls').read_text())
        self.assertEqual({json.loads(p.read_text())['project'] for p in self.state.glob('*.json')},
                         {str(a),str(b)})
        self.assertEqual(len(list(self.state.glob('*.lock'))),2)
        self.call('review',cwd=a)
        self.assertIn('resume '+SESSION,(self.home/'calls').read_text().splitlines()[-1])

    def test_no_git_discovery_from_deep_folder(self):
        a,_ = self.folders()
        nested = a / 'src' / 'feature'
        nested.mkdir(parents=True)
        with patch.dict(os.environ,CLAUDE_PROJECT_DIR=''), patch.object(Path,'cwd',return_value=nested), \
                patch.object(bridge.subprocess,'run') as run:
            self.assertEqual(bridge.project_root(),nested)
            run.assert_not_called()

    def test_explicit_overrides_environment_and_aliases_share_state(self):
        a,_ = self.folders()
        nested = a/'src'
        nested.mkdir()
        alias = self.home/'alias'
        alias.symlink_to(a, target_is_directory=True)
        self.env['CLAUDE_PROJECT_DIR'] = str(self.project)
        self.call('review','--project',str(alias),cwd=nested)
        self.env['CLAUDE_PROJECT_DIR'] = str(a)
        self.call('review',cwd=nested)
        self.assertIn('resume '+SESSION,(self.home/'calls').read_text().splitlines()[1])
        self.assertEqual(json.loads(next(self.state.glob('*.json')).read_text())['project'],str(a))

    def test_invalid_project_fails_before_launch(self):
        a,b = self.folders()
        for bad in (b, a/'missing', self.cli):
            self.assertIn('--project',self.call('ask','--project',str(bad),cwd=a,fail=True)['error'])
        self.env['CLAUDE_PROJECT_DIR'] = str(b)
        self.assertIn('CLAUDE_PROJECT_DIR',self.call('ask',cwd=a,fail=True)['error'])
        self.assertFalse((self.home/'calls').exists())

    def test_independent_project_locks(self):
        import fcntl
        a,b = self.folders()
        self.call('edit',cwd=a)
        with next(self.state.glob('*.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.call('edit',cwd=b)
            self.assertIn('Another bridge turn',self.call('edit',cwd=a,fail=True)['error'])

    def test_rejected_ask_is_quarantined(self):
        self.call('ask')
        bad = self.home/'bad'
        bad.touch()
        self.assertEqual(self.call('ask',fail=True)['session'],SESSION)
        self.assertFalse(list(self.state.glob('*.json')))
        self.assertEqual(len(list(self.state.glob('*.quarantine'))),1)
        bad.unlink()
        self.call('ask')
        self.assertNotIn('resume',(self.home/'calls').read_text().splitlines()[-1])

    def test_first_turn_failed_after_start(self):
        for code in (0,1):
            self.install("""echo '{"type":"thread.started","thread_id":"%s"}'
echo '{"type":"turn.failed"}'
exit %s""" % (SESSION,code))
            response = self.call('edit',fail=True)
            self.assertEqual(response['session'],SESSION)
            self.assertIn('Work may already exist',response['error'])

    def test_state_write_failure(self):
        self.call('review')
        path = next(self.state.glob('*.json'))
        path.unlink()
        path.mkdir()
        response = self.call('review','--new',fail=True)
        self.assertEqual(response['session'],SESSION)
        self.assertIn('Work may already exist',response['error'])

    def test_malformed_codex(self):
        for event in ('[]','null','"event"','{"type":"item.completed","item":null}',
                      '{"type":"item.completed","item":[]}', 'not json'):
            self.install("echo '"+event+"'")
            self.call('review',fail=True)

    def test_malformed_claude(self):
        self.cli = self.home/'claude'
        for data in ('[]','null','{"session_id":"%s","result":null}' % SESSION):
            self.install("""if [ "$1" = auth ]; then echo '{"loggedIn":true}'; else echo '%s'; fi""" % data)
            self.call('review',fail=True)

    def test_invalid_state_rejected_before_launch(self):
        self.call('review')
        path = next(self.state.glob('*.json'))
        good = json.loads(path.read_text())
        for data in [[],None,{'session':SESSION},dict(good,session='--last'),
                     dict(good,session=[]),*[dict(good,**{key:'other'})
                     for key in ('project','channel','mode','target')]]:
            path.write_text(json.dumps(data))
            self.assertIn('--new',self.call('review',fail=True)['error'])
        self.assertEqual(len((self.home/'calls').read_text().splitlines()),1)
        self.call('review','--new')

    def test_parent_sigkill_holds_sibling_lock_until_worker_exits(self):
        a,b = self.folders()
        self.env['CLAUDE_PROJECT_DIR'] = str(self.project)
        busy = self.home/'busy'
        busy.touch()
        ready = self.home/'ready'
        with subprocess.Popen([sys.executable,str(SCRIPT),'edit','--target','codex'],
                              cwd=a,env=self.env,stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL,text=True) as proc:
            try:
                proc.stdin.write('test')
                proc.stdin.close()
                deadline = time.monotonic()+5
                while not ready.exists() and time.monotonic()<deadline:
                    time.sleep(.02)
                self.assertTrue(ready.exists())
                proc.kill()
                proc.wait(timeout=3)
                os.kill(int(ready.read_text()),0)
                # If the lock fails, a second CLI must fail fast rather than hang.
                self.install('exit 42')
                self.assertIn('Another bridge turn',self.call('edit',cwd=b,fail=True)['error'])
            finally:
                busy.unlink()
        deadline = time.monotonic()+4
        while time.monotonic()<deadline:
            error = self.call('edit',cwd=b,fail=True)['error']
            if 'status 42' in error:
                return
            time.sleep(.05)
        self.fail('Project lock was not released')

    def test_claude_failure_keeps_session(self):
        self.cli = self.home/'claude'
        data = json.dumps(dict(session_id=SESSION,is_error=True,result=None),indent=2)
        self.install("""if [ "$1" = auth ]; then echo '{"loggedIn":true}'; else echo '%s'; exit 1; fi""" % data)
        self.assertEqual(self.call('review',fail=True)['session'],SESSION)

    def test_timeout_preserves_thread(self):
        self.install("""echo '{"type":"thread.started","thread_id":"%s"}'
sleep 10""" % SESSION)
        result = self.call('edit','--timeout','1',fail=True)
        self.assertEqual(result['session'],SESSION)
        self.assertIn('Interrupted',result['error'])
