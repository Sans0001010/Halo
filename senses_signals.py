"""Pure adapters for already-authorized, minimal local facts. No credentials or I/O.

The WSGI/HTTP host does NOT expose normalize(). It accepts named synthetic
scenarios only. Transports must authenticate the owner and authorized source
before future use of these functions. Provider-specific raw data never enters
the observation state.
"""
from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite
import re


def check(ok, text="信号格式不正确"):
    if not ok:
        raise ValueError(text)


def parse(value):
    try:
        check(type(value) is str and len(value) <= 40)
        when = datetime.fromisoformat(value)
        check(when.utcoffset() is not None)
        return when
    except (ValueError, OverflowError):
        raise ValueError("时间必须是带时区的日期") from None


def number(value, low, high):
    check(type(value) in (float, int) and low <= value <= high and isfinite(value))
    return value


def label(value, limit):
    check(type(value) is str and value.isprintable() and 0 < len(value.strip()) <= limit)
    return value.strip()


def hashed(value):
    check(type(value) is str and re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", value))
    return sha256(value.encode("ascii")).hexdigest()[:32]


FIELDS = {
    "shortcut": {"kind"},
    "oura": {"start", "end", "duration_s", "main"},
    "health": {"start", "end", "duration_s", "main"},
    "desktop": {"kind"},
    "room": {"kind", "duration_s"},
    "owner": {"kind"},
    "weather": {"place", "degrees", "unit", "summary"},
    "calendar": {"title", "start", "end"},
}
KINDS = {
    "shortcut": ("alarm", "snooze"),
    "desktop": ("interaction", "unlock", "meeting", "game", "work", "idle"),
    "room": ("activity", "returned", "pet"),
    "owner": ("awake", "skip"),
}


def normalize(source: str, sample: dict, now: datetime) -> dict:
    """Validate a field-reduced source record. Output timestamps use the receiving zone."""
    check(type(source) is str and source in FIELDS and type(sample) is dict)
    check(set(sample) == FIELDS[source] | {"observed_at", "id"}, "字段不符合最小授权范围")
    check(isinstance(now, datetime) and now.utcoffset() is not None)
    observed = parse(sample["observed_at"]).astimezone(now.tzinfo)
    check(observed <= now, "不接受尚未发生的信号")
    key = hashed(sample["id"])
    origin = source
    payload = {}
    lifetime = timedelta(minutes=10)
    if source in KINDS:
        kind = sample["kind"]
        check(kind in KINDS[source])
        if source == "room":
            duration = sample["duration_s"]
            check(type(duration) is int and 0 <= duration <= 86400)
            payload["duration_s"] = duration
            if kind == "activity" and duration < 120:
                kind = "brief"
    elif source == "weather":
        kind = "weather"
        lifetime = timedelta(minutes=60)
        check(sample["unit"] in ("C", "F"))
        temp = number(sample["degrees"], -100, 150)
        payload = dict(place=label(sample["place"], 32), degrees=temp,
                       unit=sample["unit"], summary=label(sample["summary"], 40))
    else:
        begin = parse(sample["start"]).astimezone(now.tzinfo)
        end = parse(sample["end"]).astimezone(now.tzinfo)
        check(begin < end)
        payload = dict(start=begin.isoformat(), end=end.isoformat())
        if source == "calendar":
            kind = "calendar"
            payload["title"] = label(sample["title"], 64)
            lifetime = min(timedelta(hours=12), end - observed)
        else:
            check(type(sample["main"]) is bool and end == observed, "请按实际睡眠结束时刻回传")
            duration = sample["duration_s"]
            check(type(duration) is int and 0 < duration <= min((end - begin).total_seconds(), 86400))
            kind = "sleep_end" if sample["main"] else "nap"
            # Oura and Health can describe a single underlying sleep. Canonicalize
            # by UTC interval, never by source/transport or the sync timestamp.
            origin = "sleep"
            key = hashed(f"{int(begin.timestamp())}:{int(end.timestamp())}")
            payload["duration_s"] = duration
    event_id = hashed(origin + ":" + key)
    return dict(event_id=event_id, source=source, origin=origin, kind=kind,
                observed_at=observed.isoformat(), received_at=now.isoformat(),
                expires_at=(observed + lifetime).isoformat(),
                subject="unknown" if kind in ("brief", "pet", "unlock", "activity") else "owner",
                privacy="private", confidence=1, payload=payload)


def fixture(kind: str, now: datetime, serial: int) -> dict:
    """Render a synthetic event using the exact same input contract as the adapters."""
    data = dict(observed_at=now.isoformat(), id=f"sim-{serial}")
    if kind in ("sleep_end", "health_copy", "late_sync", "nap"):
        end = now - (timedelta(hours=36) if kind == "late_sync" else timedelta(0))
        minutes = 30 if kind == "nap" else 425
        source = "health" if kind == "health_copy" else "oura"
        data.update(start=(end - timedelta(minutes=minutes)).isoformat(), end=end.isoformat(),
                    duration_s=minutes * 60, main=kind != "nap", observed_at=end.isoformat())
    elif kind in ("weather", "old_weather"):
        source = "weather"
        if kind == "old_weather":
            data["observed_at"] = (now - timedelta(hours=3)).isoformat()
        data.update(place="示例城市", degrees=19, unit="C", summary="晴")
    elif kind == "calendar":
        source = "calendar"
        data.update(start=(now + timedelta(hours=1)).isoformat(), end=(now + timedelta(hours=2)).isoformat(),
                    title="项目讨论")
    else:
        source = next((s for s, options in KINDS.items() if kind in options), None)
        check(source is not None, "未知演练信号")
        data.update(kind=kind)
        if source == "room":
            data.update(duration_s=120 if kind == "activity" else 0)
    event = normalize(source, data, now)
    event["privacy"] = "synthetic"
    return event
