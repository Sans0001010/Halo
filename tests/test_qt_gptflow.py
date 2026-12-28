"""End-to-end Qt -> loopback -> real host and budget, synthetic upstream and PCM."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import struct
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from desktop.chat import Turn
from desktop.connect import Bridge
from desktop.theme import QSS
from desktop.voice_call import VoiceCall, _Utterance
from desktop.window import MainWindow
from host import Host, Server
from playback import DemoAudio


class GPTFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        if cls.app.platformName() == "offscreen":
            for f in ("msyh.ttc","msyhbd.ttc","segoeui.ttf","segoeuib.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+f)

    def wait(self, condition):
        deadline = time.monotonic()+5
        while time.monotonic()<deadline:
            QApplication.processEvents()
            if condition():
                return
            time.sleep(.012)
        self.fail("Qt or loopback timeout, notices: "+repr(self.alerts))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="halo-cloud-ui-")
        self.addCleanup(tmp.cleanup)
        server = Server(port=0)
        self.host = Host(Path(tmp.name), server.origin, adapter=DemoAudio(), active=lambda:True,
                         voice=SimpleNamespace(name="fake", phrase="test", clips={"preview":b"x"}))
        self.clock = datetime(2026, 12, 28, 9)
        self.host.cloud.budget._clock = lambda: self.clock
        self.host.cloud.has_ws = True
        server.start(self.host)
        self.addCleanup(self.host.revoke)
        self.addCleanup(server.end)
        self.text = self.enterContext(patch("gpt_text.TextTurn.run"))
        self.voice = self.enterContext(patch("gpt_realtime.RealtimeTurn.run"))
        self.source = self.enterContext(patch.object(VoiceCall, "_open_source", self.open_source))
        self.enterContext(patch.object(VoiceCall, "_foreground", return_value=True))
        self.api = Bridge(False, port=server.server_port, token=self.host.desktop)
        self.alerts = []
        self.api.alert.connect(self.alerts.append)
        self.w = MainWindow(self.api)
        self.w.show()
        self.addCleanup(self.w.close)
        self.api.start()
        self.wait(lambda:self.api.state and self.w.online_state)
        self.chat = self.w.pages["chat"]

    @staticmethod
    def open_source(d):
        d.source = Mock()
        d.source.state.return_value.name = "ActiveState"
        d.stream = Mock()
        d.clip = _Utterance((16000,1,"Int16"))
        d._stage("listening","正在听",action="说完了")

    def activate(self):
        self.chat.engine.click()
        page = self.w.pages["gpt"]
        page.key.setText("sk-proj-OFFLINE-test-only")
        page.save.click()
        self.wait(lambda:page.amount.isEnabled())
        page.details.click()
        page.amount.setText("1.50")
        page.confirmed.click()
        page.enable.click()
        self.wait(lambda:self.w.active=="chat" and self.chat.using_gpt)
        self.assertTrue(self.api.state["gpt"]["ready"])

    def test_multiple_turns_isolated_context_expiry_and_draft(self):
        self.chat.append(Turn("本机提问","model","本机回答"))
        self.chat.append(Turn("本机待办","task","私有事项"))
        self.activate()
        seen = []

        def run(key, body, emit):
            seen.append(body["input"])
            emit("模拟")
            return dict(text="模拟回答",cost_micros=50)
        self.text.side_effect = run
        for i, q in enumerate(["你好", "多讲一点", "继续", "谢谢", "帮我换成中文"]):
            self.chat.input.setPlainText(q)
            self.chat.submit.click()
            self.wait(lambda:self.chat.pending is None)
            self.assertEqual(self.chat.thread.turns[-1].a, "模拟回答")
            self.assertEqual(len(seen[i]), min(i,3)*2+1)
        self.assertNotIn("本机",str(seen))
        self.assertEqual(self.chat.thread.context(),[dict(q="本机提问",a="本机回答")])
        self.chat.send("sk-fake-secret-123456")
        self.assertIn("密钥",self.alerts[-1])
        self.chat.send("今天有什么安排？")
        self.wait(lambda:self.chat.pending is None)
        self.assertEqual(self.chat.thread.turns[-1].mode, "task")
        self.clock += timedelta(minutes=10)
        self.api.poll()
        self.wait(lambda:not self.api.state["gpt"]["ready"])
        self.chat.input.setPlainText("留在输入框")
        self.chat.submit.click()
        self.assertEqual(self.w.active,"gpt")
        self.assertEqual(self.chat.input.toPlainText(),"留在输入框")
        self.assertEqual(len(seen),5)
        self.w.pages["gpt"].local.click()
        self.wait(lambda:self.w.active=="chat" and not self.chat.using_gpt)
        self.assertEqual(self.chat.input.toPlainText(),"留在输入框")

    def test_real_qt_voice_route_captions_no_microphone_no_playback(self):
        self.activate()
        pcm = struct.pack("<hh",1400,-1400)*3200 + bytes(640*38)
        history = []

        def run(key, clip, audio, *, context, on_text):
            self.assertEqual(clip,pcm)
            history.append(context)
            on_text("收到。")
            audio(b"\0\0"*2400)
            return dict(text="收到。", cost_micros=700)
        self.voice.side_effect = run
        self.chat.call.click()
        d = self.chat.dialog
        self.assertEqual(d.phase,"setup")
        d.captions.click()
        self.assertEqual(d.phase,"consent")
        d.action.click()
        for _ in range(2):
            self.wait(lambda:d.phase=="listening")
            d.stream.read.return_value = pcm
            d._read()
            self.wait(lambda:d.phase=="caption_read")
            self.assertEqual(self.chat.thread.turns[-1].a,"收到。")
            self.assertIsNone(self.host.sound.worker)
            d.action.click()
        d.hang.click()
        self.wait(lambda:not self.api.writing and self.chat.dialog is None)
        self.assertEqual(history,[[],["收到。"]])
        self.assertEqual(self.api.state["gpt"]["spent"],1400)
        self.assertEqual(self.chat.thread.context(True),[])
        self.assertEqual(self.chat.thread.context(),[])
        self.text.assert_not_called()
