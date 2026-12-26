import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'plugins/codex-team/skills/team/bridge.py'
spec = importlib.util.spec_from_file_location('bridge', SCRIPT)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
SESSION = '00000000-0000-4000-8000-000000000001'


class TeamTests(unittest.TestCase):
    def test_packages(self):
        self.assertEqual(SCRIPT.read_bytes(), (ROOT/'plugins/claude-code-gui/skills/team/bridge.py').read_bytes())
        for path in ROOT.glob('plugins/**/plugin.json'):
            self.assertEqual(json.loads(path.read_text())['version'], '0.3.0')

    def test_resume(self):
        cmd = bridge.command('codex','codex','review',SESSION)
        self.assertEqual(cmd[-3:], ['resume',SESSION,'-'])
        self.assertNotIn('--no-subagents',cmd)
        self.assertIn('read-only',cmd)
        self.assertIn('workspace-write',bridge.command('codex','codex','edit',None))

    def test_claude(self):
        cmd = bridge.command('claude','claude','review',SESSION)
        self.assertIn('--restricted',cmd)
        self.assertIn('--strict-mcp-config',cmd)
        self.assertEqual(cmd[-2:], ['--resume',SESSION])
        self.assertNotIn('Edit', ' '.join(cmd))
        output = dict(session_id=SESSION,result='done')
        self.assertEqual(bridge.parse('claude',json.dumps(output)),(SESSION,'done'))
        with self.assertRaises(RuntimeError):
            bridge.parse('claude',json.dumps(dict(output,permission_denials=['Write'])))

    def test_incomplete(self):
        with self.assertRaises(RuntimeError):
            bridge.parse('codex','{"type":"turn.failed"}')

    def test_loop(self):
        with patch.dict(os.environ,TEAM_BRIDGE_ACTIVE='1'), patch('sys.argv',['bridge','ask']):
            with self.assertRaisesRegex(RuntimeError,'Nested'):
                bridge.main()

    def test_separate_channels_and_modes(self):
        import io
        output = '\n'.join(map(json.dumps,[
            dict(type='thread.started',thread_id=SESSION),
            dict(type='item.completed',item=dict(type='agent_message',text='ok')),
            dict(type='turn.completed')]))
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ,HOME=home), \
                patch.object(bridge,'executable',return_value='codex'), \
                patch.object(bridge,'run',return_value=output) as mock:
            for args,resume in [(['ask'],False),(['ask'],True),(['edit'],False),
                                (['ask','--channel','other'],False),(['ask','--new'],False)]:
                with patch('sys.argv',['bridge']+args),patch('sys.stdin',io.StringIO('test')):
                    self.assertEqual(bridge.main()['reply'],'ok')
                    self.assertEqual('resume' in mock.call_args.args[0],resume)

    def test_codex_controls(self):
        for session in (None, SESSION):
            for mode in ('ask','review','edit'):
                cmd = bridge.command('codex','codex',mode,session)
                disabled = {cmd[i+1] for i, flag in enumerate(cmd) if flag == '--disable'}
                self.assertTrue({'multi_agent','multi_agent_v2'} <= disabled)
                self.assertEqual('shell_tool' in disabled, mode == 'ask')
                self.assertEqual('--no-subagents' in cmd, session is None)
                if mode == 'ask':
                    self.assertTrue({'unified_exec','view_image','image_generation'} <= disabled)
                    self.assertEqual(cmd[cmd.index('--web-search')+1], 'disabled')

    def test_ask_refuses_tool_event(self):
        events = [{'type':'thread.started','thread_id':SESSION},
                  {'type':'item.completed','item':{'type':'command_execution'}},
                  {'type':'item.completed','item':{'type':'agent_message','text':'done'}},
                  {'type':'turn.completed'}]
        data = '\n'.join(map(json.dumps,events))
        with self.assertRaisesRegex(RuntimeError,'Unexpected activity'):
            bridge.parse('codex',data,'ask')
        self.assertEqual(bridge.parse('codex',data,'review'),(SESSION,'done'))

    def test_sigterm_stops_edit_group(self):
        import subprocess
        import sys
        import time
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cli = root / 'codex'
            cli.write_text('#!/bin/sh\nsleep 30 &\necho "$$ $!" > ready\nwait\n')
            cli.chmod(0o700)
            with subprocess.Popen([sys.executable,str(SCRIPT),'edit','--target','codex'],
                                  cwd=root,env=dict(os.environ,HOME=folder,PATH=folder+':'+os.environ['PATH'],
                                                    TEAM_BRIDGE_ACTIVE=''),
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
                proc.stdin.write('test')
                proc.stdin.close()
                deadline = time.monotonic()+5
                ready = root / 'ready'
                while not ready.exists() and time.monotonic()<deadline:
                    time.sleep(.02)
                proc.terminate()
                self.assertEqual(proc.wait(timeout=4),1)
                self.assertIn('Interrupted',json.load(proc.stdout)['error'])
                for pid in map(int,ready.read_text().split()):
                    for _ in range(50):
                        try:
                            os.kill(pid,0)
                        except ProcessLookupError:
                            break
                        time.sleep(.02)
                    else:
                        self.fail(f'process {pid} survived cancellation')
