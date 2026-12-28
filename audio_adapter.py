"""Local, render-only output. A speaker must be selected by endpoint ID.

Only the explicitly selected physical speaker is eligible. We never migrate
streams or write system settings. An analogue splitter or a headset disguised
by its driver can be indistinguishable from a speaker, so setup also requires
the owner to verify the physical route.
"""
from __future__ import annotations

import io
import halo_core
import sys
import time
import wave
from array import array
from collections.abc import Callable
from contextlib import ExitStack
from threading import Event, Lock

if sys.platform == "win32":
    from native import wasapi as api
else:
    api = None


def _kind(name, interface, factor):
    # Driver-reported form factor alone is insufficient. Some USB headsets
    # (e.g. HyperX Cloud) and virtual mixers report themselves as Speakers.
    label = f"{name} {interface}".casefold()
    if factor in (3, 5, 6) or any(x in label for x in (
        "耳机", "耳麦", "耳塞", "头戴", "耳罩", "耳掛", "耳機", "耳麥",
        "headphone", "headset", "head phone", "head set", "earphone",
        "earbud", "earpiece", "hands-free", "airpods", "galaxy buds",
        "hyperx cloud", "arctis", "blackshark", "in-ear", "in ear",
    )):
        return "headphones"
    if factor != 1 or not name or not interface or any(x in label for x in (
        "virtual", "虚拟", "虛擬", "cable", "voicemeeter", "mixline",
        "vb-audio", "asiovad", "sonar", "todesk", "remote audio",
        "远程", "steam streaming", "loopback", "broadcast", "stream mix",
    )):
        return "unknown"
    return "speaker"


def _decode(wav):
    with wave.open(io.BytesIO(wav), "rb") as f:
        rate = f.getframerate()
        count = f.getnframes()
        if (f.getsampwidth() != 2 or f.getnchannels() != 1 or f.getcomptype() != "NONE"
                or not 8000 <= rate <= 96000 or not 0 < count <= rate * 60):
            raise ValueError("invalid_audio")
        data = f.readframes(count)
    if len(data) != 2 * count:
        raise ValueError("invalid_audio")
    return rate, array("h", data)


class LivePCM:
    """Append-only 24 kHz mono PCM. The renderer may drain before the next delta."""
    def __init__(self):
        self.buffer = array("h")
        self.lock = Lock()
        self.finished = False

    def feed(self, chunk):
        with self.lock:
            if self.finished or len(chunk) % 2 or 2*len(self.buffer) + len(chunk) > 48000 * 15:
                raise ValueError("语音片段无效。")
            self.buffer.frombytes(chunk)

    def finish(self):
        with self.lock:
            self.finished = True

    def __bool__(self):
        return True

    def __len__(self):
        with self.lock:
            return len(self.buffer)

    def __getitem__(self, index):
        with self.lock:
            return self.buffer[index]


def _scaled(samples, percent):
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("gain_out_of_range")
    return array("h", (int(x * percent / 100) for x in samples)).tobytes()


def _check_output(enum, device, volume, key, reference, system_key, system_volume, session=None):
    if not api.active(device):
        raise api.AudioError("device_unavailable")
    if api.endpoint_id(device) != key or api.default_id(enum) != system_key:
        raise api.AudioError("device_changed")
    if system_volume is not None:
        system_level, system_muted = api.read_level(system_volume)
        if system_muted or not system_level:
            raise api.AudioError("muted")
    if _kind(*api.metadata(device)) != "speaker":
        raise api.AudioError("unsafe_device")
    level, muted = api.read_level(volume)
    if muted or not level:
        raise api.AudioError("muted")
    if abs(level - reference) >= 10:
        raise api.AudioError("volume_changed")
    if session is not None:
        session_level, session_muted = api.read_level(session, session=True)
        if session_muted or not session_level:
            raise api.AudioError("muted")


def _render(enum, device, volume, key, reference, output, rate, samples, gain, stop, started,
            *, system_key=None, system_volume=None):
    # Keep at most ~30 ms of audio queued, even when the driver grants more.
    target = min(output.capacity, rate * 30 // 1000)
    position = 0
    live = isinstance(samples, LivePCM)
    deadline = time.monotonic() + (56 if live else len(samples) / rate + 2)
    while not stop.is_set():
        _check_output(enum, device, volume, key, reference, system_key, system_volume, output.session)
        if time.monotonic() > deadline:
            return "timeout"
        buffered = output.padding()
        if (not live or samples.finished) and position == len(samples) and not buffered:
            return "stopped" if stop.is_set() else "completed"
        count = min(target - buffered, len(samples) - position)
        if count > 0:
            pcm = _scaled(samples[position:position + count], gain())
            if stop.is_set():
                break
            output.write(pcm)
            halo_core.render_reference(pcm,rate)
            position += count
            if not output.running:
                if stop.is_set():
                    break
                output.start()
                started()
        stop.wait(0.006)
    return "stopped"


class WindowsAudio:
    def devices(self) -> list[dict]:
        if api is None:
            return []
        try:
            return [
                dict(id=key, name=name or "未知输出", default=current, kind=_kind(name, interface, factor),
                     volume=level, muted=muted)
                for key, name, interface, factor, current, level, muted in api.inventory()
            ]
        except (api.AudioError, OSError):
            return []

    def play(self, device_id: str, wav: bytes, reference: int, gain: Callable[[], int],
             stop: Event, started: Callable[[], None]) -> str:
        if stop.is_set():
            return "stopped"
        if api is None or not device_id:
            return "device_unavailable"
        if type(reference) is not int or not 0 < reference <= 100:
            return "volume_changed"
        try:
            rate, samples = (24000, wav) if isinstance(wav, LivePCM) else _decode(wav)
        except (wave.Error, EOFError, TypeError, ValueError):
            return "invalid_audio"
        try:
            with api.enumerator() as enum, api.pinned_device(enum, device_id) as device:
                # Compare the actual IMMDevice before activating the audio client.
                # No fallback to a different device when the default changes.
                if api.endpoint_id(device) != device_id:
                    return "device_changed"
                with api.endpoint_volume(device) as volume, ExitStack() as stack:
                    # Honor the Windows mute control, even when it affects a different
                    # endpoint. Open only its read-only volume interface, never a stream.
                    system_key = api.default_id(enum)
                    system_volume = None
                    if system_key != device_id:
                        default = stack.enter_context(api.default_device(enum))
                        if api.endpoint_id(default) != system_key:
                            return "device_changed"
                        system_volume = stack.enter_context(api.endpoint_volume(default))
                    _check_output(enum, device, volume, device_id, reference, system_key, system_volume)
                    if stop.is_set():
                        return "stopped"
                    with api.stream(device, rate) as output:
                        return _render(enum, device, volume, device_id, reference, output, rate,
                                       samples, gain, stop, started, system_key=system_key,
                                       system_volume=system_volume)
        except api.AudioError as exc:
            return str(exc)
        except (OSError, ValueError):
            return "audio_error"
