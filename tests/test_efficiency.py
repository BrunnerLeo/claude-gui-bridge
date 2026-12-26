"""No accounts, network, or model turns needed."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from .test_bridge import ROOT, SCRIPT, SESSION, bridge
else:
    from test_bridge import ROOT, SCRIPT, SESSION, bridge


class EfficiencyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'home'
        self.home.mkdir()
        self.state = self.home / '.local/state/claude-codex-team'
        self.env = dict(os.environ, HOME=str(self.home),
                        TEAM_BRIDGE_ACTIVE='', CLAUDE_PROJECT_DIR='',
                        PATH=str(self.root)+os.pathsep+os.environ['PATH'])
        self.env.pop('TEAM_BRIDGE_MAX_CHARS', None)
        self.env.pop('TEAM_BRIDGE_WARN_TOKENS', None)
        self.metrics = dict(input_tokens=137, cached_input_tokens=90, output_tokens=7,
                            reasoning_output_tokens=0)
        self.text = 'result with ünicode\n  preserved indentation'
        self.events = [dict(type='thread.started',thread_id=SESSION),
                       dict(type='item.completed',item=dict(type='agent_message',text=self.text)),
                       dict(type='turn.completed',usage=dict(self.metrics,other='private'))]
        self.cli('codex','\n'.join(map(json.dumps,self.events)))

    def cli(self, name, data):
        file = self.root / name
        file.write_text('''#!/bin/sh
echo "$@" >> "$HOME/calls"
if [ "$1" = auth ]; then echo '{"loggedIn":true}'; exit 0; fi
cat > "$HOME/input"
cat <<'END'
''' + data + '\nEND\n')
        file.chmod(0o700)

    def invoke(self, *args, prompt='private question', fail=False):
        result = subprocess.run([sys.executable,str(SCRIPT),*args],input=prompt,cwd=self.root,
                                capture_output=True,text=True,env=self.env,timeout=6)
        self.assertEqual(result.returncode, int(fail), result)
        self.assertEqual(result.stderr,'')
        return result.stdout

    def test_quiet_only_removes_envelope(self):
        self.assertEqual(self.invoke('ask','-qp','.'), self.text+'\n')
        self.assertIn('private question',(self.home/'input').read_text())
        self.assertNotIn('private question',(self.home/'calls').read_text())
        normal = json.loads(self.invoke('ask'))
        self.assertEqual(normal['reply'],self.text)
        self.assertEqual(set(normal),{'request_id','status','session','mode','channel','reply'})
        self.assertIn('resume '+SESSION,(self.home/'calls').read_text())

    def test_quiet_errors_remain_json(self):
        self.cli('codex','{}')
        result = json.loads(self.invoke('review','-q',fail=True))
        self.assertEqual(result['status'],'error')
        self.assertIn('error',result)

    def test_no_truncation(self):
        long = 'a' * 12000
        self.events[1]['item']['text'] = long
        self.cli('codex','\n'.join(map(json.dumps,self.events)))
        self.assertEqual(self.invoke('review','-q'),long+'\n')

    def test_limit_rejects_before_launch_and_preserves_state(self):
        self.invoke('ask')
        state = next(self.state.glob('*.json'))
        before = state.read_bytes()
        result = json.loads(self.invoke('ask','-q','--max-chars','2',prompt='雪x\n',fail=True))
        self.assertIn('No turn started',result['error'])
        self.assertEqual(state.read_bytes(),before)
        self.assertEqual(len((self.home/'calls').read_text().splitlines()),1)
        self.assertEqual(self.invoke('ask','-q','--max-chars','2',prompt='雪x'),self.text+'\n')

    def test_environment_limit_and_override(self):
        self.env['TEAM_BRIDGE_MAX_CHARS']='3'
        self.invoke('edit',fail=True)
        self.assertFalse((self.home/'calls').exists())
        self.invoke('edit','--max-chars','40')

    def test_status_without_provider_or_state(self):
        self.env['PATH']=''
        result=json.loads(self.invoke('status','--target','claude'))
        self.assertEqual(result['sessions'],{})
        self.assertFalse(result['busy'])
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home/'calls').exists())

    def test_usage_and_status_do_not_store_messages(self):
        result=json.loads(self.invoke('ask','--usage'))
        self.assertEqual(result['usage'],self.metrics)
        state=next(self.state.glob('*.json')).read_text()
        self.assertEqual(set(json.loads(state)),{'project','target','channel','mode','session','usage',
                                                 'last_input_tokens'})
        for value in ('private question','result with','other'):
            self.assertNotIn(value,state)
        status=json.loads(self.invoke('status'))
        self.assertEqual(status['sessions'],{'ask':dict(session=SESSION,usage=self.metrics,usage_scope='session')})
        self.assertEqual(json.loads(self.invoke('status','--channel','else'))['sessions'],{})
        self.assertEqual(len((self.home/'calls').read_text().splitlines()),1)

    def test_status_reports_busy_without_starting_a_turn(self):
        self.invoke('review')
        with next(self.state.glob('*.lock')).open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertTrue(json.loads(self.invoke('status'))['busy'])
        self.assertFalse(json.loads(self.invoke('status'))['busy'])
        self.assertEqual(len((self.home/'calls').read_text().splitlines()),1)

    def test_old_state_and_untrusted_metadata(self):
        self.invoke('review')
        path=next(self.state.glob('*.json'))
        state=json.loads(path.read_text())
        state.pop('usage')
        path.write_text(json.dumps(state))
        self.assertEqual(json.loads(self.invoke('status'))['sessions']['review'],{'session':SESSION})
        self.invoke('review')
        self.assertIn('resume '+SESSION,(self.home/'calls').read_text())
        state['mode']='edit'
        path.write_text(json.dumps(state))
        review=json.loads(self.invoke('status'))['sessions']['review']
        self.assertIn('error',review)
        self.assertNotIn('session',review)

    def test_claude_cache_fields_are_not_added_or_relabelled(self):
        raw=dict(input_tokens=101,cache_read_input_tokens=45,cache_creation_input_tokens=6,
                 output_tokens=8)
        self.cli('claude',json.dumps(dict(session_id=SESSION,result='reply',usage=raw)))
        result=json.loads(self.invoke('ask','--target','claude','--usage'))
        self.assertEqual(result['usage'],raw)
        self.assertEqual(result['reply'],'reply')

    def test_quick_only_lowers_effort_for_simple_asks(self):
        self.cli('claude',json.dumps(dict(session_id=SESSION,result='reply')))
        for target in ['claude','codex']:
            for mode in ['review','edit','doctor']:
                self.invoke(mode,'--target',target,'--quick',fail=True)
            for new in (True,False):
                self.invoke('ask','--target',target,'--quick')
                cmd = (self.home/'calls').read_text().splitlines()[-1]
                self.assertIn('--effort low',cmd)
                self.assertEqual('resume' in cmd,not new)
                self.assertNotIn('--bare',cmd)
                self.assertIn('--restricted' if target=='claude' else 'read-only',cmd)
            self.invoke('ask','--target',target)
            self.assertNotIn('--effort',(self.home/'calls').read_text().splitlines()[-1])

    def test_claude_input_alert_once_and_persistent_local_status(self):
        self.env['TEAM_BRIDGE_WARN_TOKENS']='200'
        # Some integrations supply both names for the same cache writes.
        usage=dict(input_tokens=20,cache_creation_input_tokens=90,cache_write_input_tokens=90,
                   cache_read_input_tokens=90,output_tokens=99)
        self.cli('claude',json.dumps(dict(session_id=SESSION,result='reply',usage=usage)))
        args=['--target','claude']
        self.assertIn('200 input',json.loads(self.invoke('ask',*args))['warning'])
        self.assertNotIn('warning',json.loads(self.invoke('ask',*args)))
        self.assertIn('warning',json.loads(self.invoke('status',*args))['sessions']['ask'])
        for limit in ('0','201'):
            status=json.loads(self.invoke('status',*args,'--warn-tokens',limit))
            self.assertNotIn('warning',status['sessions']['ask'])
        self.invoke('ask','--warn-tokens','-1',fail=True)

    def test_quiet_warning_keeps_stdout_plain_and_codex_counts_increment_only(self):
        self.env['TEAM_BRIDGE_WARN_TOKENS']='137'
        result = subprocess.run([sys.executable,str(SCRIPT),'ask','-q'],input='ping',cwd=self.root,
                                capture_output=True,text=True,env=self.env,timeout=6,check=True)
        self.assertEqual(result.stdout,self.text+'\n')
        self.assertIn('137 input',result.stderr)
        for total,expected in [(237,False),(400,True),(5,False)]:
            self.events[-1]['usage'].update(input_tokens=total)
            self.cli('codex','\n'.join(map(json.dumps,self.events)))
            response=json.loads(self.invoke('ask'))
            self.assertEqual('warning' in response,expected)
            self.assertEqual('warning' in json.loads(self.invoke('status'))['sessions']['ask'],expected)
        self.assertIsNone(bridge.turn_input('codex',self.metrics,{},True))
        self.assertIsNone(bridge.turn_input('claude',{}, {},False))

    def test_missing_or_malformed_usage(self):
        self.assertEqual(bridge.token_counts(dict(input_tokens=True,output_tokens=-1,
                                                   cached_input_tokens='invalid')), {})
        self.events[-1].pop('usage')
        self.cli('codex','\n'.join(map(json.dumps,self.events)))
        self.assertIsNone(json.loads(self.invoke('ask','--usage'))['usage'])

    def test_skill_size_budget(self):
        for path in ROOT.glob('plugins/*/skills/*/SKILL.md'):
            limit = 2300 if path.parent.name=='control-claude' else 1500
            self.assertLessEqual(len(path.read_bytes()),limit,path)

    def test_codex_session_total_and_increment(self):
        initial=self.events[-1]['usage']
        initial.update(input_tokens=8043,cached_input_tokens=6016,output_tokens=6)
        self.cli('codex','\n'.join(map(json.dumps,self.events)))
        first=json.loads(self.invoke('ask','--usage'))
        self.assertEqual(first['usage_scope'],'session')
        self.assertNotIn('since_last_save',first)
        initial.update(input_tokens=16141,cached_input_tokens=14056,output_tokens=12)
        self.cli('codex','\n'.join(map(json.dumps,self.events)))
        resumed=json.loads(self.invoke('ask','--usage'))
        delta=dict(input_tokens=8098,cached_input_tokens=8040,output_tokens=6,reasoning_output_tokens=0)
        self.assertEqual(resumed['since_last_save'],delta)
        self.assertEqual(json.loads(self.invoke('status'))['sessions']['ask']['since_last_save'],delta)
        self.assertNotIn('since_last_save',json.loads(self.invoke('ask','--new','--usage')))

    def test_no_invented_usage_on_reset_or_missing_baseline(self):
        old={'usage':self.metrics}
        for current in (dict(self.metrics,output_tokens=1),{'input_tokens':199},
                        dict(self.metrics,cached_input_tokens=135)):
            self.assertEqual(bridge.usage_delta('codex',current,old),{})
        self.assertEqual(bridge.usage_delta('codex',self.metrics,{}),{})
        self.assertEqual(bridge.usage_delta('claude',self.metrics,old),{})
