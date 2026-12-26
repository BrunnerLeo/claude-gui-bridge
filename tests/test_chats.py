"""No network. Stub workers stay alive until the test explicitly releases them."""
import json
import fcntl
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

if __package__:
    from .test_bridge import ROOT, SCRIPT, bridge
else:
    from test_bridge import ROOT, SCRIPT, bridge

GUI = ROOT / 'plugins/claude-code-gui/skills/team/bridge.py'
A, B = ['local_' + str(uuid.uuid4()) for _ in range(2)]
STUB = r'''
import json, os, sys, time, uuid
from pathlib import Path
args = sys.argv[1:]
if args[0] == 'auth':
    print('{"loggedIn":true}')
    sys.exit(0)
codex = args[0] == 'exec'
resume = 'resume' if codex else '--resume'
session = args[args.index(resume)+1] if resume in args else str(uuid.uuid4())
prompt = sys.stdin.read().split('\n\n',1)[1]
if prompt.startswith('wait-'):
    signal = Path(os.environ['HOME']) / prompt
    signal.write_text(session)
    deadline = time.monotonic() + 20
    while signal.exists() and time.monotonic() < deadline:
        time.sleep(.025)
if codex:
    print(json.dumps(dict(type='thread.started',thread_id=session)))
    print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text=prompt))))
    print(json.dumps(dict(type='turn.completed')))
else:
    print(json.dumps(dict(session_id=session,result=prompt)))
'''


class ChatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root/'work'
        self.project.mkdir()
        self.env = dict(os.environ, HOME=str(self.root), TEAM_BRIDGE_ACTIVE='',
                        CLAUDE_PROJECT_DIR='', PATH=str(self.root)+os.pathsep+os.environ['PATH'])
        for key in ('CODEX_THREAD_ID','CODEX_SESSION_ID','CLAUDE_CODE_SESSION_ID',
                    'CLAUDE_SESSION_ID','TEAM_BRIDGE_MAX_CHARS'):
            self.env.pop(key,None)
        for binary in ('codex','claude'):
            cli = self.root/binary
            cli.write_text('#!/usr/bin/env python3\n'+STUB)
            cli.chmod(0o700)

    def call(self, *args, script=SCRIPT, fail=False, cwd=None, plain=False):
        result = subprocess.run([sys.executable,str(script),*args],cwd=cwd or self.project,
                                env=self.env,input='ping',capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode, int(fail), result)
        self.assertFalse(result.stderr,result)
        return result.stdout.strip() if plain else json.loads(result.stdout)

    def launch(self, name, mode='review', script=SCRIPT):
        proc = subprocess.Popen([sys.executable,str(script),mode,'-c',name],cwd=self.project,
                                env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        flag = self.root/('wait-'+name)
        def release():
            flag.unlink(missing_ok=True)
            if proc.poll() is None:
                proc.wait(timeout=8)
            proc.stdout.close()
        self.addCleanup(release)
        proc.stdin.write(flag.name)
        proc.stdin.close()
        deadline = time.monotonic()+8
        while not flag.exists() and proc.poll() is None and time.monotonic()<deadline:
            time.sleep(.025)
        self.assertTrue(flag.exists(), 'worker did not launch' if proc.poll() is None else proc.stdout.read())
        return proc,flag

    def finish(self, pair):
        proc,flag = pair
        flag.unlink()
        self.assertEqual(proc.wait(timeout=8),0)
        return json.load(proc.stdout)

    def test_parallel_readers_and_sequential_resume(self):
        a = self.launch('alpha')
        b = self.launch('beta')
        active = self.call('chats','-q')
        self.assertTrue(active['alpha']['busy'] and active['beta']['busy'])
        self.assertTrue(self.call('status','--chat','alpha')['chat_busy'])
        self.assertFalse(self.call('status','--chat','gamma')['chat_busy'])
        self.assertIn('busy',self.call('ask','--chat','alpha',fail=True)['error'])
        self.assertIn('Another bridge',self.call('edit','--chat','gamma',fail=True)['error'])
        result_b = self.finish(b)
        self.assertIsNone(a[0].poll())
        result_a = self.finish(a)
        self.assertNotEqual(result_a['session'],result_b['session'])
        for name,result in [('alpha',result_a),('beta',result_b)]:
            self.assertEqual(self.call('review','--channel',name)['session'],result['session'])
        self.assertEqual(self.call('edit','--chat','gamma')['reply'],'ping')

    def test_parallel_claude_workers_and_codex(self):
        a = self.launch('frontend','ask',GUI)
        b = self.launch('backend','review',GUI)
        self.assertEqual(self.call('ask','-c','third')['reply'],'ping')
        self.assertEqual(self.call('chats','-q'),{'third':{'modes':['ask']}})
        self.assertIn('Another bridge',self.call('edit','-c','fourth',fail=True)['error'])
        self.assertNotEqual(self.finish(a)['session'],self.finish(b)['session'])

    def test_writer_blocks_all_project_channels(self):
        editor = self.launch('owner','edit')
        for mode in ('ask','review','edit'):
            self.call(mode,'-c','other',script=GUI,fail=True)
        self.finish(editor)

    def test_killed_parent_retains_chat_lock(self):
        proc,flag = self.launch('slow','ask')
        proc.kill()
        proc.wait(timeout=3)
        self.assertIn('busy',self.call('ask','-c','slow',fail=True)['error'])
        self.assertEqual(self.call('ask','-c','separate')['reply'],'ping')
        flag.unlink()
        deadline = time.monotonic()+6
        while self.call('status','-c','slow')['chat_busy']:
            self.assertLess(time.monotonic(),deadline)
        self.assertEqual(self.call('ask','-c','slow')['reply'],'ping')

    def test_host_threads_are_isolated_and_explicit_names_share(self):
        for script, variable in ((GUI,'CODEX_THREAD_ID'),(SCRIPT,'CLAUDE_CODE_SESSION_ID')):
            self.env[variable]='host-A'
            a=self.call('ask',script=script)
            self.env[variable]='host-B'
            b=self.call('ask',script=script)
            self.assertNotEqual(a['channel'],b['channel'])
            self.assertNotEqual(a['session'],b['session'])
            self.assertEqual(self.call('ask','--chat',a['channel'],script=script)['session'],a['session'])
            self.env[variable]='host-A'
            self.assertEqual(self.call('ask',script=script)['session'],a['session'])
            self.assertEqual(self.call('ask','--channel','team',script=script)['channel'],'team')

    def test_list_filters_other_projects_and_bad_state(self):
        other = self.root/'other'
        other.mkdir()
        self.call('review','--channel','unrelated',cwd=other)
        self.call('ask','-c','one')
        self.call('review','-c','one')
        state=self.root/'.local/state/claude-codex-team'
        (state/'invalid.json').write_text('[]')
        (state/'malformed.json').write_text('not JSON')
        self.assertEqual(set(self.call('chats','-q')['one']['modes']),{'ask','review'})
        self.assertNotIn('unrelated',self.call('chats','-q'))
        self.assertEqual(self.call('chats','-q',script=GUI),{})

    def test_desktop_ids_and_renames(self):
        self.env['PATH']=''
        def gui(*args, **kw):
            return self.call('desktop',*args,script=GUI,**kw)
        self.assertIsNone(gui('-c','a')['desktop'])
        gui('-c','a','--bind',A,'--title','Review')
        gui('-c','b','--bind',B,'--title','Review')
        token = gui('-c','a','--claim')['lease']
        self.assertEqual(gui('-c','a','--check',A,'--lease',token)['desktop'],A)
        self.assertIn('Do not send',gui('-c','a','--check',B,'--lease',token,fail=True)['error'])
        gui('-c','a','--release',token)
        gui('-c','a','--bind',B,fail=True)
        gui('-c','c','--bind',A,fail=True)
        gui('-c','a','--unbind',B,fail=True)
        gui('-c','a','--bind',A,'--title','Updated')
        self.assertEqual(self.call('chats','-q',script=GUI)['a']['title'],'Updated')
        self.assertIsNone(gui('-c','a','--unbind',A)['desktop'])
        self.assertEqual(gui('-c','b')['desktop'],B)

    def test_invalid_routing_options_cannot_start_a_turn(self):
        for args in [('ask','--bind',A),('desktop','--title','unpaired'),
                     ('desktop','--bind','../wrong'),('desktop','--check',''),
                     ('desktop','--bind',A,'--title','two\nlines'),('ask','--chat',' ')]:
            self.call(*args,script=GUI,fail=True)
        self.assertEqual(self.call('chats','-q',script=GUI),{})

    def test_desktop_claim_serializes_only_gui_and_requires_correct_owner(self):
        other = self.root/'another'
        other.mkdir()
        def gui(*args, **kw):
            return self.call('desktop',*args,script=GUI,**kw)
        gui('-c','a','--bind',A)
        claimed = gui('-c','a','--claim')
        self.assertEqual(claimed['desktop'], A)
        token = claimed['lease']
        gui('-c','b','--claim',cwd=other,fail=True)
        gui('-c','a','--unbind',A,fail=True)
        gui('-c','a','--release','wrong',fail=True)
        gui('-c','b','--release',token,fail=True)
        gui('-c','a','--release',token,cwd=other,fail=True)
        self.assertEqual(self.call('ask','-c','b')['reply'],'ping')
        self.assertTrue(gui('-c','a','--release',token)['released'])
        self.assertIn('lease',gui('-c','b','--claim',cwd=other))

    def test_stale_desktop_claim_expires(self):
        lease = self.call('desktop','--claim',script=GUI)['lease']
        path = self.root/'.local/state/claude-codex-team/desktop.lease'
        data = json.loads(path.read_text())
        data['expires']=0
        path.write_text(json.dumps(data))
        new = self.call('desktop','--claim',script=GUI)['lease']
        self.assertNotEqual(lease,new)
        self.call('desktop','--release',lease,script=GUI,fail=True)
        self.call('desktop','--release',new,script=GUI)

    def test_check_and_bind_require_current_lease_owner(self):
        def gui(name,*args,**kwargs):
            return self.call('desktop','-c',name,*args,script=GUI,**kwargs)
        token = gui('a','--claim')['lease']
        gui('a','--check','unbound','--lease',token)
        gui('a','--bind',A,'--lease',token)
        gui('a','--check',A,fail=True)
        gui('a','--check','unbound','--lease',token,fail=True)
        gui('a','--check',A,'--lease','other',fail=True)
        gui('a','--check',A,'--lease',token,cwd=self.root,fail=True)
        gui('b','--bind',B,'--lease',token,fail=True)
        gui('b','--check','unbound','--lease',token,fail=True)
        gui('a','--claim','--lease',token,fail=True)
        self.call('ask','--lease',token,script=GUI,fail=True)
        path = self.root/'.local/state/claude-codex-team/desktop.lease'
        def expire(when):
            path.write_text(json.dumps(dict(json.loads(path.read_text()),expires=when)))
        expire(time.time()+30)
        before = path.read_bytes()
        gui('a','--check',B,'--lease',token,fail=True)
        self.assertEqual(before,path.read_bytes())
        gui('a','--check',A,'--lease',token)
        self.assertGreater(json.loads(path.read_text())['expires'],time.time()+100)
        expire(0)
        gui('a','--check',A,'--lease',token,fail=True)
        replacement = gui('b','--claim')['lease']
        before = path.read_bytes()
        gui('a','--check',A,'--lease',token,fail=True)
        gui('a','--release',token,fail=True)
        gui('a','--bind',A,'--lease',token,fail=True)
        self.assertEqual(before,path.read_bytes())
        gui('b','--release',replacement)
        # A new claim on the same alias must also reject the previous token.
        gui('a','--claim')
        gui('a','--check',A,'--lease',token,fail=True)

    def test_status_and_listing_cannot_falsely_block_dispatch(self):
        store = self.root
        base = dict(project=str(self.project),target='claude',channel='probe')
        worker = dict(base,mode='review')
        def dispatch():
            with bridge.turn_locks(store,'p',worker):
                return True
        dispatch()
        flock = fcntl.flock
        for probe, path in [(bridge.local_status,store/'p.lock'),
                            (bridge.list_chats,bridge.chat_file(store,'p',base))]:
            held, release, waiting = (threading.Event() for _ in range(3))
            def pause(fd, flags):
                if isinstance(fd,int) and held.is_set():
                    waiting.set()
                flock(fd,flags)
                if getattr(fd,'name',None)==str(path) and not held.is_set():
                    held.set()
                    self.assertTrue(release.wait(5))
            with patch.object(fcntl,'flock',pause), ThreadPoolExecutor(2) as pool:
                status = pool.submit(probe,store,'p',base)
                try:
                    self.assertTrue(held.wait(3))
                    turn = pool.submit(dispatch)
                    self.assertTrue(waiting.wait(3))
                    self.assertFalse(turn.done())
                finally:
                    release.set()
                status.result()
                self.assertTrue(turn.result())
