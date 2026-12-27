"""Offline generation and playback isolation. All personal data and devices are fixtures."""
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from uuid import uuid4

from host import Host
from pairing import Denied
from voice import Voice


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-writer-test-")
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.active=True
        self.host=Host(self.folder,"http://127.0.0.1:0",demo=True,active=lambda:self.active,
                       voice=SimpleNamespace(name="模拟",phrase="合成",clips={}))
        self.addCleanup(self.host.revoke)

    def post(self, path, body, token=None):
        h=self.host
        return h.handle(not token,"POST","/v1/"+path,token or h.desktop,body,uuid4().hex,h.epoch)

    def ask(self, text="请用中文一句话介绍你自己。", phone=None):
        return self.post("work/writer",dict(action="ask",data=dict(text=text)),phone)

    def test_no_tool_or_phone_access(self):
        code=self.post("pair/start",{})["pairing"]["code"]
        phone=self.post("pair",{"code":code},"anonymous")["token"]
        self.post("pair/approve",{"check":self.host.pair.check,"companion":True})
        self.assertNotIn("writer",self.host.snapshot("phone"))
        from unittest.mock import patch
        with patch.object(self.host.writer,"stop") as cancel:
            self.post("playback/stop",{},phone)
            cancel.assert_not_called()
        self.assertRaises(Denied,self.ask,"生成回答",phone)
        self.assertRaises(Denied,self.post,"work/writer",dict(action="send",data={}))
        self.assertRaises(Denied,self.post,"voice/preset",dict(name="x"),phone)
        self.assertRaises(ValueError,self.ask,"x"*161)
        self.host.writer.available=False
        self.assertRaises(ValueError,self.ask)
        self.host.hide()
        self.assertRaises(Denied,self.ask)
        self.assertEqual(self.host.snapshot("desktop")["writer"],{})

    def test_real_text_only_cancel_clear_on_lock(self):
        w=self.host.writer
        if not w.available:
            self.skipTest("本地未放置问答权重或 torch")
        before=self.host.life.view("desktop")
        self.assertTrue(self.ask()["writer"]["busy"])
        self.assertRaises(ValueError,self.ask)
        self.post("work/writer",dict(action="cancel",data={}))
        self.assertFalse(w.view()["busy"])
        self.assertEqual(w.view()["answer"],"")
        start=time.monotonic()
        self.ask()
        while w.view()["busy"] and time.monotonic()-start<100:
            time.sleep(.05)
        self.assertRegex(w.view()["answer"],r"[\u4e00-\u9fff]")
        print("本机 CPU 离线问答，含校验和进程启动 %.2f 秒"%(time.monotonic()-start))
        self.assertEqual(before,self.host.life.view("desktop"))
        self.assertIsNone(self.host.sound.worker)
        self.post("work/writer",dict(action="clear",data={}))
        self.assertFalse(w.view()["answer"] or w.view()["error"])
        self.ask()
        self.active=False
        self.assertFalse(self.host.tick())
        self.assertFalse(w.view()["busy"] or w.view()["answer"] or w.view()["error"])

    def test_chinese_presets_restart_requires_new_calibration(self):
        v=Voice()
        if not v.presets:
            self.skipTest("本机未放置中文语音权重")
        self.host.sound.voice=v
        warm,soft=list(v.presets)
        self.assertNotEqual(v.presets[warm]["preview"],v.presets[soft]["preview"])
        dev=dict(device_id="sim-speaker",profile="open",alias="模拟音箱")
        self.post("audio/select",dev)
        self.post("audio/volume",{"volume":12})
        snap=self.post("voice/preset",{"name":soft})
        self.assertEqual(snap["audio"]["voice"],soft)
        self.assertEqual(snap["audio"]["volume"],3)
        self.assertIsNone(snap["device_id"])
        self.assertRaises(ValueError,self.post,"voice/preview",{"delay":0})
        self.post("audio/select",dev)
        self.post("voice/preview",{"delay":0})
        end=time.monotonic()+2
        while not self.host.sound.tested and time.monotonic()<end:
            time.sleep(.01)
        self.post("playback/stop",{})
        self.host.sound.worker.join(timeout=2)
        self.host.sound.save("open")
        v.choose(warm)
        h=Host(self.folder,self.host.pair.origin if hasattr(self.host.pair,"origin") else "http://127.0.0.1:0",
               demo=True,voice=v,active=lambda:True)
        self.addCleanup(h.revoke)
        self.assertEqual(h.sound.voice.name,soft)
        self.assertTrue(h.snapshot("desktop")["audio"]["saved"])
