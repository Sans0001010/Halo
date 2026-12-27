"""Offline ONNX round trips using synthetic Mandarin only. No recording or playback."""
from difflib import SequenceMatcher
from pathlib import Path
import re
import hashlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from host import Host
from pairing import Denied
from playback import DemoAudio
from speech_zh import Mandarin, ROOT, SUMS


PHRASES = ("停一下。", "今天第一件事是什么？", "十分钟后再叫我。", "今天别催。", "稍后。", "完成。")


def resample(pcm):
    """Convert in-memory mono PCM16 from 22050 Hz to the host's 16000 Hz format."""
    import numpy as np
    from scipy.signal import resample_poly
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    converted = resample_poly(samples, 320, 441)
    return np.clip(converted, -32768, 32767).astype("<i2").tobytes()


def letters(line):
    # Keep every Chinese character, including homophone substitutions.
    return re.sub(r"[\s。！？、，.,!?]", "", line)


@unittest.skipUnless(all((ROOT / item).is_file() for item in SUMS),
                     "未安装完整的离线合成及识别模型，测试不联网下载。")
class MandarinRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        synth = Mandarin()
        cls.samples = tuple((line, resample(synth.synth(line, .93))) for line in PHRASES)
        cls.addClassCleanup(delattr, cls, "samples")

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="halo-synthetic-speech-")
        self.addCleanup(folder.cleanup)
        # Exercise the real host policy. Never enumerate or address a real audio endpoint.
        self.host = Host(Path(folder.name), "http://127.0.0.1:8865", adapter=DemoAudio(),
                         voice=SimpleNamespace(name="无外放", phrase="", clips={}), active=lambda: True)
        self.addCleanup(self.host.revoke)
        self.pc = self.host.desktop

    def post(self, path, body, token=None):
        return self.host.handle(token is None, "POST", "/v1/" + path, token or self.pc,
                                body, uuid4().hex, self.host.epoch)

    def arm(self, token=None):
        grant = self.post("work/speech", {"action": "arm", "data": {}}, token)
        self.assertTrue(grant["speech"]["active"])
        return grant["result"]["ticket"]

    def test_six_round_trips_issue_one_transcript_each_and_never_execute(self):
        host = self.host
        before = host.life.view("desktop")
        scores, exact = [], 0
        with patch.object(host.life, "act", side_effect=AssertionError("转写不能执行任务")) as act, \
                patch.object(host.sound, "play", side_effect=AssertionError("转写不能外放")) as play:
            for phrase, pcm in self.samples:
                with self.subTest(phrase=phrase):
                    self.assertTrue(6400 <= len(pcm) <= 320000 and len(pcm) % 2 == 0)
                    print("合成 PCM SHA-256", hashlib.sha256(pcm).hexdigest())
                    ticket = self.arm()
                    epoch = host.epoch
                    result = host.recognize(self.pc, ticket, pcm)
                    self.assertEqual(set(result), {"text"})
                    got, expected = letters(result["text"]), letters(phrase)
                    self.assertRegex(got, r"[\u4e00-\u9fff]")
                    exact += int(got == expected)
                    scores.append(SequenceMatcher(None, expected, got).ratio())
                    print(f"合成 {phrase} → 转写 {result['text']}　"
                          f"{'逐字一致' if got == expected else '有差异，需人工核对'}")
                    self.assertIsNone(host.listen_ticket)
                    self.assertRaises(Denied, host.recognize, self.pc, ticket, pcm)
                    self.assertEqual(host.epoch, epoch)
                    self.assertEqual(host.life.view("desktop"), before)
                    self.assertIsNone(host.sound.worker)
            act.assert_not_called()
            play.assert_not_called()
        self.assertEqual(len(scores), len(PHRASES))
        print(f"本轮忽略标点和空格后逐字一致 {exact}/{len(scores)}。仅验证合成信号。")
        # ONNX synthesis adds variable noise. This smoke bound detects a broken pipeline,
        # without accepting a near match as an exact transcription or an authorized action.
        self.assertGreaterEqual(sum(scores) / len(scores), .75)

    def test_only_current_authorized_grant_may_reach_the_decoder(self):
        host = self.host
        pcm = self.samples[0][1]
        with patch.object(host.recognizer, "transcribe", side_effect=AssertionError("旧票据不能识别")) as decode:
            self.assertRaises(Denied, host.recognize, self.pc, "", pcm)
            old = self.arm()
            current = self.arm()
            self.assertRaises(Denied, host.recognize, self.pc, old, pcm)
            self.assertRaises(Denied, host.recognize, "other-client", current, pcm)
            self.post("playback/stop", {})
            self.assertRaises(Denied, host.recognize, self.pc, current, pcm)
            expired = self.arm()
            with patch("hub.time.monotonic", return_value=host.listen_ticket[2]+1):
                self.assertRaises(Denied, host.recognize, self.pc, expired, pcm)
            for companion in (False, True):
                code = self.post("pair/start", {})["pairing"]["code"]
                phone = self.post("pair", {"code": code}, "new-phone")["token"]
                check = host.handle(False, "GET", "/v1/state", phone)["check"]
                self.post("pair/approve", {"check": check, "companion": companion})
                if companion:
                    ticket = self.arm(phone)
                    self.assertRaises(Denied, host.recognize, self.pc, ticket, pcm)
                    self.post("pair/revoke", {})
                    self.assertRaises(Denied, host.recognize, phone, ticket, pcm)
                else:
                    self.assertRaises(Denied, self.arm, phone)
                    self.post("pair/revoke", {})
            private = self.arm()
            host.hide()
            self.assertRaises(Denied, host.recognize, self.pc, private, pcm)
            self.assertRaises(Denied, self.arm)
            decode.assert_not_called()

    def test_revocation_during_recognition_discards_inflight_result(self):
        host = self.host
        ticket = self.arm()
        before = host.life.view("desktop")
        decode = host.recognizer.transcribe

        def revoke_before_return(pcm):
            text = decode(pcm)
            host.revoke()
            return text

        with patch.object(host.recognizer, "transcribe", side_effect=revoke_before_return):
            with self.assertRaisesRegex(ValueError, "已取消"):
                host.recognize(self.pc, ticket, self.samples[1][1])
        self.assertIsNone(host.listen_ticket)
        self.assertEqual(host.life.view("desktop"), before)


if __name__ == "__main__":
    unittest.main()
