"""Synthetic GPT text, two render endpoints. No paid or audible operations."""
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from audio_adapter import WindowsAudio
from host import Host
from pairing import Denied
from test_native import FakeAPI, make_wav
from test_host import FakeSink, LocalVoice
from voice import reply_parts


class OtherDefault(FakeAPI):
    """The system endpoint is allowed a mute read but must never get the renderer."""
    system = object()
    system_level = (28, False)
    current_id = "headphones"

    def pinned_device(self, enum, key):
        if key != self.key:
            raise self.AudioError("device_unavailable")
        return nullcontext(self)

    def endpoint_id(self, device):
        return self.current_id if device is self.system else self.key

    def default_device(self, enum):
        return nullcontext(self.system)

    def endpoint_volume(self, device):
        return nullcontext(device)

    def read_level(self, volume, session=False):
        if volume is self.system:
            return self.system_level
        return super().read_level(volume, session=session)

    def stream(self, device, rate):
        assert device is self
        return super().stream(device, rate)


class Driver(TestCase):
    def submit(self, fake, start=lambda:None):
        with patch("audio_adapter.api", fake):
            return WindowsAudio().play(fake.key, make_wav(1700, 2205), 54,
                                       lambda: 3, threading.Event(), start)

    def test_pinned_stream_while_headphones_default(self):
        fake = OtherDefault()
        self.assertEqual(self.submit(fake), "completed")
        self.assertEqual((fake.opened, set(fake.writes[0])), (1, {51}))
        self.assertEqual(fake.current_id, "headphones")
        self.assertEqual(fake.system_level, (28, False))

    def test_system_muted_even_when_speaker_not_muted(self):
        fake = OtherDefault()
        fake.system_level = (28, True)
        self.assertEqual(self.submit(fake), "muted")
        self.assertEqual(fake.opened, 0)

    def test_midstream_mute_elsewhere_stops_without_reopening(self):
        fake = OtherDefault()
        self.assertEqual(self.submit(fake, lambda:setattr(fake, "system_level", (0, False))), "muted")
        self.assertEqual((fake.opened,len(fake.writes)),(1,1))


class Spoken(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("offline only")))
        self.audio = FakeSink()
        self.audio.dev["default"] = False
        self.headphones = dict(self.audio.dev,id="headset",kind="headphones",default=True,volume=36)
        self.audio.devices = lambda: [self.headphones.copy()] + ([self.audio.dev.copy()] if self.audio.online else [])
        self.spoken = []
        self.voice = LocalVoice()
        self.voice.mandarin = True
        self.voice.reply = lambda text: self.spoken.append(text) or b"speech"
        self.boot()
        self.call("audio/select",dict(profile="desk",alias="Test",device_id="speaker1"))
        self.call("voice/preview",dict(delay=0))
        self.wait()
        self.call("audio/profiles/desk",{},method="PUT")
        self.audio.frames.clear()
        self.speech("replies",enabled=True)

    def boot(self):
        self.host = Host(self.folder, "http://localhost", adapter=self.audio, voice=self.voice, active=lambda:True)
        self.addCleanup(self.host.revoke)
        self.sound = self.host.sound
        self.cloud = self.host.cloud

    def call(self, path, body, method="POST", owner=True):
        h = self.host
        return h.handle(owner,method,"/v1/"+path,h.desktop if owner else "other",
                        body, uuid4().hex,h.epoch)

    def speech(self, action, **data):
        return self.call("work/speech",dict(action=action,data=data))

    def wait(self):
        if self.sound.worker:
            self.sound.worker.join(3)
            self.assertFalse(self.sound.worker.is_alive())

    def prepare(self, **props):
        self.cloud.chat = dict(dict(id="current",text="好的，先从五分钟开始。",busy=False,error="",play_id=""),**props)
        self.cloud.prepare_read(self.cloud.chat)
        self.host.desktop_seen = time.monotonic()

    def read(self):
        self.speech("read", id="current")
        self.wait()

    def test_read_once_and_restore_saved_route(self):
        self.host.revoke()
        self.boot()
        self.assertTrue(self.sound.read_replies)
        self.assertEqual(self.sound.current["device_id"], "speaker1")
        self.prepare()
        self.read()
        self.read()
        self.assertEqual(self.audio.frames,[("speaker1",b"speech",53,3)])
        self.assertEqual(len(self.spoken),1)
        self.assertTrue(self.cloud.chat["play_id"])

    def test_no_injected_text_old_id_partial_or_duplicate(self):
        self.prepare(busy=True)
        self.speech("read",id="current")
        self.cloud.chat.update(busy=False)
        self.speech("read",id="old")
        with self.assertRaises(ValueError):
            self.speech("read",id="current",text="ignored")
        self.assertEqual(self.spoken,[])
        self.read()
        self.assertEqual(len(self.spoken),1)

    def test_no_private_receipt_or_duplicate_forecast(self):
        self.prepare(text="已经安排。\n\n本机日程详情",executed=True,spoken="已经安排。")
        self.read()
        self.prepare(text="记得带伞。\n\n天气卡片",forecast="天气卡片")
        self.read()
        self.assertEqual(self.spoken,["已经安排。","记得带伞。"])

    def test_no_credentials_review_error_or_private_output(self):
        for props in [dict(text="验证码 123456"),dict(text="密码是示例"),dict(error="失败"),
                      dict(local_only=True),dict(review={"id":"proposal"}),dict(text="~~~\n代码\n~~~")]:
            self.prepare(**props)
            self.read()
        self.assertFalse(self.audio.frames)

    def test_non_owner_privacy_and_guest_blocked(self):
        with self.assertRaises(Denied):
            self.call("work/speech",dict(action="replies",data=dict(enabled=True)),owner=False)
        for flag in ["privacy","guest"]:
            self.prepare()
            setattr(self.host,flag,True)
            with self.assertRaises(Denied):
                self.speech("read",id="current")
            setattr(self.host,flag,False)
        self.assertEqual(self.audio.frames,[])

    def test_unplug_no_fallback_or_late_retry(self):
        self.prepare()
        self.audio.online=False
        with self.assertRaises(ValueError):
            self.read()
        self.audio.online=True
        self.read()
        self.assertFalse(self.audio.frames)

    def test_changed_route_or_unconfirmed_volume_silent(self):
        with self.assertRaises(ValueError):
            self.call("audio/select",dict(profile="desk",alias="bad",device_id="headset"))
        self.prepare()
        self.call("audio/volume",dict(volume=4))
        with self.assertRaises(ValueError):
            self.read()
        self.prepare()
        self.read()
        self.assertFalse(self.audio.frames)

    def test_stop_interrupts_remaining_chunks_and_disable_persists(self):
        self.prepare(text="这是一个比较长的中文回答。"*14)
        self.audio.gate.clear()
        self.speech("read",id="current")
        for _ in range(80):
            if self.audio.frames:
                break
            time.sleep(.01)
        self.speech("replies",enabled=False)
        self.wait()
        self.assertEqual(len(self.audio.frames),1)
        self.host.revoke()
        self.boot()
        self.assertFalse(self.sound.read_replies)
        self.prepare()
        self.read()
        self.assertEqual(len(self.audio.frames),1)

    def test_plain_segmented_long_reply(self):
        text="**今天**先从[画画](https://example.invalid)开始。\n~~~\n代码\n~~~\n"+"再画一棵树。"*35
        self.prepare(text=text)
        self.read()
        self.assertGreater(len(self.audio.frames),2)
        self.assertEqual("".join(self.spoken),"今天先从画画开始。"+"再画一棵树。"*35)
        self.assertTrue(all(0 < len(part) <= 54 for part in self.spoken))

    def test_delayed_reply_invalidated(self):
        self.prepare()
        self.host.desktop_seen -= 10
        self.read()
        self.assertFalse(self.audio.frames)

    def test_english_and_numbers_not_sent_to_another_service(self):
        self.assertEqual(reply_parts("今天 08:30，气温 -5°C，降雨概率 20%。"),
                         ["今天 08点30分,气温 零下5度,降雨概率 百分之20。"])
