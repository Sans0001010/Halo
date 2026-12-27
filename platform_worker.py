"""Trusted interpreter for two bounded declarative operations and one test fixture.

Called with python -I -S -B. No plugin-supplied source is imported, evaluated or
deserialized. The worker is a fixed JSON interpreter, not a sandbox for Python.
"""
import json
import sys


def tile(request):
    # A synthetic single-channel probability map, never a full frame.
    sample = request["sample"]
    values = sample["tile"]
    if (type(values) is not list or len(values) != 64 or
            not all(type(x) is int and 0 <= x <= 255 for x in values)):
        raise ValueError
    quality = sample["quality"]
    if quality not in ("clear", "occluded", "frozen", "shifted", "offline"):
        raise ValueError
    if quality != "clear":
        return {"level": "unknown", "quality": quality}
    threshold = request["threshold"]
    if type(threshold) is not int or not 10 <= threshold <= 60:
        raise ValueError
    count = sum(v >= 128 for v in values)
    level = "empty" if count == 0 else "low" if count * 100 < threshold * 64 else "full"
    return {"level": level, "quality": quality}


def pulse(request):
    n = request["sample"]
    if type(n) is not int or not 0 <= n <= 86400:
        raise ValueError
    return {"pulse": n, "online": True}


def reminder(request):
    # Only synthetic data and two whitelisted boolean rules are accepted.
    rules = request["rules"]
    if (type(rules) is not dict or set(rules) != {"cancel_if_done", "recover", "startup"} or
            any(type(v) is not bool for v in rules.values())):
        raise ValueError
    if request["stage"] == "boot":
        if not rules["startup"]:
            return {"started": False, "recovered": []}
        recovered = ["open"] if rules["recover"] else []
        return {"started": True, "recovered": recovered}
    events = request["events"]
    if type(events) is not list or len(events) > 12 or any(
            x not in ("snooze", "done", "sync", "due") for x in events):
        raise ValueError
    pending = completed = False
    reminders = 0
    for event in events:
        if event == "snooze":
            pending = not completed
        if event == "done":
            completed = True
        if event == "sync" and completed and rules["cancel_if_done"]:
            pending = False
        if event == "due" and pending:
            reminders += 1
            pending = False
    return {"reminders": reminders}


def no_external_effects(name, args):
    # Defense in depth for a fixed interpreter. Never permit external plugin code.
    if name.startswith(("socket.", "subprocess.", "os.", "ctypes.", "winreg.")) or name in {
            "open", "import", "exec", "compile"}:
        raise PermissionError


if __name__ == "__main__":
    handlers = {"food-tile.v1": tile, "pulse.v1": pulse, "check-reminder": reminder}
    sys.addaudithook(no_external_effects)
    try:
        raw = sys.stdin.buffer.read(2049)
        if len(raw) > 2048:
            raise ValueError
        data = json.loads(raw.decode("ascii"))
        result = handlers[data["op"]](data)
        sys.stdout.buffer.write(json.dumps(result).encode("ascii"))
    except (ValueError, TypeError, KeyError, PermissionError, RecursionError):
        raise SystemExit(2)
