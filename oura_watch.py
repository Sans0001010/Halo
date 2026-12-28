"""Opt-in, owner-only observation. No calls to the morning, attention or AI subsystems."""
from datetime import datetime, timedelta
from hashlib import sha256
import secrets
from urllib.parse import urlencode

import oura_link as api
from storage import Store

FRESH = 600
DAYS = 14
FAST, SLOW = 120, 1800
ERRORS = {"throttle": "Oura 限流，稍后重试", "access": "请核对 Oura 授权和会员",
          "network": "同步中断，稍后重试", "format": "睡眠记录不完整，稍后重试"}


def local_now():
    return datetime.now().astimezone()


def morning(dt):
    return 6 <= dt.hour < 14


def interval(dt):
    """Don't sleep across the beginning of the fast window."""
    if morning(dt):
        return FAST
    if dt.hour < 6:
        start = dt.replace(hour=6, minute=0, second=0, microsecond=0)
        return max(1, min(SLOW, int(start.timestamp()) - int(dt.timestamp())))
    return SLOW


def allowed(grant):
    return bool(grant and "daily" in grant.get("scopes", ["daily"]))


def recent(watch, now):
    earliest = str(now.date() - timedelta(days=DAYS-1))
    return [e for e in watch.get("events", []) if earliest <= e["day"] <= str(now.date())]


def change(grant, action, key, now):
    api.check(grant, "请先连接 Oura。")
    w = grant.setdefault("wake", {})
    w["events"] = recent(w, now)
    if action in ("wake_start", "wake_pause"):
        start = action == "wake_start"
        api.check(not start or allowed(grant), "请先授权 Oura 的 Daily 权限。")
        if bool(w.get("on")) != start:
            w.update(on=start, version=secrets.token_hex(12), due=0, error="", failures=0)
        return
    api.check(action in ("wake_yes", "wake_no", "wake_clear"), "不支持的观察操作。")
    event = next((e for e in w["events"] if e["key"] == key and e["kind"] == "possible"), None)
    api.check(event is not None, "这次判断已过期，请刷新。")
    event["review"] = {"wake_yes": "yes", "wake_no": "no", "wake_clear": ""}[action]


def summary(grant, now):
    """Only for the local owner's health window. No raw documents or remote identifiers."""
    w = grant.get("wake", {})
    events = recent(w, now)
    samples = [e for e in events if e["kind"] in ("possible", "late")]
    reviewed = [e for e in samples if e.get("review")]
    checked = w.get("checked", 0)
    def display(t, fmt):
        return datetime.fromtimestamp(t).strftime(fmt) if t else ""
    rows = []
    for event in reversed(events):
        if event["kind"] == "baseline":
            continue
        rows.append(dict(key=event["key"], day=event["day"][5:].replace("-", "/"),
                         end=display(event["end"], "%H:%M:%S"), seen=display(event["seen"], "%H:%M:%S"),
                         delay=event["seen"]-event["end"], kind=event["kind"],
                         revised=bool(event.get("revised")), review=event.get("review", "")))
    active = bool(w.get("on") and allowed(grant))
    issue = ERRORS.get(w.get("error"), "")
    if not allowed(grant):
        issue = "需要 Daily 权限"
    elif active and w.get("due") and now.timestamp() > w["due"] + 90:
        issue = "等待主机恢复同步"
    return dict(enabled=active, available=allowed(grant), started=bool(w.get("version")),
                checked=display(checked, "%m/%d %H:%M"), issue=issue,
                samples=len(samples), reviewed=len(reviewed),
                falseCount=sum(e["review"] == "no" for e in reviewed), rows=rows)


class Incomplete(Exception):
    pass


class Cancelled(Exception):
    pass


def read_sleep(grant, now, live):
    query = dict(start_date=str(now.date()-timedelta(days=1)), end_date=now.isoformat(timespec="seconds"),
                 fields="id,type,bedtime_start,bedtime_end,total_sleep_duration")
    records = []
    for _ in range(4):
        if not live():
            raise Cancelled()
        page = api.request(api.SLEEP+"?"+urlencode(query), access=grant["access"])
        rows = page.get("data")
        if not isinstance(rows, list) or len(rows) > 512:
            raise Incomplete()
        records.extend(rows)
        token = page.get("next_token")
        if not token:
            return records
        if not api.valid(token, 4096) or token == query.get("next_token"):
            raise Incomplete()
        query["next_token"] = token
    raise Incomplete()


def main_sleep(records, now):
    """Prefer the longest complete main sleep per local end date, irrespective of page order."""
    days = {}
    for row in records:
        if not isinstance(row, dict) or not row.get("type"):
            raise Incomplete()
        if row["type"] != "long_sleep":
            continue
        if row.get("bedtime_end") is None or row.get("total_sleep_duration") is None:
            continue  # still in progress
        try:
            start, end = (datetime.fromisoformat(row[k]) for k in ("bedtime_start", "bedtime_end"))
            if not start.tzinfo or not end.tzinfo:
                raise Incomplete()
            length = row["total_sleep_duration"]
            if type(length) is not int or not 0 < length <= min(86400, (end-start).total_seconds()):
                raise Incomplete()
            if not api.valid(row["id"], 512):
                raise Incomplete()
            # A one-way local fingerprint handles a revised record crossing midnight.
            tag = sha256(row["id"].encode("ascii")).hexdigest()[:24]
        except (TypeError, KeyError, ValueError, OverflowError):
            raise Incomplete() from None
        day = end.astimezone(now.tzinfo).date()
        if end > now or not 0 <= (now.date()-day).days <= 1:
            continue
        item = (length, int(end.timestamp()), tag)
        days[str(day)] = max(days.get(str(day), item), item)
    return days


def observe(w, days, now, continuous):
    seen = int(now.timestamp())
    events = recent(w, now)
    for day, (_, end, tag) in sorted(days.items()):
        previous = next((e for e in events if e["tag"] == tag or e["day"] == day), None)
        if previous:
            # Preserve the original observation and owner feedback, even after a revision.
            if abs(end-previous["end"]) >= 60:
                previous["revised"] = True
            continue
        at = datetime.fromtimestamp(end, now.tzinfo)
        if not w.get("checked"):
            kind = "baseline"
        elif not continuous or end < w.get("since", seen):
            kind = "gap"
        elif not morning(at):
            kind = "outside"
        elif at.date() != now.date() or not morning(now) or seen-end > FRESH:
            kind = "late"
        else:
            kind = "possible"
        events.append(dict(day=day, tag=tag, key=secrets.token_hex(8), end=end, seen=seen, kind=kind))
    if not continuous:
        w["since"] = seen
    w.update(events=sorted(events, key=lambda e: e["day"])[-DAYS:], checked=seen, error="", failures=0,
             due=seen+interval(now))


class Observer:
    def __init__(self, host, folder, clock=local_now):
        self.host, self.folder, self.clock = host, folder, clock
        self.session = None
        self.db = None

    def usable(self):
        h = self.host
        return not (h.demo or h.closing.is_set() or h.privacy or h.guest) and h.active()

    def step(self):
        epoch = self.host.epoch
        path = self.folder/"device-links.sqlite3"
        if (not self.usable() or self.folder.is_symlink() or path.is_symlink() or not path.is_file()):
            self.session = None
            return
        if self.db is None:
            self.db = Store(path)
        db = self.db
        now = self.clock()
        grant = db.load().get("oura", {})
        w = grant.get("wake", {})
        if w and len(recent(w, now)) < len(w.get("events", [])):
            with db.edit() as data:
                current = data.get("oura", {}).get("wake")
                if current:
                    current["events"] = recent(current, now)
        if not (allowed(grant) and w.get("on") and w.get("version")):
            self.session = None
            return
        version = w["version"]
        stamp = int(now.timestamp())
        session = (epoch, version)
        due = w.get("due", 0)
        if stamp < due <= stamp+3600:
            return
        continuous = (self.session == session and not w.get("error") and
                      w.get("checked", 0) <= stamp <= due+30)
        self.session = None

        def permitted():
            return self.usable() and self.host.epoch == epoch

        def same(account):
            opt = account.get("wake", {})
            return opt.get("on") and opt.get("version") == version and allowed(account)

        def live():
            return permitted() and same(db.load().get("oura", {}))

        problem = ""
        try:
            grant = api.current(db, lambda account: permitted() and same(account))
            if not same(grant):
                return
            rows = read_sleep(grant, self.clock(), live)
            days = main_sleep(rows, now)
        except Cancelled:
            return
        except api.RateLimited:
            problem = "throttle"
        except api.AccessDenied:
            problem = "access"
        except Incomplete:
            problem = "format"
        except api.LinkError:
            problem = "network"
        if not permitted():
            return
        now = self.clock()
        finished = int(now.timestamp())
        with db.edit() as data:
            account = data.get("oura", {})
            if not permitted() or not same(account):
                return
            w = account["wake"]
            if problem:
                n = min(6, w.get("failures", 0)+1)
                delay = max(interval(now), min(3600, FAST*2**(n-1)))
                if problem in ("throttle", "access"):
                    delay = max(SLOW, delay)
                w.update(error=problem, failures=n, due=finished+delay)
            else:
                observe(w, days, now, continuous and 0 <= finished-stamp <= 45)
        self.session = session

    def run(self):
        while not self.host.closing.is_set():
            try:
                self.step()
            except Exception:
                # Never log private response bodies. A stale check time is visible in Health.
                self.session = None
            self.host.closing.wait(10)
