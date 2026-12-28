"""Windows trust boundaries, budget, state transitions and simulated streaming output."""
import base64
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from audio_adapter import LivePCM, _render
from host import Host
from pairing import Denied
from playback import DemoAudio
from storage import protect


class Collector(DemoAudio):
    kind = "speaker"
    muted = False

    def __init__(self):
        self.started = threading.Event()
        self.samples = b""

    def devices(self):
        return [dict(super().devices()[0], kind=self.kind, muted=self.muted)]

    def play(self, device_id, wav, reference, gain, stop, started):
        assert isinstance(wav, LivePCM)
        assert device_id == "sim-speaker" and gain() == 3
        started()
        self.started.set()
        for _ in range(200):
            if stop.wait(.01):
                return "stopped"
            if wav.finished:
                self.samples = wav[:].tobytes()
                return "completed"
        return "timeout"


class HostGPTTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="halo-voice-test-")
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("offline only")))
        self.adapter = Collector()
        self.online = True
        self.h = Host(Path(tmp.name), "http://127.0.0.1:1", adapter=self.adapter,
                      voice=SimpleNamespace(name="fake", phrase="test", clips={"preview": b"x"}),
                      active=lambda: self.online)
        self.addCleanup(self.h.revoke)
        self.cloud = self.h.cloud
        self.cloud.has_ws = True
        self.clock = datetime(2026, 12, 28, 10)
        self.cloud.budget._clock = lambda: self.clock
        self.key = "sk-FAKE-for-offline-only"
        self.pcm = b"\2\0" * 6400
        self.voice = self.enterContext(patch("gpt_realtime.RealtimeTurn.run"))
        self.text = self.enterContext(patch("gpt_text.TextTurn.run"))

    def act(self, action, data=None, name="gpt", rid=None):
        h = self.h
        return h.handle(True, "POST", "/v1/work/"+name, h.desktop,
                        dict(action=action, data=data or {}), rid or uuid4().hex, h.epoch)

    def save(self):
        return self.act("save_key", dict(sealed=base64.b64encode(protect(self.key.encode())).decode()))

    def enable(self, balance=10_000_000):
        self.save()
        return self.act("confirm", dict(balance=balance, confirmed=True))

    def arm(self, captions=True, previous=""):
        result = self.act("arm", dict(realtime=True, captions=captions, previous=previous), "speech")
        self.assertTrue(result["speech"]["active"] and result["gpt"]["ready"])
        return result["result"]["ticket"]

    def finish(self):
        end = time.monotonic()+3
        while time.monotonic() < end:
            with self.h.lock:
                if self.cloud.running is None:
                    return self.cloud.view()
            time.sleep(.01)
        self.fail("worker did not finish")

    def submit(self, ticket):
        return self.cloud.submit(self.h.desktop, ticket, self.h.epoch, self.pcm)

    def route(self):
        s = self.h.sound
        s.select("sim-speaker", "模拟", "open")
        s.profiles[s.profile] = s.current.copy()

    def test_barge_in_stops_only_the_current_speaker_and_discards_late_data(self):
        import halo_core
        import math
        import struct
        self.enable()
        self.route()
        gate = threading.Event()
        self.addCleanup(gate.set)
        def speak(key, pcm, output, **kwargs):
            output(bytes(4800))
            gate.wait(2)
            output(bytes(4800))
            kwargs["on_text"]("late")
            return dict(text="late", interrupted=True, cost_micros=900)
        self.voice.side_effect = speak
        h = self.h
        with patch("gpt_realtime.RealtimeTurn.interrupt", side_effect=gate.set) as cancel:
            uid = self.submit(self.arm(captions=False))["result"]["id"]
            self.assertTrue(self.adapter.started.wait(1))
            tone = lambda f: struct.pack("<960h", *(int(6000*math.sin(i*f)) for i in range(960)))
            pcm = tone(.37)
            h.desktop_seen = time.monotonic()
            for args in [("foreign", h.epoch, uid), (h.desktop, "stale", uid), (h.desktop, h.epoch, "other")]:
                with self.assertRaises((ValueError, Denied)):
                    self.cloud.overlap(*args, pcm)
            echo = tone(.10)
            halo_core.render_reference(echo, 16000)
            frame = lambda buf: self.cloud.overlap(h.desktop, h.epoch, uid, buf)
            for block in (echo, echo, pcm):
                self.assertFalse(frame(block)["interrupted"])
            self.assertTrue(frame(pcm)["interrupted"])
            job = self.finish()["job"]
            cancel.assert_called_once()
            self.assertTrue(job["interrupted"])
            self.assertEqual((job["text"], job["error"]), ("", ""))
            self.assertFalse(h.sound.cancel)
            self.assertTrue(h.snapshot("desktop")["speech"]["active"])
            with self.assertRaises(Denied):
                h.check_audio_policy("preview")
            h.stop()
            self.assertFalse(h.snapshot("desktop")["speech"]["active"])
            with self.assertRaises((ValueError, Denied)):
                frame(pcm)

    def test_delegated_voice_task_does_not_interrupt_the_call(self):
        self.enable()
        self.act("set",dict(key="direct_actions",value=True),"attention")
        self.voice.return_value=dict(text="好的",cost_micros=500,tool=dict(name="add_task",
            args=dict(title="画草图",reply="草图加进清单了。",action_scope="direct")))
        self.submit(self.arm())
        job=self.finish()["job"]
        self.assertTrue(job["executed"])
        self.assertNotIn("review",job)
        self.assertGreater(self.cloud.voice_until,time.monotonic())
        self.assertEqual(self.h.life.view("desktop")["tasks"][0]["title"],"画草图")
        self.arm(previous=job["id"])
        self.assertEqual(self.h.listen_ticket[3][1],["草图加进清单了。"])

    def test_voice_call_seals_mic_and_requires_owner_review_before_write(self):
        self.enable()
        self.voice.return_value=dict(text="确认",cost_micros=500,tool=dict(name="add_task",
            args=dict(title="画草图",reply="放进待办怎么样？")))
        self.submit(self.arm())
        review=self.finish()["job"]["review"]
        self.assertFalse(self.h.life.view("desktop")["tasks"])
        self.assertFalse(self.cloud.monitoring())
        self.assertEqual(self.cloud.voice_until,0)
        self.act("resolve",dict(id=review["id"],allow=True),"attention")
        self.assertEqual(self.h.life.view("desktop")["tasks"][0]["title"],"画草图")

    def test_only_desktop_and_no_plain_key_in_state_or_files(self):
        h = self.h
        with self.assertRaises(Denied):
            self.act("save_key", {"key": self.key})
        with self.assertRaises(ValueError):
            self.act("save_key", {"sealed": "bad"})
        data = self.enable()
        self.assertNotIn(self.key, json.dumps(data))
        self.assertNotIn(self.key.encode(), self.cloud.budget.path.read_bytes())
        h.pair.token, h.pair.approved, h.pair.companion = "other-device", True, True
        self.assertNotIn("gpt", h.snapshot("phone"))
        for name, action, params in (("gpt", "ask", dict(text="x")),
                                     ("speech", "arm", dict(realtime=True, captions=True, previous=""))):
            with self.assertRaises(Denied):
                h.handle(False, "POST", "/v1/work/"+name, h.pair.token,
                         dict(action=action, data=params), uuid4().hex, h.epoch)
        self.act("privacy", dict(enabled=True), "senses")
        self.assertEqual(h.snapshot("desktop")["gpt"], {})
        with self.assertRaises(Denied):
            self.act("ask", dict(text="x"))
        self.act("privacy", dict(enabled=False), "senses")
        self.assertFalse(self.cloud.view()["ready"])
        self.assertTrue(self.cloud.view()["enabled"])
        self.voice.assert_not_called()
        self.text.assert_not_called()

    def test_expiry_low_balance_and_owner_confirmation_required(self):
        self.save()
        with self.assertRaises(ValueError):
            self.act("ask", dict(text="您好"))
        with self.assertRaises(ValueError):
            self.act("confirm", dict(balance=1_000_000, confirmed=False))
        v = self.act("confirm", dict(balance=30_000, confirmed=True))["gpt"]
        self.assertTrue(v["text_ready"] and not v["voice_ready"])
        with self.assertRaises(ValueError):
            self.arm()
        self.enable()
        t = self.arm()
        self.clock += timedelta(seconds=560)
        with self.assertRaises(ValueError):
            self.submit(t)
        with self.assertRaises(ValueError):
            self.act("ask", dict(text="您好"))
        self.voice.assert_not_called()
        self.text.assert_not_called()

    def test_stream_dedup_predebit_and_finish(self):
        self.enable()
        waiting, release = threading.Event(), threading.Event()

        def run(key, body, emit):
            self.assertEqual(key, self.key)
            emit("你好")
            waiting.set()
            release.wait(2)
            return dict(text="你好。",cost_micros=200)

        self.text.side_effect = run
        rid = uuid4().hex
        self.act("ask", dict(text="你好"), rid=rid)
        self.assertTrue(waiting.wait(2))
        state = self.act("ask", dict(text="你好"), rid=rid)["gpt"]
        self.assertEqual(state["chat"]["text"], "你好")
        self.assertEqual(state["reserved"], 30_000)
        self.assertFalse(state["ready"])
        with self.assertRaises(ValueError):
            self.arm()
        with self.assertRaises(ValueError):
            self.act("ask", dict(text="another"))
        release.set()
        state = self.finish()
        self.text.assert_called_once()
        self.assertEqual(state["chat"]["text"], "你好。")
        self.assertEqual(state["spent"], 200)
        self.assertEqual(state["balance"], 9_999_800)
        self.assertTrue(state["ready"])

    def test_failure_holds_and_no_retry_no_credential_in_error(self):
        self.enable()
        self.text.side_effect = RuntimeError(self.key)
        self.act("ask", dict(text="你好"))
        v = self.finish()
        self.assertNotIn(self.key,json.dumps(v))
        self.assertEqual(v["uncertain"], 30000)
        self.assertTrue(v["enabled"] and not v["ready"])
        with self.assertRaises(ValueError):
            self.act("ask", dict(text="再试"))
        self.text.assert_called_once()

    def test_one_time_pcm_epoch_captions_and_context(self):
        self.enable()
        first = self.arm()
        h = self.h
        with self.assertRaises(Denied):
            h.recognize(h.desktop, first, self.pcm)
        for token, epoch in [(h.desktop, "expired"), ("other", h.epoch)]:
            with self.assertRaises(Denied):
                self.cloud.submit(token, first, epoch, self.pcm)
        self.route()
        histories = []

        def run(key, pcm, audio, *, context, on_text):
            histories.append(context)
            audio(self.pcm)
            on_text("模拟回答")
            return dict(text="模拟回答", cost_micros=760)

        self.voice.side_effect = run
        one = self.submit(first)["result"]["id"]
        self.assertEqual(self.finish()["job"]["id"], one)
        with self.assertRaises(Denied):
            self.submit(first)
        self.submit(self.arm(previous=one))
        view = self.finish()
        self.assertEqual(view["job"]["play_id"], "")
        self.assertEqual(histories, [[], ["模拟回答"]])
        self.assertEqual(view["by_kind"], {"text":0, "voice":1520})
        self.assertFalse(self.adapter.started.is_set())

    def test_output_only_saved_route_and_stop_on_change(self):
        self.enable()
        with self.assertRaises(ValueError):
            self.arm(False)
        self.route()
        t = self.arm(False)
        self.adapter.kind = "headphones"
        with self.assertRaises(ValueError):
            self.submit(t)
        self.adapter.kind = "speaker"
        t = self.arm(False)
        self.adapter.muted = True
        with self.assertRaises(ValueError):
            self.submit(t)
        self.voice.assert_not_called()
        self.assertFalse(self.adapter.started.is_set())

    def test_streaming_starts_before_final_receipt(self):
        self.enable()
        self.route()

        def run(key, pcm, audio, **kw):
            audio(pcm)
            assert self.adapter.started.wait(1)
            audio(pcm)
            return dict(text="测试", cost_micros=610)

        self.voice.side_effect = run
        self.submit(self.arm(False))
        view = self.finish()
        self.h.sound.worker.join(2)
        self.assertEqual(self.h.sound.state, "completed")
        self.assertEqual(self.adapter.samples, self.pcm*2)
        self.assertEqual(view["job"]["play_id"], self.h.sound.run_id)
        self.assertEqual(view["spent"], 610)

    def test_stop_during_response_rejects_late_audio(self):
        self.enable()
        self.route()
        entered, resume = threading.Event(), threading.Event()

        def run(key, pcm, audio, **kw):
            entered.set()
            resume.wait(2)
            audio(pcm)
            return dict(text="晚到", cost_micros=610)

        self.voice.side_effect = run
        self.submit(self.arm(False))
        self.assertTrue(entered.wait(1))
        self.h.stop()
        resume.set()
        result = self.finish()
        self.assertFalse(self.adapter.started.is_set())
        self.assertEqual(result["job"]["text"], "")
        self.assertFalse(result["ready"])
        self.assertEqual(result["reserved"], 50000)

    def test_wasapi_render_gap_and_gain_without_a_device(self):
        live = LivePCM()
        stream = SimpleNamespace(running=False, session=None, capacity=2048, padding=lambda:0)
        pieces = []
        stream.write = pieces.append
        stream.start = lambda: setattr(stream, "running", True)
        done = threading.Event()
        with patch("audio_adapter._check_output") as checks:
            t = threading.Thread(target=lambda: _render(None, None, None, "safe", 55, stream,
                               24000, live, lambda:20, threading.Event(), done.set),daemon=True)
            t.start()
            live.feed(b"\x64\0"*80)
            self.assertTrue(done.wait(.8))
            time.sleep(.03)
            self.assertTrue(t.is_alive())
            live.feed(b"\x64\0"*120)
            live.finish()
            t.join(1)
            self.assertFalse(t.is_alive())
            self.assertEqual(b"".join(pieces), b"\x14\0"*200)
            self.assertGreaterEqual(checks.call_count, 4)
