"""The only M0 event producer. No I/O, clock, device, credential or action access."""

from datetime import datetime, timedelta
from hashlib import sha256
import re


START = datetime.fromisoformat("2026-12-28T07:00:00+08:00")
SOURCES = {
    "alarm": "sim.alarm",
    "snooze": "sim.alarm",
    "cat": "sim.room",
    "back_to_bed": "sim.room",
    "activity": "sim.room",
    "awake": "sim.owner",
    "nap": "sim.sleep",
    "late_sync": "sim.sleep",
    "midnight": "sim.clock",
    "new_cycle": "sim.clock",
    "advance": "sim.clock",
}


def event_key(kind: str, event_id: str) -> str:
    if type(kind) is not str or kind not in SOURCES:
        raise ValueError("未知模拟事件")
    if type(event_id) is not str or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", event_id):
        raise ValueError("模拟事件编号无效")
    # Never persist a caller-provided string or use it as a command.
    return sha256(event_id.encode("ascii")).hexdigest()


def tick(now: datetime, kind: str) -> datetime:
    """An activity button means two continuous minutes out of bed have elapsed."""
    if kind == "midnight":
        return (now + timedelta(days=1)).replace(hour=0, minute=1)
    if kind == "new_cycle":
        start = now.replace(hour=7, minute=0)
        return start if start > now else start + timedelta(days=1)
    return now + timedelta(minutes={"advance": 11, "activity": 2}.get(kind, 0))


def simulated_event(kind: str, event_id: str, now: datetime) -> dict:
    """Emit a closed set of fields. An expired sync is history only."""
    key = event_key(kind, event_id)
    if now.utcoffset() is None:
        raise ValueError("模拟时钟需要时区")
    observed = now - timedelta(hours=1) if kind == "late_sync" else now
    return {
        "event_id": key,
        "source": SOURCES[kind],
        "observed_at": observed.isoformat(),
        "received_at": now.isoformat(),
        "subject": "unknown" if kind == "cat" else "sim-owner",
        "confidence": 1.0,
        "expires_at": (observed + timedelta(minutes=10)).isoformat(),
        "privacy": "synthetic",
        "payload": {"kind": kind, "duration_s": 120 if kind == "activity" else 0},
    }
