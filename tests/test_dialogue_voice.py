"""Local speech turns. No microphones, speech models, network or physical outputs."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from host import Host
from pairing import Denied


class SilentSink:
    def __init__(self):
        self.device = dict(id="mock", name="虚拟测试音箱", kind="speaker", default=True, muted=False, volume=40)
        self.clips = []
        self.started = threading.Event()
        self.wait_for_stop = False

    def devices(self):
        return [self.device.copy()]

    def play(self, device_id, clip, reference, gain, cancel, started):
        self.clips.append(clip)
        started()
        self.started.set()
        if self.wait_for_stop and cancel.wait(3):
            return "stopped"
        return "completed"


class VoiceTurnTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="halo-speech-turn-")
        self.addCleanup(folder.cleanup)
        self.sink = SilentSink()
        self.voice = SimpleNamespace(name="模拟中文", phrase="试听", clips={"preview":b"sample"},
                                     mandarin=True, reply=Mock(side_effect=lambda line: line.encode()))
        self.active = True
        self.host = Host(Path(folder.name), "http://127.0.0.1:0", active=lambda: self.active,
                         adapter=self.sink, voice=self.voice)
        self.host.recognizer.available = self.host.writer.available = True
        self.addCleanup(self.close)

    def close(self):
        self.host.revoke()
        self.join()

    def join(self):
        if worker := self.host.sound.worker:
            worker.join(2)
            self.assertFalse(worker.is_alive())

    def post(self, path, data, phone=None, *, rid=None, epoch=None, method="POST"):
        h = self.host
        return h.handle(phone is None, method, "/v1/"+path, phone or h.desktop, data,
                        rid or uuid4().hex, epoch or h.epoch)

    def work(self, area, action, data=None, **kwargs):
        return self.post("work/"+area, {"action":action, "data":data or {}}, **kwargs)

    def answer(self, generation, **kwargs):
        return self.work("speech", "answer", {"generation":generation}, **kwargs)

    def save(self):
        self.post("audio/select", {"device_id":"mock","profile":"desk","alias":"演练"})
        self.post("voice/preview", {"delay":0})
        self.join()
        self.post("audio/profiles/desk", {}, method="PUT")
        self.sink.clips.clear()
        self.sink.started.clear()

    def ask(self, text="明天适合散步。", *, defer=False):
        # Defer only the worker launch. Let the real collector handle stale jobs,
        # empty model output, termination, completed responses and their identifiers.
        job = Mock(returncode=0)
        job.communicate.return_value = json.dumps(text).encode(), b""
        with patch("inference.subprocess.Popen", return_value=job), patch("inference.threading") as threads:
            view = self.work("writer", "ask", {"text":"散步好吗？"})["writer"]
            self.assertTrue(view["busy"])
            launch = threads.Thread.call_args.kwargs

        def finish():
            launch["target"](*launch["args"])

        if defer:
            return view["generation"], finish
        finish()
        done = self.host.snapshot("desktop")["writer"]
        self.assertFalse(done["busy"])
        self.assertEqual(view["generation"], done["generation"])
        return done["generation"]

    def test_only_latest_completed_generation_and_idempotent_play(self):
        self.save()
        view = self.host.snapshot("desktop")
        self.assertIs(view["speech"]["call_supported"], True)
        self.assertRaises(ValueError, self.answer, view["writer"]["generation"])
        first = self.ask("第一句。")
        pending, finish = self.ask("第二句。" + "这是后面的长文。" * 15, defer=True)
        self.assertNotEqual(first, pending)
        self.assertRaises(ValueError, self.answer, first)
        self.assertRaises(ValueError, self.answer, pending)
        finish()
        self.assertRaises(ValueError, self.answer, first)
        for params in ({}, {"text":"不可朗读"}, {"generation":pending, "text":"不允许指定文本"},
                       {"generation":True}, {"generation":str(pending)}, {"generation":float(pending)}):
            self.assertRaises(ValueError, self.work, "speech", "answer", params)
        self.assertFalse(self.sink.clips)
        rid = uuid4().hex
        state = self.answer(pending, rid=rid)
        self.join()
        self.answer(pending, rid=rid)
        self.join()
        self.assertTrue(len(state["writer"]["answer"]) > 95)
        self.assertEqual(self.sink.clips, ["第二句。".encode()])
        self.voice.reply.assert_called_once_with("第二句。")

    def test_error_empty_unsafe_and_late_model_results(self):
        self.save()
        old, finish = self.ask("取消后才返回的回答。", defer=True)
        self.work("writer", "cancel")
        current = self.ask("")
        finish()
        self.assertTrue(self.host.writer.view()["error"])
        for gen in (old, current, self.ask("...!"), self.ask("无"*96+"。")):
            self.assertRaises(ValueError, self.answer, gen)
        self.assertFalse(self.sink.clips)
        self.voice.reply.side_effect = ValueError("模拟合成失败")
        self.answer(self.ask())
        self.join()
        self.assertFalse(self.sink.clips)
        self.assertEqual(self.host.sound.state, "failed")

    def test_desktop_only_guarded_and_locked(self):
        self.save()
        gen = self.ask()
        code = self.post("pair/start", {})["pairing"]["code"]
        phone = self.post("pair", {"code":code}, "anonymous")["token"]
        self.post("pair/approve", {"check":self.host.pair.check,"companion":True})
        self.assertIs(self.host.snapshot("phone")["speech"]["call_supported"], False)
        self.assertRaises(Denied, self.answer, gen, phone=phone)
        for mode in ("privacy","guest"):
            self.work("senses", mode, {"enabled":True})
            self.assertRaises(Denied, self.answer, gen)
            self.work("senses", mode, {"enabled":False})
            self.assertRaises(ValueError, self.answer, gen)
            gen = self.ask()
        self.active = False
        self.assertRaises(Denied, self.answer, gen)
        self.assertFalse(self.sink.clips)

    def test_listening_and_decoding_block_playback(self):
        self.save()
        gen = self.ask()
        ticket = self.work("speech", "arm")["result"]["ticket"]
        self.assertRaises(Denied, self.answer, gen)

        def decode(_):
            self.assertTrue(self.host.snapshot("desktop")["speech"]["active"])
            self.assertRaises(Denied, self.answer, gen)
            self.assertRaises(ValueError, self.work, "speech", "arm")
            raise ValueError("模拟识别失败")

        with patch.object(self.host.recognizer, "transcribe", side_effect=decode):
            with self.assertRaisesRegex(ValueError, "模拟识别失败"):
                self.host.recognize(self.host.desktop, ticket, bytes(6400))
        self.assertFalse(self.host.snapshot("desktop")["speech"]["active"])
        self.assertFalse(self.sink.clips)
        self.answer(self.ask())
        self.join()
        self.assertEqual(len(self.sink.clips), 1)

    def test_current_calibrated_speaker_and_chinese_voice_required(self):
        gen = self.ask()
        self.assertRaisesRegex(ValueError, "先在声音页", self.answer, gen)
        self.save()
        self.voice.mandarin = None
        self.assertRaisesRegex(ValueError, "中文声线", self.answer, gen)
        self.voice.mandarin = True
        for field, value in (("kind","headphones"),("muted",True),("default",False),("volume",60)):
            with patch.dict(self.sink.device, {field:value}):
                self.assertRaises(ValueError, self.answer, gen)
        self.post("audio/volume", {"volume":4})
        self.assertRaisesRegex(ValueError, "先在声音页", self.answer, gen)
        self.voice.reply.assert_not_called()
        self.assertFalse(self.sink.clips)

    def test_stop_cancel_clear_new_question_and_privacy_interrupt_playback(self):
        self.save()
        self.sink.wait_for_stop = True
        for action in ("stop","cancel","clear","ask","privacy"):
            with self.subTest(action=action):
                self.sink.started.clear()
                gen = self.ask()
                self.answer(gen)
                self.assertTrue(self.sink.started.wait(1))
                if action == "stop":
                    epoch = self.host.epoch
                    self.post("playback/stop", {})
                    self.assertRaises(ValueError, self.answer, gen, epoch=epoch)
                elif action == "ask":
                    self.ask()
                elif action == "privacy":
                    self.host.hide()
                    self.assertRaises(Denied, self.answer, gen)
                    self.work("senses", "privacy", {"enabled":False})
                else:
                    self.work("writer", action)
                self.join()
                self.assertEqual(self.host.sound.state, "stopped")
                self.assertRaises(ValueError, self.answer, gen)
                if action != "ask":
                    self.assertRaises(ValueError, self.answer, self.host.writer.view()["generation"])

    def test_demo_has_no_synthesis_and_old_reply_still_checks_revision(self):
        self.host.demo = self.host.sound.demo = True
        self.voice.mandarin = None
        self.save()
        self.answer(self.ask())
        self.join()
        self.voice.reply.assert_not_called()
        self.assertEqual(self.host.sound.state, "completed")
        view = self.work("life", "chat", {"text":"你好","private":False})["life"]
        self.assertRaises(ValueError, self.work, "speech", "reply", {"revision":-1})
        self.work("speech", "reply", {"revision":view["revision"]})
        self.join()
        self.voice.reply.assert_not_called()
        self.assertEqual(self.host.sound.state, "completed")
