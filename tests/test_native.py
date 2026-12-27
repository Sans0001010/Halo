"""Test the render adapter with a fake driver. Real diagnostics are opt-in."""
from __future__ import annotations

import io
import json
from contextlib import nullcontext
from pathlib import Path
import sys
import threading
import time
import unittest
from array import array
from unittest.mock import patch
import wave

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import audio_adapter
from audio_adapter import WindowsAudio, _kind


def make_wav(sample, frames=22050):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        wav.writeframes(array("h", [sample]) * frames)
    return data.getvalue()


class FakeAPI:
    class AudioError(Exception):
        pass

    key = "pinned"
    current_id = key
    title = ("Speakers", "USB Audio", 1)
    level = (54, False)
    app_level = (100, False)
    online = True
    running = False
    capacity = 4096
    session = object()

    def __init__(self):
        self.writes = []
        self.opened = 0

    def enumerator(self):
        return nullcontext(self)

    def pinned_device(self, enum, key):
        if key != self.current_id:
            raise self.AudioError("device_changed")
        return nullcontext(self)

    def endpoint_id(self, device):
        return self.key

    def default_id(self, enum):
        return self.current_id

    def endpoint_volume(self, device):
        return nullcontext(self)

    def read_level(self, volume, session=False):
        return self.app_level if session else self.level

    def active(self, device):
        return self.online

    def metadata(self, device):
        return self.title

    def stream(self, device, rate):
        self.opened += 1
        return nullcontext(self)

    def padding(self):
        return 0

    def write(self, pcm):
        self.writes.append(array("h", pcm))

    def start(self):
        self.running = True


class NativeSimulated(unittest.TestCase):
    def run_case(self, fake, started, *, requested_id="pinned", stop=None, gain=lambda: 7):
        with patch.object(audio_adapter, "api", fake):
            return WindowsAudio().play(requested_id, make_wav(-1000, 2205), 54,
                                       gain, stop or threading.Event(), started)

    def test_a01_gain_is_applied_in_pcm_and_start_acked_once(self):
        fake = FakeAPI()
        calls = []
        result = self.run_case(fake, lambda: calls.append(fake.running),
                               gain=lambda: 25 if fake.running else 3)
        self.assertEqual((result, calls, fake.opened), ("completed", [True], 1))
        self.assertEqual(sum(map(len, fake.writes)), 2205)
        self.assertEqual(set(fake.writes[0]), {-30})
        self.assertEqual(set(fake.writes[1]), {-250})
        self.assertEqual((fake.level, fake.app_level), ((54, False), (100, False)))

    def test_a01_stop_cancels_buffering(self):
        stop = threading.Event()
        fake = FakeAPI()
        self.assertEqual(self.run_case(fake, stop.set, stop=stop), "stopped")
        self.assertEqual(len(fake.writes), 1)
        self.assertEqual(self.run_case(fake, self.fail, stop=stop), "stopped")
        self.assertEqual(fake.opened, 1)

    def test_a02_stop_on_every_route_failure(self):
        for attribute, changed, expected in (
            ("online", False, "device_unavailable"),
            ("current_id", "other-headset", "device_changed"),
            ("title", ("Headphones", "USB", 3), "unsafe_device"),
            ("title", ("Speakers", "HyperX Cloud Core Wireless", 1), "unsafe_device"),
            ("level", (54, True), "muted"),
            ("level", (0, False), "muted"),
            ("level", (64, False), "volume_changed"),
            ("app_level", (100, True), "muted"),
        ):
            with self.subTest(change=attribute, expected=expected):
                fake = FakeAPI()
                result = self.run_case(fake, lambda: setattr(fake, attribute, changed))
                self.assertEqual(result, expected)
                self.assertEqual((fake.opened, len(fake.writes)), (1, 1))

    def test_a02_different_id_or_unsafe_route_does_not_open(self):
        fake = FakeAPI()
        self.assertEqual(self.run_case(fake, self.fail, requested_id="missing"), "device_changed")
        fake.title = ("扬声器", "VB-Audio VoiceMeeter VAIO", 1)
        self.assertEqual(self.run_case(fake, self.fail), "unsafe_device")
        fake.title = ("扬声器", "USB", 1)
        fake.level = (54, True)
        self.assertEqual(self.run_case(fake, self.fail), "muted")
        self.assertEqual(fake.opened, 0)
        self.assertFalse(fake.writes)

    def test_a02_known_headsets_and_virtual_mixers(self):
        for name in ("HyperX Cloud Core Wireless", "耳机", "AirPods", "Headset"):
            self.assertEqual(_kind("扬声器", name, 1), "headphones")
        for name in ("MIXLINE", "ASIOVADPRO", "VB-Audio", "ToDesk Virtual Audio"):
            self.assertEqual(_kind("扬声器", name, 1), "unknown")
        self.assertEqual(_kind("Monitor", "HDMI", 9), "unknown")
        self.assertEqual(_kind("Speakers", None, 1), "unknown")


def silent_windows_probe():
    """Submit only digital zero samples, with a second independent zero gain."""
    adapter = WindowsAudio()
    before = adapter.devices()
    active = next((r for r in before if r["default"] and r["kind"] == "speaker"
                   and r["volume"] > 0 and not r["muted"]), None)
    if not active:
        raise SystemExit("No eligible unmuted default speaker. Nothing submitted.")

    report = {"outputs": len(before), "volume": active["volume"], "muted": active["muted"]}
    silence = make_wav(0)
    for abort in (False, True):
        stop = threading.Event()
        receipts = []
        start = time.perf_counter()

        def on_started():
            receipts.append(time.perf_counter())
            if abort:
                stop.set()

        result = adapter.play(active["id"], silence, active["volume"], lambda: 0, stop, on_started)
        end = time.perf_counter()
        if result != ("stopped" if abort else "completed") or len(receipts) != 1:
            raise SystemExit(f"Unexpected receipt count or outcome: {len(receipts)} {result}")
        report[result] = {
            "start_ms": round(1000 * (receipts[0] - start), 2),
            "after_start_ms": round(1000 * (end - receipts[0]), 2),
        }
    after = adapter.devices()
    report["unchanged"] = sorted(before, key=lambda r: r["id"]) == sorted(after, key=lambda r: r["id"])
    print(json.dumps(report))
    if not report["unchanged"]:
        raise SystemExit("The read-only snapshots differ. Check changes to system outputs.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--silent-wasapi"]:
        silent_windows_probe()
    else:
        unittest.main()
