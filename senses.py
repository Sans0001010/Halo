"""M3/M4 local observation lab. Real sensors and accounts have no active transport.

The host serializes calls per profile. State is written as one DPAPI-protected
transaction. The observation lab never invokes the actual audio or notification
pipeline. Only the two explicit owner toggles affect real host privacy policy.
"""
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
import re
from uuid import uuid4

from senses_signals import check, fixture, parse
from senses_vision import (BOWL, MASK, ROOM, FAULTS, LABELS, LIGHTS, LEVELS, calibrate,
                           fixture as synthesize, measure, zone, zone_change)
from storage import Store


SIGNALS = {
    "alarm": "闹钟停止", "activity": "持续离床两分钟", "interaction": "本人操作电脑",
    "awake": "本人确认起床", "snooze": "稍后提醒", "returned": "重新躺下",
    "pet": "猫经过", "unlock": "自动解锁", "sleep_end": "主睡眠结束",
    "health_copy": "重复健康记录", "late_sync": "迟到的睡眠数据", "nap": "午睡",
    "skip": "今天不播", "weather": "天气更新", "old_weather": "天气过期",
    "calendar": "今日日程", "advance": "推进 11 分钟", "midnight": "跨过午夜",
    "night": "深夜仍在电脑前", "next": "新主睡眠周期", "network_loss": "网络离线",
    "network_back": "恢复网络", "reminder": "普通提醒到期",
}
SCENES = {
    "idle": "空闲", "meeting": "会议中", "game": "对局中", "work": "专注创作",
    "visitor": "有访客", "quiet": "安静时段", "locked": "锁屏", "boot": "重启未登录",
    "logged_out": "已注销", "switched": "切换用户", "sleep": "系统休眠",
}
HELD = {"locked", "boot", "logged_out", "switched", "sleep"}
ROUTES = {
    "idle": "等待证据", "observe": "仅记录", "defer": "稍后处理",
    "blocked": "不投递", "private": "私密提示", "expired": "已过期",
}
SOURCES = [
    ("iPhone 闹钟", "仅指定闹钟的停止、稍后、时间与去重编号", "需独立的快捷指令授权"),
    ("Oura / 健康", "主睡眠起止、时长和所属日期。按来源单独申请", "待核对设备、会员与读取权限"),
    ("天气", "机主指定城市、单位、来源和更新时间", "未设置城市或数据提供方"),
    ("日程", "已选日历的事件名称与起止，不读参与人和正文", "需选择日历并授权"),
    ("电脑情境", "是否本人操作、会议、对局或创作。不读屏幕正文", "需选择要观察的软件"),
    ("卧室摄像头 A", "选定区域的临时子码流、遮挡、离床持续时长。关闭音频", "核实型号、视角与授权取流方式"),
    ("电脑房摄像头 B", "选定区域的临时子码流和猫碗质量。关闭音频", "单独核对设备编号、网络和授权"),
]


def _camera(name):
    return dict(name=name, enabled=True, area=list(BOWL), mask=list(MASK), light="day",
                room_area=list(ROOM), activity="尚未观察", room_at=None,
                refs={mode: calibrate(BOWL, MASK, mode) for mode in LIGHTS},
                status="等待样本", result="未知", reason="尚无合成样本", last=None, valid=None,
                streak=0, filled=0, alert=False, notices=0, visible=0, sample=None)


def _fresh():
    return dict(version=1, serial=0, now="2026-12-28T07:00:00+08:00", cycle=1,
                privacy=False, guest=False, home="home", scene="idle", network=True,
                start="05:00", end="11:00", late="23:30", schedule="daily",
                events=[], history=[], weather=None, calendar=None, sleep_card=None, reminder=None,
                observations=0, delivery=None, skip=False, nap=False, late_note=False,
                cameras={"A": _camera("卧室"), "B": _camera("电脑房")})


def _window(state, now):
    at = now.strftime("%H:%M")
    start, end = state["start"], state["end"]
    within = start <= at < end if start < end else at >= start or at < end
    # After midnight in an overnight window, the start date owns weekday policy.
    owner_date = now - timedelta(days=int(start > end and at < end))
    return within and (state["schedule"] == "daily" or owner_date.weekday() < 5)


def _quiet(s):
    return s["privacy"] or s["guest"]


def _route(s):
    if _quiet(s) or s["scene"] in HELD:
        return "blocked"
    if s["scene"] == "visitor" or s["home"] != "home":
        return "private"
    if s["scene"] in ("game", "work", "meeting", "quiet"):
        return "defer"
    return "observe"


def _at(state):
    return parse(state["now"])


def _log(state, text):
    state["history"] = ([dict(at=state["now"], text=text)] + state["history"])[:10]


def _camera_unknown(cam, code):
    cam.update(result="未知", reason=FAULTS[code], streak=0, filled=0, visible=0,
               status={"offline": "离线", "pause": "已暂停", "privacy": "已停止"}.get(code, "待复核"))


def _advance(s, seconds):
    now = _at(s) + timedelta(seconds=seconds)
    s["now"] = now.isoformat()
    s["events"] = [e for e in s["events"] if parse(e["expires_at"]) > now]
    for key in ("weather", "calendar"):
        if s[key] and parse(s[key]["expires_at"]) <= now:
            s[key] = None
    for cam in s["cameras"].values():
        if cam["room_at"] and (now - parse(cam["room_at"])).total_seconds() > 90:
            cam.update(activity="未知", room_at=None)
        if cam["last"] and cam["status"] == "在线" and (now - parse(cam["last"])).total_seconds() > 90:
            _camera_unknown(cam, "stale")
    s["history"] = [e for e in s["history"] if (now - parse(e["at"])).days < 30]


def _receipt(s):
    now = _at(s)
    facts = {e["kind"]: e for e in s["events"] if parse(e["expires_at"]) > now}
    if "awake" in facts:
        return [facts["awake"]]
    sustained = facts.get("activity")
    if not sustained or sustained["payload"]["duration_s"] < 120:
        return []
    for key in ("alarm", "interaction", "sleep_end"):
        secondary = facts.get(key)
        if secondary and secondary["origin"] != sustained["origin"]:
            return [sustained, secondary]
    return []


def _decision(s):
    """Return a short, auditable explanation. Never publish or send messages."""
    if _quiet(s):
        return "感知已暂停", "隐私或访客模式已开启。临时证据已清空。", "blocked"
    if s["scene"] in HELD:
        return "不可投递", f"模拟{SCENES[s['scene']]}，不操作桌面或补发过期提醒。", "blocked"
    if s["delivery"]:
        return "已记录一次", "本次主睡眠周期已完成观察。迟到的同步只更新卡片。", "observe"
    if s["skip"] or s["nap"]:
        return "休息中", "今天不播。" if s["skip"] else "午睡不会开启新的主睡眠周期。", "blocked"
    if not _window(s, _at(s)):
        return "休息中", "已离开模拟晨间窗口，等待下一次主睡眠。", "expired"
    if s["home"] != "home":
        return "在家状态未确认", "保留私密提示，不在家中外放。", "private"
    evidence = _receipt(s)
    if not evidence:
        if s["events"]:
            return "可能已醒", "需要持续离床两分钟与另一类独立证据。", "idle"
        return "休息中", "还没有可用的起床证据，继续等待。", "idle"
    route = _route(s)
    if route != "observe":
        return "等待合适时机", f"模拟{SCENES[s['scene']]}，证据过期后将跳过。", route
    return "已起床", "条件满足，仅记录一次观察结果。", "observe"


def _briefing(s):
    lines = ["早上好。"]
    if s["weather"]:
        item = s["weather"]["payload"]
        lines.append(f"{item['place']}{item['summary']}，{item['degrees']} °{item['unit']}。")
    if s["calendar"]:
        agenda = s["calendar"]["payload"]
        lines.append(f"{parse(agenda['start']):%H:%M} 有{agenda['title']}。")
    if any(c["alert"] and c["result"] in ("空碗", "偏少") for c in s["cameras"].values()):
        lines.append("请检查一下猫粮。")
    return "".join(lines) + "想先安排哪件事？"


def _evaluate(s):
    if _decision(s)[0] == "已起床":
        receipt = _receipt(s)
        s["observations"] += 1
        s["delivery"] = dict(id=uuid4().hex, at=s["now"], cycle=s["cycle"],
                             evidence=[SIGNALS[e["kind"]] for e in receipt],
                             evidence_ids=[e["event_id"] for e in receipt],
                             text=_briefing(s), channel="observation", outcome="recorded")
        _log(s, "形成晨报预览，本周期不重复记录")
    ticket = s["reminder"]
    if ticket and ticket["route"] in ("defer", "blocked"):
        if parse(ticket["expires"]) <= _at(s):
            ticket["route"] = "expired"
        else:
            ticket["route"] = _route(s)


def _observe(s, kind):
    if kind == "next":
        now = _at(s)
        h, m = map(int, s["start"].split(":"))
        anchor = now.replace(hour=h, minute=m, second=0)
        if s["start"] <= "07:00" < s["end"]:
            anchor = anchor.replace(hour=7, minute=0)
        if anchor <= now:
            anchor += timedelta(days=1)
        _advance(s, (anchor - now).total_seconds())
        s.update(cycle=s["cycle"] + 1, events=[], delivery=None, reminder=None, skip=False,
                 nap=False, late_note=False, sleep_card=None, calendar=None, weather=None)
        return
    if kind in ("night", "midnight", "advance"):
        if kind == "advance":
            _advance(s, 660)
        else:
            now = _at(s)
            hour, minute = map(int, s["late"].split(":")) if kind == "night" else (0, 1)
            target = now.replace(hour=hour, minute=minute, second=0)
            if target <= now:
                target += timedelta(days=1)
            _advance(s, (target - now).total_seconds())
            if kind == "night" and not s["late_note"]:
                s["late_note"] = True
                _log(s, "晚睡时段仍有本人活动，建议收尾" if _route(s) == "observe" else "晚睡信号已抑制")
        return
    if kind == "reminder":
        s["reminder"] = dict(route=_route(s), expires=(_at(s) + timedelta(minutes=10)).isoformat())
        return
    if kind in ("network_loss", "network_back"):
        online = kind == "network_back"
        s["network"] = online
        if not online:
            s.update(weather=None, calendar=None, sleep_card=None)
            s["events"] = [e for e in s["events"] if e["origin"] != "sleep"]
        return
    if kind in ("weather", "old_weather", "calendar", "sleep_end", "health_copy", "late_sync") and not s["network"]:
        raise ValueError("当前为断网演练，只处理本地信号")
    if kind == "activity":
        _advance(s, 120)
    event = fixture(kind, _at(s), s["serial"])
    if event["kind"] in ("weather", "calendar"):
        s[event["kind"]] = event if parse(event["expires_at"]) > _at(s) else None
    elif kind in ("nap", "snooze", "returned", "skip"):
        s["events"] = []
        if kind in ("nap", "skip"):
            s[kind] = True
    elif event["kind"] in ("alarm", "interaction", "awake", "activity", "sleep_end"):
        if event["kind"] == "sleep_end":
            if not s["sleep_card"] or event["observed_at"] >= s["sleep_card"]["observed_at"]:
                s["sleep_card"] = event
        if parse(event["expires_at"]) > _at(s) and s["home"] == "home":
            s["events"] = [e for e in s["events"] if e["origin"] != event["origin"]]
            s["events"].append(event)


def _discard_room(s, slot):
    s["events"] = [e for e in s["events"] if e.get("camera") != slot]
    s["cameras"][slot].update(activity="未知", room_at=None)


def _room_act(s, slot, label):
    """Only an explicit, staged in-bed to out-of-bed transition counts as activity."""
    cam = s["cameras"][slot]
    check(label in ("person", "clear", "bed_exit", "returned"))
    check(slot == "A" or label in ("person", "clear"), "离床演练只适用于卧室")
    check(s["scene"] not in HELD and s["scene"] != "visitor", "当前模拟会话不接受房间观察")
    _discard_room(s, slot)
    seen = zone_change(cam["room_area"], cam["mask"], label != "clear")
    if seen is None:
        return "观察区可见像素不足，不能判断活动"
    if label == "bed_exit":
        empty = zone_change(cam["room_area"], cam["mask"], False)
        check(seen and empty is False)
        _observe(s, "activity")
        for event in s["events"]:
            if event["kind"] == "activity":
                event["camera"] = slot
        result = "模拟持续离床两分钟"
    elif label == "returned":
        _observe(s, "returned")
        result = "模拟回床，撤销先前证据"
    else:
        result = "出现变化，身份未知" if seen else "未见变化，不推断离家"
    cam.update(activity=result, room_at=s["now"])
    _log(s, cam["name"] + " · " + result)
    return result


def _camera_act(s, action, data, fingerprints):
    slot = data["slot"]
    check(slot in ("A", "B"), "请选择正确的演练通道")
    cam = s["cameras"][slot]
    if action == "channel":
        _discard_room(s, slot)
        check(type(data["enabled"]) is bool)
        cam["enabled"] = data["enabled"]
        _camera_unknown(cam, "pause" if not cam["enabled"] else "stale")
        fingerprints.pop(slot, None)
        return "已恢复演练，等待新样本" if cam["enabled"] else "已暂停本路演练"
    if action == "zone":
        _discard_room(s, slot)
        cam.update(area=zone(data["area"]), mask=zone(data["mask"]), refs={}, sample=None,
                   room_area=zone(data.get("room_area", cam["room_area"])))
        _camera_unknown(cam, "untrained" if cam["enabled"] else "pause")
        fingerprints.pop(slot, None)
        return "已保存演练区域，请分别校准白天和夜视"
    check(cam["enabled"], "请先恢复这路演练")
    if action == "room":
        return _room_act(s, slot, data["sample"])
    if action in ("light", "calibrate"):
        light = data["light"]
        check(light in LIGHTS)
        cam["light"] = light
        fingerprints.pop(slot, None)
        if action == "calibrate":
            cam["refs"][light] = calibrate(cam["area"], cam["mask"], light)
            _camera_unknown(cam, "stale")
            return "已用空碗、偏少、足量三张合成样本校准"
        _discard_room(s, slot)
        _camera_unknown(cam, "switch")
        return "已切换明暗模式，等待新样本"
    sample = data["sample"]
    check(sample in (*LEVELS, "offline", "freeze", "covered", "glare", "move", "switch"))
    _advance(s, 30)
    frame = synthesize(sample, cam["light"], s["serial"])
    result = measure(frame, cam["area"], cam["mask"], cam["refs"], fingerprints.get(slot, ""))
    if result.fingerprint:
        fingerprints[slot] = result.fingerprint
    cam.update(last=s["now"], sample=sample)
    if result.level == "unknown":
        if result.reason in ("offline", "move", "freeze", "switch"):
            _discard_room(s, slot)
        _camera_unknown(cam, result.reason)
        return cam["reason"] + "，已打断连续计数"
    cam.update(valid=s["now"], result=LABELS[result.level], reason="样本清晰",
               visible=result.visible, status="在线")
    if result.level == "full":
        cam.update(streak=0, filled=min(2, cam["filled"] + 1))
        if cam["alert"] and cam["filled"] == 2:
            cam["alert"] = False
            _log(s, f"{slot} 路连续两次看到补粮，解除观察提示")
            return "连续两次足量，已解除观察提示"
    else:
        cam.update(filled=0, streak=min(3, cam["streak"] + 1))
        if cam["streak"] == 3 and not cam["alert"]:
            cam.update(alert=True, notices=cam["notices"] + 1)
            _log(s, f"{slot} 路连续三次低量，记录一次检查提示")
            return "记录了一次猫粮检查提示，没有发送通知"
    return "已分析合成样本"


_ACTIONS = {
    "privacy": {"enabled"}, "guest": {"enabled"}, "home": {"value"}, "scene": {"value"},
    "signal": {"kind"}, "window": {"start", "end", "late", "schedule"},
    "channel": {"slot", "enabled"}, "zone": {"slot", "area", "mask"},
    "light": {"slot", "light"}, "calibrate": {"slot", "light"}, "sample": {"slot", "sample"},
    "room": {"slot", "sample"},
}


class Senses:
    def __init__(self, folder: Path):
        folder = Path(folder)
        folder.mkdir(exist_ok=True, parents=True)
        self.store = Store(folder / "senses.sqlite3")
        self._state = self.store.load() or _fresh()
        self._marks = {}

    def view(self, role: str):
        s = self._state
        if role != "desktop":
            return dict(privacy=s["privacy"], guest=s["guest"])
        state, reason, route = _decision(s)
        out = deepcopy(s)
        if _quiet(s) or s["scene"] == "visitor":
            out.update(events=[], weather=None, calendar=None, sleep_card=None, delivery=None, history=[])
        out.update(state=state, reason=reason, route=route, routes=ROUTES.copy(),
                   food=any(c["alert"] for c in s["cameras"].values()),
                   sources=list(SOURCES), simulated=True, capture=False, output=False)
        return out

    def act(self, action: str, data: dict, role: str):
        check(role == "desktop", "仅限已解锁的电脑端")
        check(type(action) is str and action in _ACTIONS and type(data) is dict
              and (set(data) == _ACTIONS[action] or
                   (action == "zone" and set(data) == _ACTIONS[action] | {"room_area"})),
              "未知操作或字段")
        s = deepcopy(self._state)
        marks = self._marks.copy()
        s["serial"] += 1
        note = "已更新观察记录"
        if action in ("privacy", "guest"):
            check(type(data["enabled"]) is bool)
            s[action] = data["enabled"]
            if _quiet(s):
                marks.clear()
                s.update(events=[], weather=None, calendar=None, sleep_card=None,
                         reminder=None, history=[], late_note=False)
                for cam in s["cameras"].values():
                    _camera_unknown(cam, "privacy")
                    cam.update(sample=None, alert=False, last=None, valid=None, activity="未知", room_at=None)
            else:
                for cam in s["cameras"].values():
                    _camera_unknown(cam, "stale" if cam["enabled"] else "pause")
            note = "感知已暂停" if _quiet(s) else "演练已恢复，真实设备仍未授权"
        else:
            check(not _quiet(s), "请由机主在电脑上手动关闭隐私或访客模式")
            if action == "signal":
                kind = data["kind"]
                check(type(kind) is str and kind in SIGNALS, "无效的模拟事件")
                check(s["scene"] not in HELD or kind in ("advance", "midnight", "next", "reminder"),
                      "该桌面会话不可用，请切回空闲")
                _log(s, SIGNALS[kind])
                _observe(s, kind)
            elif action == "scene":
                value = data["value"]
                check(type(value) is str and value in SCENES, "无效的情境")
                s["scene"] = value
                if value in HELD or value == "visitor":
                    s["events"] = []
                _log(s, "切换至" + SCENES[value])
            elif action == "home":
                check(data["value"] in ("home", "away", "unknown"))
                s["home"] = data["value"]
                s["events"] = []
                _log(s, "在家状态已改变，等待新信号")
            elif action == "window":
                check(all(type(data[k]) is str and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", data[k])
                          for k in ("start", "end", "late")), "请按 24 小时制填写时分")
                check(data["start"] != data["end"] and data["schedule"] in ("daily", "weekday"),
                      "晨间窗口不能为零，请检查休息日选项")
                s.update(data, events=[])
                _log(s, "观察时段已更新")
            else:
                note = _camera_act(s, action, data, marks)
            _evaluate(s)
        self.store.save(s)
        self._state, self._marks = s, marks
        return {"message": note}
