"""Sleep details for the owner window. No transport, account access or persistence."""
from datetime import datetime, timedelta
from functools import lru_cache
from senses_signals import normalize


def summaries(records, now):
    """Caller verifies the device grant and supplies minimal fields. One main sleep per wake date."""
    dates = {}
    seen = set()
    for source, raw in records:
        if source not in ("oura", "health"):
            raise ValueError("不支持的睡眠来源")
        event = normalize(source, raw, now)
        uid = event["event_id"]
        if event["kind"] != "sleep_end" or uid in seen:
            continue
        seen.add(uid)
        p = event["payload"]
        start, end = (datetime.fromisoformat(p[k]) for k in ("start", "end"))
        date = end.date()
        if not 0 <= (now.date() - date).days < 7:
            continue
        minutes = p["duration_s"] // 60
        if minutes <= dates.get(date, {}).get("minutes", 0):
            continue
        dates[date] = dict(day=date.isoformat(), start=start.strftime("%H:%M"),
                           end=end.strftime("%H:%M"), minutes=minutes)
    return [dates[day] for day in sorted(dates)]


def oura_nights(documents, now):
    """Reduce authorized Oura v2 sleep documents to the fields used by the seven-night view."""
    def records():
        for doc in documents:
            if not isinstance(doc,dict):
                raise ValueError("睡眠记录格式错误")
            if doc.get("type") != "long_sleep" or doc.get("total_sleep_duration") is None:
                continue
            yield "oura", dict(id=doc.get("id"), start=doc.get("bedtime_start"), end=doc.get("bedtime_end"),
                               observed_at=doc.get("bedtime_end"), main=True,
                               duration_s=doc.get("total_sleep_duration"))
    return summaries(records(), now)


@lru_cache(maxsize=2)
def example_week(day):
    now = datetime.fromisoformat(day+"T12:00:00+08:00")
    records = []
    for n, minutes in enumerate((417, 460, 408, 431, 485, 476, 452)):
        end = (now - timedelta(days=6-n)).replace(hour=7, minute=(29*n+20)%60)
        start = end - timedelta(minutes=minutes+16)
        records.append(dict(id=f"fixture-{n}", bedtime_start=start.isoformat(), bedtime_end=end.isoformat(),
                            type="long_sleep", total_sleep_duration=minutes*60))
    return oura_nights(records, now)
