"""Real encrypted store and host, synthetic conversations only."""
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from chat_history import History
from host import Host
from house import copy_state
from pairing import Denied
from playback import DemoAudio


class PrimaryHistory(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder=self.root/"profile-proof"
        self.enterContext(patch("socket.create_connection",side_effect=AssertionError("offline")))
        self.api=self.enterContext(patch("gpt_text.TextTurn.run",return_value=dict(text="那就用深蓝吧",cost_micros=470)))
        self.reopen()
        self.h.cloud.budget.save_key("sk-fake")
        self.h.cloud.budget.use_provider()
        self.h.cloud.budget.continuous(True)

    def reopen(self):
        self.h=Host(self.folder,"http://127.0.0.1:1",voice=SimpleNamespace(name="test",phrase="test",clips={}),
                    adapter=DemoAudio(),active=lambda:True)
        self.addCleanup(self.h.revoke)
        self.s=self.h.cloud
        self.db=self.s.history

    def act(self,act,**p):
        return self.h.handle(True,"POST","/v1/work/gpt",self.h.desktop,dict(action=act,data=p),
                             uuid4().hex,self.h.epoch)["result"]

    def wait(self):
        end=time.monotonic()+4
        while time.monotonic()<end:
            with self.h.lock:
                if not self.s.running:return
            time.sleep(.015)
        self.fail("timeout")

    def test_reopen_primary_only_encrypted_no_replay_and_profile_backup(self):
        q="主会话原文冬天的森林"
        uid=self.act("ask",text=q,primary=True)["id"]
        self.wait()
        self.act("ask",text="子会话专用",primary=False)
        self.wait()
        self.assertNotIn(q,str(self.h.snapshot("desktop")))
        self.assertNotIn(q,str(self.h.snapshot("phone")))
        self.assertNotIn(q.encode(),self.db.path.read_bytes())
        self.assertNotIn("那就用深蓝吧".encode(),self.db.path.read_bytes())
        self.h.revoke()
        self.reopen()
        self.api.reset_mock()
        page=self.act("history",before=0)
        self.assertEqual([(r["id"],r["q"],r["a"]) for r in page["rows"]],[(uid,q,"那就用深蓝吧")])
        self.assertFalse(self.h.sound.worker)
        self.api.assert_not_called()
        copy_state(self.folder,self.root/"profile-copy")
        self.assertEqual(page,History(self.root/"profile-copy").page(0))
        self.assertRaises(Denied,self.h.module,"gpt",dict(action="history",data={"before":0}),"phone","fake")
        self.h.hide()
        self.assertRaises(Denied,self.act,"history",before=0)

    def test_close_before_reply_then_reopen_and_checkpoint(self):
        ready=threading.Event()
        wait=threading.Event()
        def block(key,body,emit):
            ready.set()
            wait.wait(3)
            return dict(text="松林和小鹿",cost_micros=900)
        self.api.side_effect=block
        uid=self.act("ask",text="第一幅画是什么",primary=True)["id"]
        self.assertTrue(ready.wait(2))
        try:
            self.assertEqual(self.act("history",before=0)["rows"][0]["mode"],"pending")
        finally:wait.set()
        self.wait()
        self.api.side_effect=None
        self.api.return_value=dict(text="第一幅是林中的鹿",cost_micros=250)
        self.act("compact",context=[dict(q="第一幅画是什么",a="松林和小鹿")],summary="",through=uid)
        self.wait()
        self.h.revoke()
        self.reopen()
        page=self.act("history",before=0)
        self.assertEqual(page["summary"],"第一幅是林中的鹿")
        self.assertEqual(len(page["rows"]),1)
        self.assertEqual(page["rows"][0]["a"],"松林和小鹿")
        self.assertEqual(page["through"],page["rows"][0]["seq"])

    def test_preserve_every_record_across_pages_and_filter_sensitive_receipts(self):
        n=118
        for i in range(n):
            work=dict(id=uuid4().hex,text="本机查询回执"+str(i),executed=True,spoken="找到了。")
            self.db.start(work,"查询"+str(i),[])
            self.db.finish(work,[])
        rows=[]
        while True:
            page=self.db.page(rows[0]["seq"] if rows else 0)
            self.assertLessEqual(len(page["rows"]),32)
            rows=page["rows"]+rows
            if not page["older"]:break
        self.assertEqual([r["a"] for r in rows],["本机查询回执"+str(i) for i in range(n)])
        self.assertTrue(all(r["context"]=="找到了。" for r in rows))
        self.assertRaises(ValueError,self.db.page,-1)
        self.assertRaises(ValueError,self.db.page,True)

    def test_failure_shows_warning_without_losing_current_reply(self):
        with patch.object(self.db,"connect",side_effect=OSError):
            self.act("ask",text="天空用什么颜色",primary=True)
            self.wait()
            self.assertTrue(self.s.view()["history_issue"])
            self.assertEqual(self.s.view()["chat"]["text"],"那就用深蓝吧")
            self.assertRaises(ValueError,self.act,"history",before=0)
