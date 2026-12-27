"""Native Qt chat over isolated loopback hosts with simulated hardware only."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop.chat import ChatPage
from desktop.connect import Bridge
from host import Host, Server
from playback import DemoAudio


class MemorySink(DemoAudio):
    def __init__(self):
        self.clips = []

    def play(self, device_id, wav, reference, gain, cancel, started):
        if cancel.is_set():
            return "stopped"
        started()
        self.clips.append((time.monotonic(), wav))
        return "completed"


class NativeHost(unittest.TestCase):
    demo = True

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="halo-qt-conversation-")
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.alerts = []
        errors = patch.object(sys, "excepthook", lambda kind, err, tb: self.alerts.append(repr(err)))
        errors.start()
        self.addCleanup(errors.stop)
        server = Server(port=0)
        self.sink = MemorySink()
        self.host = Host(Path(folder.name), server.origin, demo=self.demo, active=lambda: True, adapter=self.sink,
                         voice=SimpleNamespace(name="无声测试", phrase="", clips={}))
        self.addCleanup(self.host.revoke)
        self.writer = self.host.writer
        server.start(self.host)
        self.addCleanup(server.end)
        self.api = Bridge(self.demo, port=server.server_port, token=self.host.desktop)
        self.page = ChatPage(self.api)
        self.addCleanup(self.page.close)
        self.addCleanup(self.api.close)
        self.api.alert.connect(self.alerts.append)
        self.api.updated.connect(self.page.refresh)
        self.page.resize(680, 560)
        self.page.show()

    def wait(self, predicate, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QApplication.processEvents()
            self.assertFalse(self.alerts)
            if not self.api.writing and not self.api.reading and predicate():
                return
            time.sleep(.012)  # Release the GIL for the host's request thread.
        self.fail(f"未收到预期的聊天状态。{self.alerts[-2:]}")


class ConversationTests(NativeHost):
    def setUp(self):
        super().setUp()
        self.writer.available = True
        self.calls = []
        fake = patch.object(self.writer, "ask", side_effect=self.ask)
        fake.start()
        self.addCleanup(fake.stop)
        self.api.start()
        self.wait(lambda: not self.page.locked)
        self.api.poller.stop()  # Poll at controlled boundaries, including before late results.

    def ask(self, prompt, context=None):
        # Reproduce a pending model job. The actual host still handles requests,
        # permission checks, cancellation, response collection and state snapshots.
        with self.writer.lock:
            self.writer.generation += 1
            self.writer.answer = self.writer.error = ""
            self.writer.proc = Mock(returncode=0)
            self.calls.append((prompt, context))

    def enter(self, line):
        self.page.input.setPlainText(line)
        QTest.keyClick(self.page.input, Qt.Key_Return)

    def pending(self):
        self.wait(lambda: self.page.pending and self.page.writer["busy"])
        self.assertEqual(self.page.writer["generation"], self.writer.view()["generation"])
        return self.writer.proc

    def reply(self, text):
        job = self.pending()
        job.communicate.return_value = json.dumps(text).encode(), b""
        self.writer._collect(job, b"")
        self.api.poll()
        self.wait(lambda: self.page.pending is None)

    def test_shift_enter_multiline_and_only_latest_three_model_turns(self):
        p = self.page
        p.input.insertPlainText("第一行")
        QTest.keyClick(p.input, Qt.Key_Return, Qt.ShiftModifier)
        p.input.insertPlainText("第二行")
        self.assertEqual(p.input.toPlainText(), "第一行\n第二行")
        self.assertFalse(self.calls or self.api.writing or p.pending)
        QTest.keyClick(p.input, Qt.Key_Return)
        self.reply("多行问题。")
        self.assertEqual(self.calls[0], ("第一行\n第二行", None))
        self.assertEqual(p.input.toPlainText(), "")
        self.assertEqual(p.stack.currentWidget(), p.history)
        self.enter("你好")
        self.wait(lambda: p.pending is None and len(p.thread.turns) == 2)
        self.assertEqual(p.thread.turns[-1].mode, "task")
        history = [{"q": "第一行\n第二行", "a":"多行问题。"}]
        for n in range(4):
            q, a = f"问题{n}", f"回答{n}。"
            self.enter(q)
            self.reply(a)
            self.assertEqual(self.calls[-1], (q, history[-3:]))
            self.assertEqual(p.thread.turns[-1].a, a)
            history.append({"q":q, "a":a})
        self.assertEqual(len(self.calls), 5)
        self.assertFalse(self.alerts)

    def test_task_without_model_and_length_limit(self):
        p = self.page
        self.writer.available = False
        self.api.poll()
        self.wait(lambda: not p.writer["available"])
        self.enter("问" * 161)
        self.assertFalse(p.submit.isEnabled())
        self.assertIn("160", p.info.text())
        self.assertFalse(self.api.writing or p.pending)
        p.input.setPlainText("添加任务 整理合成样本")
        QTest.mouseClick(p.submit, Qt.LeftButton)
        self.wait(lambda: p.pending is None and p.thread.turns)
        self.assertEqual(p.thread.turns[-1].mode, "task")
        titles = [task["title"] for task in self.host.life.view("desktop")["tasks"]]
        self.assertEqual(titles.count("整理合成样本"), 1)
        self.assertFalse(self.calls)
        self.assertIsNone(self.host.sound.worker)

    def test_stop_and_worker_failure_are_excluded_from_context(self):
        p = self.page
        self.enter("未完成的问题")
        job = self.pending()
        self.assertEqual(p.submit.accessibleName(), "停止生成")
        QTest.mouseClick(p.submit, Qt.LeftButton)
        self.wait(lambda: p.pending is None)
        job.terminate.assert_called_once()
        self.assertTrue(p.thread.turns[-1].error)
        self.assertIn("停止", p.thread.turns[-1].a)
        self.enter("模拟失败")
        self.reply("")
        self.assertTrue(p.thread.turns[-1].error)
        self.enter("新的问题")
        self.reply("重新开始。")
        self.assertEqual(self.calls[-1], ("新的问题", None))
        self.assertFalse(p.thread.turns[-1].error)

    def test_new_conversation_drafts_and_context_stay_separate(self):
        p = self.page
        self.enter("原对话")
        self.reply("原回答。")
        original = p.thread
        p.input.setPlainText("未提交的草稿")
        p.begin()
        self.assertEqual(p.stack.currentWidget(), p.empty)
        self.assertFalse(p.thread.turns or p.input.toPlainText())
        self.enter("另一个话题")
        self.reply("新回答。")
        self.assertEqual(self.calls[-1], ("另一个话题", None))
        p.begin(original)
        self.assertEqual(p.input.toPlainText(), "未提交的草稿")
        self.enter("继续原话题")
        self.reply("接着说。")
        self.assertEqual(self.calls[-1], ("继续原话题", [{"q":"原对话", "a":"原回答。"}]))
        self.assertEqual(len(p.threads), 2)

    def test_privacy_wipes_draft_history_and_discards_inflight_result(self):
        p = self.page
        self.enter("之前的问题")
        self.reply("之前的回答。")
        p.begin()
        self.enter("生成中")
        job = self.pending()
        p.input.setPlainText("输入中的草稿")
        self.api.act("senses", "privacy", {"enabled": True})
        self.wait(lambda: p.locked)
        job.terminate.assert_called_once()
        job.communicate.return_value = json.dumps("过期的回答").encode(), b""
        self.writer._collect(job, b"")
        self.assertEqual(p.stack.currentWidget(), p.blocked)
        self.assertFalse(p.bottom.isVisible())
        self.assertFalse(p.writer or p.view or p.pending or p.threads or p.input.toPlainText())
        self.api.act("senses", "privacy", {"enabled": False})
        self.wait(lambda: not p.locked)
        self.assertFalse(p.writer["answer"] or p.thread.turns or p.threads)
        self.enter("解锁后")
        self.reply("可以继续了。")
        self.assertEqual(self.calls[-1], ("解锁后", None))


class SyntheticConversation(NativeHost):
    """Run offline models end to end. Use a synthetic stream and an in-memory WAV sink."""
    demo = False

    def test_two_mandarin_voice_turns_and_hangup(self):
        from desktop.voice_call import VoiceCall, _SAMPLES, _Utterance
        from desktop.voice_input import _pcm16
        from speech_zh import Mandarin, ROOT, SUMS
        from voice import Voice
        if not self.writer.available or not all((ROOT / name).is_file() for name in SUMS):
            self.skipTest("需要已安装的本地问答、合成和识别权重，不下载文件。")

        # Avoid Voice.__init__, including its optional OS speech fallback.
        voice = Voice.__new__(Voice)
        voice.name, voice.phrase, voice.clips = "离线测试", "无声", {"preview": b"sample"}
        voice.soft, voice.mandarin = False, Mandarin()
        samples = [_pcm16(voice.mandarin.synth(line, .96), 22050, 1, "Int16") + bytes(640*42)
                   for line in _SAMPLES]
        sound = self.host.sound
        sound.voice = voice
        sound.select("sim-speaker", "内存音箱", "desk")
        sound.play(0, "desktop")
        sound.worker.join(2)
        sound.save("desk")
        self.sink.clips.clear()
        self.api.start()
        self.wait(lambda: not self.page.locked)

        def synthetic_source(dialog):
            dialog.source, dialog.stream = Mock(), Mock()
            dialog.clip = _Utterance((16000, 1, "Int16"))
            dialog._stage("listening", "合成语音输入", enabled=False)

        with patch.object(VoiceCall, "_open_source", synthetic_source), \
                patch.object(VoiceCall, "_foreground", return_value=True):
            QTest.mouseClick(self.page.call, Qt.LeftButton)
            dialog = self.page.dialog
            self.wait(lambda: dialog.phase == "consent")
            finished = Mock()
            dialog.finished.connect(finished)
            QTest.mouseClick(dialog.action, Qt.LeftButton)
            for i, sample in enumerate(samples, 1):
                self.wait(lambda: dialog.phase == "listening")
                source = dialog.source
                dialog.stream.read.return_value = sample
                start = time.monotonic()
                dialog._read()
                source.stop.assert_called_once()
                self.assertEqual(dialog.phase, "recognizing")
                self.wait(lambda: dialog.phase == "pause" and len(self.sink.clips) == i, timeout=115)
                received, wav = self.sink.clips[-1]
                turn = self.page.thread.turns[-1]
                self.assertEqual(turn.mode, "call")
                self.assertRegex(turn.a, r"[\u3400-\u9fff]")
                with wave.open(io.BytesIO(wav), "rb") as data:
                    self.assertEqual(data.getframerate(), 22050)
                    duration = data.getnframes()/data.getframerate()
                    self.assertTrue(1 < duration <= 24)
                print(f"合成语音第 {i} 轮「{turn.q}」到内存音箱 {received-start:.2f} 秒，"
                      f"生成语音长 {duration:.2f} 秒。")
            QTest.mouseClick(dialog.hang, Qt.LeftButton)
            self.wait(lambda: self.page.dialog is None)
            finished.assert_called_once()
            self.assertEqual(len(self.page.thread.turns), 2)
            self.assertFalse(self.host.listen_ticket or sound.cancel or self.writer.view()["busy"])
