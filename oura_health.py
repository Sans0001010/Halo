"""Allowlisted Oura v2 fields, reduced directly to owner-window values. No storage or network."""
from datetime import datetime, timedelta, timezone
import math
import re
from sleep_summary import oura_nights

HEALTH_BASE = "/v2/usercollection/"
profiles = {
    "sleep": ("daily",),
    "health": ("daily", "heartrate", "stress", "spo2", "heart_health", "workout", "session", "ring_configuration"),
}
profiles["full"] = profiles["health"] + ("tag", "personal", "email")

# Schema names and units from Oura v2. Reject arbitrary paths and never request tag comments.
ROUTES = {
    "sleep": ("daily", "id,type,bedtime_start,bedtime_end,total_sleep_duration"),
    "daily_sleep": ("daily", "day,score"),
    "daily_readiness": ("daily", "day,score"),
    "daily_activity": ("daily", "day,score,steps,active_calories"),
    "heartrate": ("heartrate", "timestamp,bpm"),
    "daily_stress": ("stress", "day,stress_high,recovery_high"),
    "daily_spo2": ("spo2", "day,spo2_percentage"),
    "daily_cardiovascular_age": ("heart_health", "day,vascular_age"),
    "vO2_max": ("heart_health", "day,vo2_max"),
    "workout": ("workout", "day,start_datetime,end_datetime"),
    "session": ("session", "day,start_datetime,end_datetime"),
    "enhanced_tag": ("tag", "start_day"),
    "ring_configuration": ("ring_configuration", "hardware_type,size,set_up_at,firmware_version"),
    "personal_info": ("personal", ""),
}


def scope_set(value):
    if isinstance(value, str):
        value = re.split(r"[\s,]+", value.strip())
    if type(value) not in (list, tuple) or not value or len(value) > 32:
        return set()
    # In responses Oura can namespace each scope. Requests use the bare names.
    result = set()
    for item in value:
        if type(item) is not str:
            return set()
        key = item.removeprefix("extapi:")
        if key == "spo2Daily":
            key = "spo2"
        if not re.fullmatch("[a-z0-9_]+", key):
            return set()
        result.add(key)
    return result


def date_bounds(name, now):
    # Timestamp-based collections stop at midnight when given a bare end date.
    # A zoned upper bound includes this morning without requesting a future day.
    if name in ("sleep", "daily_activity", "workout", "session"):
        end = now.isoformat(timespec="seconds")
    else:
        end = now.date().isoformat()
    return {"start_date": str(now.date() - timedelta(days=6)), "end_date": end}


def queries(mode, granted, now):
    scopes = set(profiles[mode]).intersection(granted)
    for name, (scope, fields) in ROUTES.items():
        if mode == "sleep" and name != "sleep":
            continue
        if scope not in scopes and not (name == "personal_info" and "email" in scopes):
            continue
        query = {}
        if fields:
            query["fields"] = fields
        if name == "heartrate":
            begin = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6)
            query.update(start_datetime=begin.astimezone(timezone.utc).isoformat(timespec="seconds"),
                         end_datetime=now.astimezone(timezone.utc).isoformat(timespec="seconds"))
        elif name not in ("personal_info", "ring_configuration"):
            query.update(date_bounds(name, now))
        yield name, query


def number(raw, maximum=1_000_000):
    return raw if type(raw) in (int, float) and 0 <= raw <= maximum and math.isfinite(raw) else None


def instant(raw, now):
    if not isinstance(raw, str) or len(raw) > 48:
        return None
    try:
        t = datetime.fromisoformat(raw)
        if t.tzinfo:
            return t.astimezone(now.tzinfo)
    except (OverflowError, ValueError):
        pass
    return None


def reduce_health(pages, problems, scopes, now):
    """Build seven local days. Never pass raw IDs, notes, profile strings or samples to the UI."""
    days = {(now.date()-timedelta(days=i)).isoformat(): {} for i in range(6,-1,-1)}
    info = {}
    nights = []
    errors = dict(problems)
    def value(dest, key, raw, maximum=1_000_000, scale=1):
        n = number(raw, maximum)
        if n is not None:
            dest[key] = round(n*scale, 1) if key in ("spo2","vo2","weight","height") else int(n*scale)

    for row in pages.get("sleep", []):
        try:
            nights.extend(oura_nights([row], now))
        except (ValueError, TypeError, OverflowError, KeyError):
            errors["sleep"] = "记录格式异常"
    selected = {}
    for item in sorted(nights, key=lambda item: item["minutes"]):
        if item["day"] in days:
            selected[item["day"]] = item
    for name, rows in pages.items():
        if name in ("sleep","personal_info","ring_configuration"):
            continue
        for row in rows:
            if not isinstance(row, dict):
                errors[name] = "记录格式异常"
                continue
            if name == "heartrate":
                t = instant(row.get("timestamp"), now)
                bpm = number(row.get("bpm"), 400)
                if not t or t > now or str(t.date()) not in days or not bpm:
                    continue
                day = days[str(t.date())]
                day["pulseLow"] = min(int(bpm),day.get("pulseLow",400))
                day["pulseHigh"] = max(int(bpm),day.get("pulseHigh",0))
                if t.isoformat() > day.get("_at",""):
                    day.update(pulse=int(bpm),pulseTime=t.strftime("%H:%M"),_at=t.isoformat())
                continue
            date = row.get("start_day" if name=="enhanced_tag" else "day")
            if not isinstance(date,str) or date not in days:
                continue
            day = days[date]
            if name in ("daily_activity","daily_readiness","daily_sleep"):
                value(day, name[6:]+"Score", row.get("score"), 100)
                if name=="daily_activity":
                    value(day,"steps",row.get("steps"))
                    value(day,"calories",row.get("active_calories"))
            elif name=="daily_stress":
                value(day,"stress",row.get("stress_high"),90000,1/60)
                value(day,"recovery",row.get("recovery_high"),90000,1/60)
            elif name=="daily_spo2":
                spo = row.get("spo2_percentage")
                if isinstance(spo,dict):
                    value(day,"spo2",spo.get("average"),100)
            elif name=="daily_cardiovascular_age":
                value(day,"vascular",row.get("vascular_age"),150)
            elif name=="vO2_max":
                value(day,"vo2",row.get("vo2_max"),200)
            elif name=="enhanced_tag":
                day["tags"] = day.get("tags",0)+1
            elif name in ("session","workout"):
                start,end = (instant(row.get(key+"_datetime"),now) for key in ("start","end"))
                if start and end and start < end <= now and (end-start).total_seconds() <= 86400:
                    day[name+"Count"] = day.get(name+"Count",0)+1
                    day[name+"Seconds"] = day.get(name+"Seconds",0)+int((end-start).total_seconds())
    for day in days.values():
        day.pop("_at",None)

    rings = [r for r in pages.get("ring_configuration",[]) if isinstance(r,dict)]
    if rings and "ring_configuration" in scopes:
        r = max(rings,key=lambda d:str(d.get("set_up_at") or ""))
        version = r.get("firmware_version")
        if isinstance(version,str) and re.fullmatch(r"[0-9.]{1,24}",version):
            info["firmware"] = version
        model = r.get("hardware_type")
        if isinstance(model,str) and re.fullmatch(r"(gen[1-4]m?|or5)",model):
            info["ring"] = "Oura Ring "+model.removeprefix("gen").removeprefix("or")
        value(info,"size",r.get("size"),30)
    person = next((p for p in pages.get("personal_info",[]) if isinstance(p,dict)), {})
    if "email" in scopes:
        email = person.get("email")
        if isinstance(email,str) and re.fullmatch(r"[^@\s]+@[^@\s]+",email):
            info["email"] = (email[0] if email[0].isalnum() else "•")+"•••@•••"
    if "personal" in scopes:
        value(info,"age",person.get("age"),130)
        value(info,"weight",person.get("weight"),700)
        value(info,"height",person.get("height"),3,100)
    return dict(nights=[selected[d] for d in sorted(selected)],
                days=[dict(day=date,**day) for date,day in days.items()],
                profile=info, errors=errors, scopes=sorted(scopes), sync=now.strftime("%H:%M"))
