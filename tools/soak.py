"""A18 closed-loop replay. No sockets, microphones, physical outputs or account calls.

python -X utf8 -B tools/soak.py              # accelerate a 24-hour synthetic calendar
python -X utf8 -B tools/soak.py --hours 24   # pace exercises for 24 actual hours
"""
import argparse
from collections import Counter
import ctypes as c
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from host import Host
from pairing import Denied
from playback import DemoAudio


def verify(condition, code):
    if not condition:
        raise AssertionError(code)


class Memory(c.Structure):
    _fields_ = [("size", c.c_uint32), ("faults", c.c_uint32)] + [
        (key, c.c_size_t) for key in ("peak_rss", "rss", "peak_paged", "paged", "peak_nonpaged",
                                      "nonpaged", "swap", "peak_swap", "private")]


def memory():
    """Current process only. Windows PROCESS_MEMORY_COUNTERS_EX, values in MiB."""
    data = Memory()
    data.size = c.sizeof(data)
    kernel = c.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = c.c_void_p
    ok = c.WinDLL("psapi").GetProcessMemoryInfo(c.c_void_p(kernel.GetCurrentProcess()), c.byref(data), data.size)
    verify(ok, "process_counter_unavailable")
    return {k: round(getattr(data, k) / 1048576, 2) for k in ("rss", "peak_rss", "private")}


class Speaker(DemoAudio):
    """The digital-only backend is the only available audio route in either mode."""
    def __init__(self):
        self.route = "speaker"
        self.started = threading.Event()
        self.plays = 0

    def devices(self):
        if self.route == "detached":
            return []
        d = super().devices()[0]
        if self.route == "headphones":
            d.update(kind="headphones", id="sim-headset")
        if self.route == "muted":
            d.update(muted=True)
        return [d]

    def play(self, device_id, wav, reference, gain, stop, started):
        self.plays += 1

        def ack():
            started()
            self.started.set()
        return super().play(device_id, wav, reference, gain, stop, ack)


class Replay:
    def __init__(self, hours):
        self.live = hours is not None
        self.hours = hours or 24
        self.stage = "boot"
        self.host = None
        self.speaker = Speaker()
        self.active = True
        self.seconds = self.ticks = 0
        self.clock_origin = datetime.fromisoformat("2026-12-28T07:00:00+08:00").timestamp()
        self.started, self.cpu = time.monotonic(), time.process_time()
        self.times = []
        self.samples = []
        self.count = Counter()
        self.failures = []
        self.sample_clock = self.started
        self.last_cpu = self.cpu
        self.previous_identity = None
        self.old_task = None
        self.overruns = 0

    def record(self):
        now = time.monotonic()
        cpu = time.process_time()
        stamp = dict(hour=self.seconds // 3600, elapsed_s=round(now - self.started, 3), **memory())
        if self.samples:
            stamp["cpu_pct_one_core"] = round(100 * (cpu - self.last_cpu) / max(.001, now - self.sample_clock), 2)
        self.last_cpu = cpu
        self.sample_clock = now
        self.samples.append(stamp)
        if self.live:
            print(json.dumps({"progress": stamp, "host_calls": len(self.times)}), file=sys.stderr, flush=True)

    def close(self):
        if self.host is not None:
            self.host.revoke()
            self.host.closing.set()
            self.join_audio()

    def boot(self):
        self.stage = "boot"
        is_restart = self.host is not None
        if is_restart:
            self.close()
        voice = SimpleNamespace(name="模拟测试声线", phrase="模拟试听", clips={})
        self.host = Host(self.folder, "http://127.0.0.1:0", demo=True, adapter=self.speaker,
                         voice=voice, active=lambda: self.active)
        self.host.life.clock = lambda: self.clock_origin + self.seconds
        self.host.pair.clock = lambda: self.seconds
        state = self.request()
        verify(state["demo"] and state["audio"]["playback"]["state"] == "idle", "unsafe_boot")
        if is_restart:
            self.count["host_restarts"] += 1
            verify(self.previous_identity == state["life"]["conversation_id"], "lost_conversation")
            verify(state["audio"]["saved"], "lost_profile")
            verify(state["morning"]["delivery_id"] == self.morning_id, "duplicate_morning")
        else:
            self.previous_identity = state["life"]["conversation_id"]

    def request(self, route="state", body=None, *, token=None, key=None, method=None):
        start = time.perf_counter()
        try:
            return self.host.handle(not token, method or ("GET" if body is None else "POST"),
                                    "/v1/" + route, token or self.host.desktop, body,
                                    key or uuid4().hex, self.host.epoch)
        finally:
            self.times.append((time.perf_counter() - start) * 1000)

    def area(self, name, action, token=None, key=None, **data):
        return self.request("work/" + name, {"action": action, "data": data}, token=token, key=key)

    def senses(self, action, **kwargs):
        return self.area("senses", action, **kwargs)["senses"]

    def signal(self, kind):
        return self.senses("signal", kind=kind)

    def join_audio(self):
        worker = self.host.sound.worker
        if worker:
            worker.join(3)
            verify(not worker.is_alive(), "stuck_audio_worker")

    def start_preview(self):
        self.speaker.started.clear()
        self.request("voice/preview", {"delay": 0})
        verify(self.speaker.started.wait(2), "no_start_receipt")

    def calibrate(self):
        self.stage = "simulated_profile"
        self.request("audio/select", dict(device_id="sim-speaker", alias="演练", profile="open"))
        self.start_preview()
        self.request("playback/stop", {})
        self.join_audio()
        self.request("audio/profiles/open", {}, method="PUT")
        verify(self.request()["audio"]["saved"], "no_saved_profile")

    def check_route(self, hour):
        self.stage = "audio_route"
        before = self.speaker.plays
        self.request("voice/preview", {"delay": 20})
        self.speaker.route = route = ("detached", "muted", "headphones")[hour % 3]
        self.join_audio()
        state = self.request()["audio"]
        verify(not state["ready"] and state["playback"]["state"] == "failed", "unsafe_audio_route")
        self.speaker.route = "speaker"
        verify(self.request()["audio"]["ready"] and self.speaker.plays == before, "unexpected_audio_retry")
        self.count[route] += 1

    def pair(self):
        code = self.request("pair/start", {})["pairing"]["code"]
        token = self.request("pair", {"code": code}, token="fixture")["token"]
        check = self.request(token=token)["check"]
        self.request("pair/approve", {"check": check, "companion": True})
        return token

    def task(self):
        self.stage = "task_and_companion"
        token = self.pair()
        uid = self.area("life", "add", title="演练任务")["result"]["id"]
        state = self.area("life", "task", id=uid, version=1, state="later")["life"]
        verify(state["tasks"][-1]["due"], "no_due")
        key = uuid4().hex
        for _ in range(2):
            self.area("life", "task", token=token, key=key, id=uid, version=2, state="done")
        try:
            self.area("life", "task", id=uid, version=1, state="later")
        except ValueError:
            self.count["stale_rejected"] += 1
        else:
            raise AssertionError("accepted_stale_snooze")
        self.old_task = uid
        self.count["task_cycles"] += 1
        return token

    def check_task(self, state):
        task = state["life"]["tasks"][-1]
        verify(task["id"] == self.old_task and task["state"] == "done" and task["version"] == 3
               and not (task["due"] or task["attempts"] or task["reminder"]), "duplicate_followup")

    def lock(self, token):
        self.stage = "session_lock"
        self.start_preview()
        self.active = False
        verify(not self.host.tick(), "lock_not_applied")
        self.join_audio()
        self.active = True
        try:
            self.request(token=token)
        except Denied:
            self.count["locked_revoke"] += 1
        else:
            raise AssertionError("stale_session")
        verify(self.request()["audio"]["playback"]["state"] == "stopped", "lock_did_not_stop")

    def cycle(self, hour):
        if hour == 0:
            self.stage = "morning"
            self.request("events", {"kind": "alarm"})
            delivery = self.request("events", {"kind": "activity"})["morning"]
            verify(delivery["outcome"] == "text_only" and delivery["delivery_id"], "bad_delivery")
            self.morning_id = delivery["delivery_id"]
            self.signal("alarm")
            verify(self.signal("activity")["delivery"], "wake_not_observed")
            self.count["morning_cycles"] += 1
        self.stage = "offline"
        self.signal("weather")
        self.signal("calendar")
        offline = self.signal("network_loss")
        verify(not offline["network"] and not offline["weather"] and not offline["calendar"],
               "stale_online_data")
        self.count["network_drop"] += 1
        token = self.task()
        self.lock(token)
        verify(self.signal("network_back")["network"], "network_not_restored")
        self.stage = "defer"
        scene = ("game", "work", "meeting", "quiet")[hour % 4]
        self.senses("scene", value=scene)
        verify(self.signal("reminder")["reminder"]["route"] == "defer", "interrupted_session")
        self.count[scene] += 1

    def minute(self, n):
        hour, minute = divmod(n, 60)
        if minute == 0:
            self.cycle(hour)
        if minute in (11, 22, 33, 44, 55):
            self.stage = "advance_observation"
            self.signal("advance")
        if minute == 11:
            self.stage = "expired_reminder"
            result = self.senses("scene", value="idle")
            verify(result["reminder"]["route"] == "expired", "overdue_replay")
            self.count["expired_reminders"] += 1
        if minute == 18:
            self.check_route(hour)
        if minute == 29:
            self.stage = "late_sync"
            self.request("events", {"kind": "late_sync"})
            verify(self.request()["morning"]["delivery_id"] == self.morning_id, "repeat_on_sync")
        if minute == 36 and hour % 6 == 5:
            self.boot()
        # 5 x 11 minutes + 10 x 30 seconds = one observation hour.
        # In the wake hour the two minutes of synthetic activity replace four samples.
        if minute >= (57 if hour == 0 else 55):
            self.stage = "synthetic_frames"
            first = self.senses("sample", slot="A", sample="offline" if minute == 58 else "full")
            second = self.senses("sample", slot="B", sample="covered" if minute == 59 else "full")
            if minute == 58:
                verify(first["cameras"]["A"]["result"] == "未知", "offline_confidence")
                self.count["camera_drop"] += 1
            verify(second["cameras"]["A"] == first["cameras"]["A"], "camera_crosstalk")
            self.count["synthetic_frames"] += 2
        self.stage = "local_heartbeat"
        self.seconds = (n + 1) * 60
        self.host.last_tick = 0
        state = self.request()
        self.check_task(state)
        verify(not state["senses"]["capture"] and not state["senses"]["output"], "sensor_leak")
        self.ticks += 1
        if minute == 59:
            expected = self.clock_origin + (hour + 1) * 3600
            verify(datetime.fromisoformat(state["senses"]["now"]).timestamp() == expected,
                   "observation_clock_drift")

    def wait(self, target):
        # Wall-clock mode never accelerates to make up for sleep or a slow request.
        if not self.live:
            return
        end = target + 60
        if time.monotonic() > end:
            self.overruns += 1
            return
        while True:
            delta = end - time.monotonic()
            if delta <= 0:
                return
            time.sleep(min(5, delta))
            if time.monotonic() > end + 5:
                self.overruns += 1
            self.request()

    def execute(self):
        with tempfile.TemporaryDirectory(prefix="halo-a18-") as folder, \
                patch("hub.LocalInput", return_value=SimpleNamespace(available=False)):
            self.folder = Path(folder) / "profile-replay"
            try:
                self.boot()
                self.calibrate()
                self.record()
                for n in range(self.hours * 60):
                    start = time.monotonic()
                    self.minute(n)
                    self.wait(start)
                    if n % 60 == 59:
                        self.record()
            finally:
                self.close()
            self.stage = "database_integrity"
            for db in self.folder.glob("*.sqlite3"):
                con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
                try:
                    verify(con.execute("PRAGMA integrity_check").fetchone() == ("ok",), "sqlite_corruption")
                    self.count["db_checked"] += 1
                finally:
                    con.close()
            self.stage = "done"

    def report(self):
        elapsed = time.monotonic() - self.started
        cpu = time.process_time() - self.cpu
        samples = sorted(self.times)
        response = {}
        if samples:
            response = {"mean": round(sum(samples)/len(samples), 3),
                        "p95": round(samples[math.ceil(len(samples)*.95)-1], 3),
                        "max": round(samples[-1], 3)}
        return dict(mode="wall_clock_with_synthetic_inputs" if self.live else "accelerated_replay",
                    synthetic_hours=round(self.seconds / 3600, 3), real_seconds=round(elapsed, 3),
                    cpu_seconds=round(cpu, 3), cpu_pct_one_core=round(cpu * 100 / max(.001, elapsed), 2),
                    host_calls=len(samples), host_ms=response, minute_ticks=self.ticks,
                    scenarios=dict(self.count), memory_mib=self.samples, schedule_overruns=self.overruns,
                    failures=self.failures, stage=self.stage, passed=not self.failures and not self.overruns)


def main():
    parser = argparse.ArgumentParser(description="Halo A18 无声隔离演练。默认加速回放一天，--hours 24 才会实际等待一天。")
    parser.add_argument("--hours", type=int, choices=range(1, 25), metavar="N",
                        help="实际运行小时数 1 至 24，仍使用模拟设备、网络和工作负载")
    args = parser.parse_args()
    run = Replay(args.hours)
    try:
        run.execute()
    except (KeyboardInterrupt, Exception) as exc:
        # Never print input data, filesystem paths, credentials or stack traces.
        run.failures.append(dict(stage=run.stage, tick=run.ticks, error=type(exc).__name__,
                                 check=str(exc) if isinstance(exc, AssertionError) else "stopped"))
    report = run.report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
