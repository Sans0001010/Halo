"""One serial output. Each run pins an endpoint, a reference level and a cancellation flag."""
import math
import threading
import time
from datetime import datetime
from uuid import uuid4

from voice import ZH_MORNING
from audio_adapter import LivePCM

PROFILES = ("open", "closed", "desk", "night")
ERRORS = {
    "unsafe_device": "疑似耳机、虚拟或未知输出，已禁止播放。",
    "device_unavailable": "音箱已离线，未切换到其他设备。",
    "device_changed": "系统输出状态变化，已停止。请核实音箱。",
    "muted": "系统或应用已静音或音量为零。不会自动解除。",
    "volume_changed": "系统音量变化较大。请在电脑重新确认设备，从低音量复测。",
    "voice_changed": "声线已更换。请在电脑重新确认音箱并校准。",
    "expired": "等待已超时，不补播。",
    "invalid_audio": "本地样音不可用，保留文字。",
    "timeout": "播放超时，未确认完成。",
    "audio_error": "音频输出异常，已停止。",
}


def require(ok, message="参数不正确。"):
    if not ok:
        raise ValueError(message)


def level(value, low, high):
    require(type(value) is int and low <= value <= high, f"请选择 {low} 至 {high} 之间的整数。")
    return value


class DemoAudio:
    def devices(self):
        return [dict(id="sim-speaker", name="模拟音箱 · 不会出声", kind="speaker",
                     default=True, muted=False, volume=55)]

    def play(self, device_id, wav, reference, gain, stop, started):
        if stop.is_set():
            return "stopped"
        started()
        for _ in range(80):
            if stop.wait(.1):
                return "stopped"
            gain()
        return "completed"


class Sound:
    def __init__(self, adapter, voice, store, morning, lock, demo=False):
        self.adapter, self.voice, self.store = adapter, voice, store
        self.morning, self.lock, self.demo = morning, lock, demo
        self.prefs = store.load() or dict(profiles={}, default=None, last="open")
        self.profiles = self.prefs["profiles"]
        self.profile = self.prefs["last"]
        self.current = self.profiles.get(self.profile, self.blank()).copy()
        if self.current['voice'] in getattr(voice, 'presets', {}):
            voice.choose(self.current['voice'])
        self.cancel = None
        self.status_lock = threading.Lock()
        self.broadcasting = False
        self.worker = None
        self.run_id = self.tested = None
        self.state, self.message = "idle", "尚未试听"
        self.due = 0
        self.source = None
        self.assistant_result = None

    def blank(self):
        return dict(alias="电脑房音箱", device_id=None, volume=3, limit=20, reference=None,
                    voice=self.voice.name, calibrated_at=None)

    def fault(self, p, devices):
        dev = next((d for d in devices if d["id"] == p["device_id"]), None)
        if not dev:
            return "device_unavailable"
        if dev["kind"] != "speaker":
            return "unsafe_device"
        system = next((d for d in devices if d["default"]), None)
        if system is None:
            return "device_changed"
        if system["muted"] or not system["volume"] or dev["muted"] or not dev["volume"]:
            return "muted"
        if abs(dev["volume"] - p["reference"]) >= 10:
            return "volume_changed"
        if p["voice"] != self.voice.name:
            return "voice_changed"
        if not self.voice.clips and not self.demo:
            return "invalid_audio"
        return None

    def check(self, p):
        require(p["device_id"], "请先在电脑选择并确认实际音箱。")
        devices = self.adapter.devices()
        fault = self.fault(p, devices)
        require(not fault, ERRORS.get(fault))
        return next(d for d in devices if d["id"] == p["device_id"])

    def view(self, devices):
        p = self.current
        reason = ("请在电脑确认实际音箱，当前不会出声。" if not p["device_id"]
                  else ERRORS.get(self.fault(p, devices), ""))
        saved = self.profiles.get(self.profile)
        return dict(profile=self.profile, alias=p["alias"], volume=p["volume"], limit=p["limit"],
                    ready=not reason, reason=reason, voice=self.voice.name, phrase=self.voice.phrase,
                    calibrated_at=p["calibrated_at"], reference=p["reference"],
                    default_profile=self.prefs["default"], saved=bool(saved and saved == p),
                    read_replies=self.read_replies,
                    playback=dict(state=self.state, message=self.message, id=self.run_id, morning=self.broadcasting,
                                  remaining=max(0, math.ceil(self.due - time.monotonic()))))

    @property
    def read_replies(self):
        return not self.demo and self.prefs.get("read_replies") is True

    def set_replies(self, enabled):
        require(not self.demo and type(enabled) is bool)
        if not enabled and self.source == "chat":
            self.stop()
        prefs = dict(self.prefs, read_replies=enabled)
        self.store.save(prefs)
        self.prefs = prefs

    def select(self, device_id, alias, profile):
        require(profile in PROFILES and type(alias) is str and 0 < len(alias.strip()) <= 32
                and alias.isprintable() and type(device_id) is str)
        devices = self.adapter.devices()
        dev = next((d for d in devices if d["id"] == device_id), None)
        require(dev is not None and dev["kind"] == "speaker",
                "请选择已连接的实体外放音箱。耳机与未知设备不可选。")
        require(not dev["muted"] and dev["volume"], ERRORS["muted"])
        self.stop()
        p = self.profiles.get(profile)
        if not p or p["device_id"] != device_id or self.fault(p, devices):
            p = dict(self.blank(), device_id=device_id, reference=dev["volume"])
        selected = dict(p, alias=alias.strip())
        if selected == self.profiles.get(profile) and self.prefs["last"] != profile:
            prefs = dict(self.prefs, last=profile)
            self.store.save(prefs)
            self.prefs = prefs
        self.profile, self.current = profile, selected
        self.state, self.message, self.tested = "idle", "已选择音箱，等待试听。", None
        self.run_id = None

    def preset(self, name):
        require(type(name) is str and name in getattr(self.voice, 'presets', {}), "此音色不可用。")
        require(not self.worker or not self.worker.is_alive(), "请先停止播放。")
        if self.voice.name == name:
            return
        self.voice.choose(name)
        self.current = self.blank()
        self.tested = self.run_id = None
        self.state, self.message = "idle", "音色已更换。请重新确认音箱并试听。"

    def set_level(self, field, value):
        require(not self.broadcasting, "晨报使用已保存档位。请先停止，之后再试听调音。")
        require(self.current["device_id"], "请先确认实体音箱。")
        if field == "volume":
            self.current[field] = level(value, 0, self.current["limit"])
        else:
            self.current[field] = level(value, 1, 60)
            self.current["volume"] = min(value, self.current["volume"])

    def save(self, profile):
        require(not self.broadcasting, "请在晨报结束后再试听校准。")
        require(profile == self.profile, "只可保存当前试听档。")
        p = self.current
        dev = self.check(p)
        tested = self.tested
        require(p["volume"] > 0 and tested and tested[:3] == (p["device_id"], profile, p["volume"]),
                "请先用当前音量试听，再保存本档。")
        require(abs(tested[3] - dev["volume"]) < 10, ERRORS["volume_changed"])
        calibrated = dict(p, calibrated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                          reference=tested[3])
        prefs = dict(self.prefs, last=profile, profiles={**self.profiles, profile: calibrated})
        self.store.save(prefs)
        self.prefs, self.profiles = prefs, prefs["profiles"]
        self.current.update(calibrated)

    def set_default(self, profile):
        require(type(profile) is str and profile in self.profiles, "请先试听并保存该档。")
        self.check(self.profiles[profile])
        new = dict(self.prefs, default=profile)
        self.store.save(new)
        self.prefs = new

    def stop(self):
        with self.status_lock:
            if self.cancel:
                self.cancel.set()
                self.state, self.message, self.due = "stopped", "已停止，待播试听已取消。", 0
                self.cancel = None
                self.broadcasting = False

    def broadcast(self, result, speak):
        claim = result["claim"]
        if not claim:
            return
        if speak:
            try:
                p = self.profiles.get(self.prefs["default"])
                require(p and p == self.current and self.profile == self.prefs["default"],
                        "请切回已保存的默认晨报档，核实设备后手动重播。")
                require(result["text"] == ZH_MORNING, "晨报内容已变化，使用文字。")
                self.play(0, "desktop", claim)
                return
            except ValueError as exc:
                if self.cancel is None:
                    self.state, self.message = "failed", str(exc)
        self.morning.finish(claim, "text_only")

    def play(self, delay, source, claim=None, reply=None, *, ready=None, time_allowed=None):
        level(delay, 0, 90 if source == "desktop" else 0)
        require(not self.worker or not self.worker.is_alive(), "已有播放或正在停止，请稍后再试。")
        p = self.current.copy() if claim or reply else self.current
        self.check(p)
        require(p["volume"] > 0, "管家音量为零，请手动调节后再试听。")
        self.due = time.monotonic() + delay
        self.state = "queued" if delay else "starting"
        self.message = "等待延迟试听" if delay else "正在连接音箱…"
        self.run_id, self.source = claim or uuid4().hex, source
        self.broadcasting = bool(claim or reply)
        self.cancel = threading.Event()
        self.worker = threading.Thread(target=self._run, daemon=True,
                                       args=(p, self.profile, self.cancel, self.due, claim, reply, ready, time_allowed, self.run_id))
        self.worker.start()

    def _run(self, p, profile, cancel, due, claim, reply, ready=None, time_allowed=None, run_id=None):
        started = False
        result = "audio_error"
        ref = p["reference"]
        heard_level = ref

        def gain():
            # Stop and Windows routing checks must never block behind a web request.
            if time_allowed and not time_allowed():
                cancel.set()
                return 0
            value = min(p["limit"], p["volume"])
            if started and not (claim or reply) and not cancel.is_set():
                self.tested = (p["device_id"], profile, value, heard_level)
            return value

        def ack():
            nonlocal started
            with self.status_lock:
                if self.cancel is cancel and not cancel.is_set():
                    started = True
                    gain()
                    self.state = "playing"
                    self.message = "模拟播放中 · 不会出声" if self.demo else "电脑正在播放"

        try:
            while not cancel.is_set():
                left = due - time.monotonic()
                if left < -1.5:
                    result = "expired"
                    break
                devices = self.adapter.devices()
                if fault := self.fault(p, devices):
                    result = fault
                    break
                if left <= 0:
                    heard_level = next(d["volume"] for d in devices if d["id"] == p["device_id"])
                    clip = self.voice.clips.get("morning" if claim else "preview", b"")
                    # Keep a single route and cancellation token across short TTS segments.
                    # A failure is terminal. Never queue the remainder for a new device.
                    parts = reply if isinstance(reply, tuple) else (reply,)
                    system = next(d["id"] for d in devices if d["default"])
                    for part in parts:
                        if cancel.is_set():
                            break
                        if part and not self.demo:
                            clip = part if isinstance(part, LivePCM) else self.voice.reply(part)
                            if ready and not cancel.is_set() and not ready():
                                cancel.set()
                            current = self.adapter.devices()
                            fault = self.fault(p, current)
                            if fault or not any(d["default"] and d["id"] == system for d in current):
                                result = fault or "device_changed"
                                break
                        if cancel.is_set():
                            break
                        started = False
                        result = self.adapter.play(p["device_id"], clip, ref, gain, cancel, ack)
                        if result == "completed" and not started:
                            result = "audio_error"
                        if result != "completed":
                            break
                    break
                cancel.wait(min(left, .25))
        except Exception:
            result = "audio_error"
        with self.lock:
            if cancel.is_set():
                result = "stopped"
            if self.cancel is cancel:
                self.broadcasting = False
                self.due = 0
                self.cancel = None
                if result == "completed":
                    self.state = "completed"
                    self.message = ("模拟播放完成 · 无实际声音" if self.demo else "电脑端已播放一次")
                elif result == "stopped":
                    self.state, self.message = "stopped", "已停止。"
                else:
                    self.state, self.message, self.tested = "failed", ERRORS.get(result, ERRORS["audio_error"]), None
            outcome = result if result in ("completed", "stopped") else "failed"
            if ready:
                self.assistant_result = (run_id, outcome == "completed")
            if claim:
                self.morning.finish(claim, outcome)
            self.store.audit("engine", "playback", outcome)
