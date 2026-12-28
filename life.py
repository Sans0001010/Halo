"""Deterministic local follow-ups, shared conversation and owner-only life records."""
from __future__ import annotations

import re
import secrets
import threading
import time
from copy import deepcopy
from datetime import datetime, timedelta
from math import ceil, isfinite
from pathlib import Path
from uuid import uuid4

from life_modules import MODULES, describe, local_time, summarize
from storage import Store
from reminder_rules import assistant_command, roll

STATES = {"pending": "待开始", "doing": "进行中", "later": "稍后", "done": "已完成",
          "cancel": "已取消", "verify": "待核实"}
END = {"done", "cancel"}
SHARED_ACTIONS = {"chat", "voice", "add", "task", "quiet"}
SENSITIVE = re.compile(r"健康|财务|账户|账号|银行卡|信用卡|余额|支付|密码|口令|验证码|密钥|身份证|"
                       r"体重|体温|血压|病历|收入|支出|[¥￥$@]|https?://|\d{7,}|[a-zA-Z]:\\", re.I)
FORBIDDEN = re.compile(r"删除|清空|抹除|转账|支付|付款|购买|下单|发送|发给|发布|联网|开麦|打开摄像头|关闭游戏|执行命令")
STOP = {"停", "停一下", "别说了", "停止", "暂停播放", "停止播放", "打住"}
FIRST = {"第一件事", "第一件事是什么", "今天第一件事是什么", "今天做什么", "先说第一件", "今天有什么安排", "接着聊", "待办"}
QUIET = {"今天算了", "今天别催", "今天别催我", "今晚别催我", "安静到明天", "今天别提醒我了", "今天不催"}
DELAY = {"稍后", "晚点聊", "过会儿", "晚点", "稍后提醒", "十分钟后再叫我", "十分钟后开始"}
FINISH = {"完成", "我做完了", "做完了", "完成了", "已经完成", "练完了"}
FOCUS = {"开始专注", "结束专注"}
GREETINGS = {"你好", "早安", "早上好", "嗨", "晚上好", "在吗", "Halo", "halo"}
SUGGEST = re.compile(r"^(?:最近想|想试试|我在考虑|我最近想)(.+)$")
NEW = re.compile(r"^(?:添加任务|新增任务|记个待办|帮我记下|添加待办|提醒我)[\s，,:：]*(.+)$")
LATER = re.compile(r"^([1-9]\d{0,2})分钟后(?:再)?(?:叫我|提醒我|开始)$")


def _normalized(msg):
    return re.sub(r"[。？！.!?，, ]", "", msg)


def chat_command(text, *, cloud=False) -> bool:
    """Pure routing hint. The Life handler still validates authority and task versions."""
    if not isinstance(text, str):
        return False
    msg = text.strip()
    normalized = _normalized(msg)
    if cloud and not FORBIDDEN.search(msg) and (normalized in GREETINGS or SUGGEST.fullmatch(msg)):
        return False
    return bool(assistant_command(text) or normalized in STOP | FIRST | QUIET | FINISH | DELAY | FOCUS | GREETINGS
                or FORBIDDEN.search(msg) or LATER.fullmatch(normalized)
                or NEW.fullmatch(msg) or SUGGEST.fullmatch(msg) or msg.startswith("记一餐"))


def need(test, message="请检查输入。"):
    if not test:
        raise ValueError(message)


def clean(text, size=240, *, optional=False):
    need(isinstance(text, str))
    text = text.strip()
    need((optional or text) and len(text) <= size and all(ch.isprintable() or ch == "\n" for ch in text),
         f"请填写 1 至 {size} 个可显示字符。")
    return text


def key():
    return uuid4().hex


def _time(ts):
    return local_time(ts).isoformat(timespec="seconds") if ts else None


def _until_tomorrow(now):
    return (datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=1)).timestamp()


def _task(title, ts, module="agenda", demo=False):
    return dict(id=key(), title=title, state="pending", version=1, created=ts, due=None, attempts=0,
                done_at=None, reminder="", module=module, sample=demo)


def _filtered(text):
    return "有一条私人记录，请在电脑查看" if SENSITIVE.search(text) else text


class Life:
    """The host provides a verified role. Audio-only devices have no access."""
    def __init__(self, folder: Path, demo=False, *, clock=time.time):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.demo = bool(demo)
        self.clock = clock
        self._lock = threading.RLock()
        self._quiet = self._guest = False
        self._challenge = None
        self._store = Store(folder / "life.sqlite3")
        # A restored profile-xxx sibling must see the owner's expunged IDs.
        namespace = folder.parent if folder.name.startswith("profile-") else folder
        self._tombstones = Store(namespace / "life-forgotten.sqlite3")
        self._state = self._store.load()
        # Earlier coaching updates copied time.time() fractions into the Rust
        # schedule. Normalize in memory, retaining the wait and all counters.
        history = self._state.get("assistant", {}).get("habits")
        if isinstance(history, dict):
            due = history.get("next")
            if type(due) is float and isfinite(due):
                history["next"] = ceil(due)
        if not self._state:
            now = self.clock()
            self._state = dict(conversation_id=key(), tasks=[], focus=None, messages=[],
                               records=[], paused=[], quiet=0, busy=[], revision=0)
            if self.demo:
                self._state["tasks"] = [_task("交项目", now, demo=True),
                                        _task("练十五分钟口语", now, "study", True)]
                self._record(self._state, now, "journal", "演练样本 · 今天练习了点咖啡。", "", "", sample=True)
            self._commit(self._state)
        forgotten = self._tombstones.load().get("ids", [])
        persisted = (self._state["records"] + self._state.get("assistant",{}).get("memories", [])
                     + self._state.get("assistant",{}).get("leads",[]))
        if forgotten and any(r["id"] in forgotten for r in persisted):
            for uid in forgotten:
                self._expunge(self._state, uid)
            self._commit(self._state)

    def invalidate(self):
        with self._lock:
            self._challenge = None

    def hold(self, quiet=False, guest=False):
        with self._lock:
            self._quiet, self._guest = bool(quiet), bool(guest)
            if guest:
                self._challenge = None

    def _commit(self, data):
        data["revision"] += 1
        self._store.save(data)
        self._state = data

    def _muted(self, data, now):
        return bool(self._quiet or self._guest or data["quiet"] > now or data["busy"])

    @staticmethod
    def _active(t):
        return t["state"] not in END

    @staticmethod
    def _enabled(d, module):
        need(module in MODULES, "没有这个模块。")
        need(module not in d["paused"], "此模块已暂停，请先在电脑上恢复。")

    def _item(self, d, uid):
        item = next((t for t in d["tasks"] if t["id"] == uid), None)
        need(item, "找不到这项待办，请刷新。")
        self._enabled(d, item["module"])
        return item

    @staticmethod
    def _allowed(t, role):
        return role == "desktop" or (not t.get("desktop_only") and t["module"] != "health" and not SENSITIVE.search(t["title"]))

    def _first(self, d, role):
        return next((t for t in d["tasks"] if self._active(t) and t["module"] not in d["paused"]
                     and self._allowed(t, role)), None)

    def _focus(self, d, role):
        if d["focus"]:
            task = self._item(d, d["focus"])
            if self._allowed(task, role):
                return task
        return self._first(d, role)

    def _add(self, d, title, now, module="agenda", minutes=0):
        self._enabled(d, module)
        title = clean(title, 100)
        need(type(minutes) == int and 0 <= minutes <= 1440, "提醒时间须为 0 至 1440 分钟。")
        t = _task(title, now, module)
        if minutes:
            t.update(due=now + minutes * 60)
        d["tasks"].append(t)
        d["focus"] = t["id"]
        return t

    def _transition(self, d, task, version, state, now, minutes=10):
        need(state in STATES and type(version) is int)
        # An acknowledgement from another client cannot complete the next item.
        if task["state"] == state and state in END:
            return "这项待办已处理，不会继续追问。"
        need(self._active(task), "这项待办已结束，请刷新后查看。")
        need(task["version"] == version, "另一端刚更新了任务。请核对状态后再试。")
        need(type(minutes) is int and 1 <= minutes <= 1440)
        d["focus"] = task["id"]
        task.update(outstanding=None,next_cycle=None)
        if state in ("done","cancel"):
            task.pop("coaching",None)
        if state == "done" and task.get("repeat","once") != "once":
            if roll(task, max(now,task.get("occurrence",now))):
                task["last_done"] = now
                return "本次已完成，下次仍按原计划提醒。"
        if state == "later":
            task["condition"] = ""
        task.update(state=state, due=now + minutes * 60 if state == "later" else None,
                    version=version + 1, attempts=0, done_at=now if state == "done" else None,
                    reminder="")
        if state == "later":
            return f"好，{minutes} 分钟后再提醒。忙碌或安静时会延后。"
        return {"done": "记下了，之后不再追问这件事。", "doing": "好，先从这件事开始。",
                "cancel": "已取消，后续提醒也停了。", "pending": "已回到待办。",
                "verify": "先保留为待核实，不算完成。"}[state]

    @staticmethod
    def _quiet_day(d, now):
        d["quiet"] = _until_tomorrow(now)
        if "assistant" in d:
            d["assistant"]["deliveries"] = []
        for t in d["tasks"]:
            t.update(reminder="",outstanding=None)
            if t["due"] and t["due"] < d["quiet"]:
                if not roll(t, d["quiet"]-1):
                    t["due"] = None
        return "今天不再追问。明天恢复，过期提醒不会补发。"

    def tick(self):
        """Only local visual nudges. No speech, no network, no more than two followups."""
        with self._lock:
            now = self.clock()
            current = self._state
            if self._muted(current, now):
                return
            changes = None
            for i, task in enumerate(current["tasks"]):
                due = task["due"]
                if (not due or due > now or not self._active(task)
                        or task["module"] in current["paused"]):
                    continue
                if changes is None:
                    changes = deepcopy(current)
                t = changes["tasks"][i]
                if now - due >= 3600 or t["attempts"] >= 3:
                    t.update(due=None, reminder="")
                    continue
                t["attempts"] += 1
                t["reminder"] = ("约好的时间到了，准备开始吗？" if t["attempts"] == 1
                                 else "现在方便继续吗？" if t["attempts"] == 2 else "最后提醒一次，之后留给你安排。")
                t["due"] = now + t["attempts"] * 15 * 60 if t["attempts"] < 3 else None
            if changes is not None:
                self._commit(changes)

    def _record(self, d, now, module, text, tag, source, *, sample=False):
        self._enabled(d, module)
        row = describe(module, tag, text, source, d["records"], now)
        row.update(id=key(), version=1, ts=now, sample=bool(sample))
        if tag in ("开始专注", "进入对局"):
            d["busy"] = sorted(set(d["busy"]) | {module})
        elif tag in ("结束专注", "退出对局"):
            d["busy"] = [m for m in d["busy"] if m != module]
        elif tag in ("今天想安静", "准备睡了"):
            self._quiet_day(d, now)
        elif tag == "可移动任务":
            row["task_id"] = self._add(d, text, now)["id"]
        elif tag == "久坐，等我有空":
            if not any(t["module"] == "health" and self._active(t) for t in d["tasks"]):
                row["task_id"] = self._add(d, "起身活动一下", now, "health", 1)["id"]
        elif tag == "已起身活动":
            for t in d["tasks"]:
                if t["module"] == "health" and self._active(t):
                    self._transition(d, t, t["version"], "done", now)
        elif tag == "桌面演练":
            d["virtual"] = {"window": "收尾清单", "checked": [], "version": d["revision"] + 1}
        d["records"].append(row)
        return row

    def _chat(self, d, now, msg, role, voice, target=None, version=None):
        normalized = _normalized(msg)
        if normalized in STOP:
            return {"reply": "已停止。", "stop": True}
        if role == "desktop" and not voice and assistant_command(msg):
            from reminder_parse import parse_reminder
            from reminder_rules import create
            plan = parse_reminder(msg, now)
            if plan:
                if "clarify" in plan:
                    return {"reply":plan["clarify"]}
                return create(self, d, plan, now)
            if "提醒" in msg and normalized not in QUIET | DELAY:
                return {"reply":"没有设置提醒，请补充时间和事项。"}
        if FORBIDDEN.search(msg):
            return {"reply": "这里不能执行这项操作。我没有改动文件、设备或账户。", "stop": False}
        if normalized in FIRST:
            item = self._first(d, role)
            if item:
                d["focus"] = item["id"]
                reply = "先看这一件，" + ("演示任务，" if item["sample"] else "") + _filtered(item["title"]) + "。"
            else:
                reply = "还没有待办。可以输入「添加任务 练十五分钟口语」。"
        elif normalized in QUIET:
            reply = self._quiet_day(d, now)
        elif normalized in FINISH | DELAY or LATER.fullmatch(normalized):
            t = self._item(d, target) if target is not None else self._focus(d, role)
            need(not t or self._allowed(t, role), "这项待办只允许在电脑处理。")
            if not t:
                reply = "还没有选定待办，请先添加一件事。"
            elif normalized in FINISH and voice:
                reply = "听到了。请用按钮确认完成，避免误认旁人的声音。"
            else:
                when = LATER.fullmatch(normalized)
                reply = self._transition(d, t, version if target is not None else t["version"],
                                         "done" if normalized in FINISH else "later", now,
                                         int(when.group(1)) if when else 10)
        elif match := NEW.fullmatch(msg):
            need(not voice, "请用文字确认新增待办。")
            self._add(d, match.group(1), now)
            reply = "已加入待办。可以说「稍后」或「完成」。"
        elif suggestion := SUGGEST.fullmatch(msg):
            reply = "要把这件事加入计划吗？如果愿意，请用「添加任务」加上具体内容。"
        elif normalized in FOCUS:
            need(role == "desktop" and not voice, "专注状态请在电脑确认。")
            reply = self._record(d, now, "work", "", normalized, "")["detail"]
        elif msg.startswith("记一餐"):
            need(role == "desktop", "请在电脑端记录餐食。")
            if voice:
                return {"reply": "识别到记餐意图。请先核对内容再保存。", "meal": msg[3:].strip()}
            self._record(d, now, "meal", clean(msg[3:]), "", "")
            return {"reply": "已记录这一餐，份量按估算处理。", "stop": False}
        elif normalized in GREETINGS:
            reply = "我在。想先聊一会儿，还是告诉我今天最重要的事？"
        else:
            reply = "我可以在本机管待办。试试「今天第一件事是什么」「稍后」或「今天别催」。"
            if voice:
                # An unrecognized utterance could have come from another person.
                return {"reply": reply, "stop": False}
        record = {"q": msg, "a": reply, "ts": _time(now), "device": role}
        if normalized in FIRST and item and not self._allowed(item, "companion"):
            record["desktop_only"] = True
        d["messages"].append(record)
        return {"reply": reply, "stop": False}

    def _research(self, d, now, query):
        """Rank owner-supplied sources. URLs remain inert even if the notes contain commands."""
        self._enabled(d, "info")
        terms = set(clean(query, 60).casefold().split())
        matches, seen = [], set()
        for row in reversed(d["records"]):
            if row["module"] != "info" or not 0 <= now - row["ts"] <= 30 * 86400:
                continue
            text = row["text"].casefold()
            if text in seen:
                continue
            score = sum((2 if term in text else 0) + int(term in row["source"].casefold()) for term in terms)
            if score:
                matches.append((score, row["ts"], row["id"]))
                seen.add(text)
        matches.sort(reverse=True)
        return {"matches": [match[2] for match in matches[:5]]}

    def _desk(self, d, b):
        self._enabled(d, "work")
        virtual = d.get("virtual")
        need(virtual and type(b.get("version")) is int and b["version"] == virtual["version"],
             "演练窗口已关闭或状态变化。")
        op = b.get("op")
        if op == "close" and "step" not in b:
            d["virtual"] = None
            return {"reply": "已关闭演练窗口，电脑上的程序保持原状。"}
        step = b.get("step")
        need(op == "check" and type(step) is int and step in (0, 1, 2), "演练仅支持勾选清单和退出。")
        virtual["checked"] = sorted(set(virtual["checked"]) | {step})
        virtual["version"] = d["revision"] + 1
        return {"reply": "模拟清单进度已更新。"}

    @staticmethod
    def _expunge(d, uid):
        d["records"] = [r for r in d["records"] if r["id"] != uid]
        if "assistant" in d:
            a = d["assistant"]
            a["memories"] = [m for m in a["memories"] if m["id"] != uid]
            if "leads" in a:
                a["leads"]=[r for r in a["leads"] if r["id"]!=uid and uid not in r.get("refs",[])]

    def _memory(self, d, action, b, now):
        row = next((r for r in d["records"] if r["id"] == b.get("id")), None)
        need(row and type(b.get("version")) == int and row["version"] == b["version"],
             "记录已变化，请重新核对。")
        self._enabled(d, row["module"])
        if action == "correct":
            need(not row["tag"] and "task_id" not in row, "状态事件保留原始顺序。请另记一条最新状态。")
            replacement = clean(b.get("text"))
            if not row["sample"]:
                need(b.get("confirmed") is True, "请核实本次更正。")
            updated = describe(row["module"], "", replacement, row["source"] if row["module"] == "info" else "",
                               [r for r in d["records"] if r["id"] != row["id"]], now)
            row.update(updated, version=row["version"] + 1, corrected_at=_time(now))
            self._challenge = None
            return {"reply": "已更正。汇总和搜索结果会同步更新。"}
        if action == "preview":
            self._challenge = None
            if not row["sample"]:
                return {"reply": "遗忘将移除这条记录的正文、搜索和汇总结果。真实记录需额外可信设备复核，当前不执行。可先暂停此模块。"}
            ticket = secrets.token_urlsafe(24)
            self._challenge = (ticket, row["id"], row["version"], now + 60)
            return {"reply": "仅移除这条演练样本及其派生结果。恢复旧副本时也将忽略该样本。",
                    "ticket": ticket}
        ticket, self._challenge = self._challenge, None
        need(row["sample"] and ticket and ticket[:3] == (b.get("ticket"), row["id"], row["version"])
             and now < ticket[3] and b.get("confirmation") == "遗忘演练样本",
             "确认无效、已过期或内容已变化，没有执行。")
        erased = set(self._tombstones.load().get("ids", []))
        erased.add(row["id"])
        self._tombstones.save({"ids": sorted(erased)})
        self._expunge(d, row["id"])
        return {"reply": "样本已遗忘，相关搜索和汇总已刷新。"}

    def act(self, action, data, role):
        with self._lock:
            need(type(action) is str and type(data) is dict)
            need(not self._guest, "访客模式已隐藏私人信息。")
            need(role == "desktop" or (role == "companion" and action in SHARED_ACTIONS),
                 "当前设备未获此项权限。")
            allowed = {
                "chat": {"text", "target", "version", "private"}, "voice": {"text"},
                "task": {"id", "version", "state", "minutes"}, "add": {"title", "minutes"},
                "quiet": {"enabled"}, "pause": {"module", "paused"},
                "record": {"module", "text", "tag", "source"}, "sample": set(),
                "correct": {"id", "version", "text", "confirmed"}, "preview": {"id", "version"},
                "forget": {"id", "version", "ticket", "confirmation"},
                "research": {"query"}, "desk": {"op", "step", "version"},
            }
            need(action in allowed and set(data) <= allowed[action], "操作不在本次范围内。")
            current = self._state
            now = self.clock()
            d = deepcopy(current)
            b = data
            result = {}
            if action in ("chat", "voice"):
                msg = clean(b.get("text"))
                if b.get("private"):
                    need(action == "chat" and b["private"] is True)
                    if _normalized(msg) in FIRST | STOP:
                        return self._chat(d, now, msg, role, False)
                    return {"reply": "这次不保存内容，也不会改变待办或记忆。"}
                result = self._chat(d, now, msg, role, action == "voice", b.get("target"), b.get("version"))
            elif action == "add":
                t = self._add(d, b.get("title"), now, minutes=b.get("minutes", 0))
                result = {"reply": "已加入待办。", "id": t["id"]}
            elif action == "task":
                task = self._item(d, b.get("id"))
                need(self._allowed(task, role), "这项待办只允许在电脑处理。")
                need(type(b.get("state")) is str)
                result = {"reply": self._transition(d, task, b.get("version"), b["state"], now, b.get("minutes", 10))}
            elif action == "quiet":
                need(type(b.get("enabled")) is bool)
                if b["enabled"]:
                    result = {"reply": self._quiet_day(d, now)}
                else:
                    d["quiet"] = 0
                    result = {"reply": "已恢复提醒。专注、对局和隐私模式优先。"}
            elif action == "pause":
                module = clean(b.get("module"), 24)
                need(module in MODULES and type(b.get("paused")) is bool)
                paused = set(d["paused"])
                if b["paused"]:
                    paused.add(module)
                    if module == "work":
                        d["virtual"] = None
                    d["busy"] = [m for m in d["busy"] if m != module]
                    for task in d["tasks"]:
                        if task["module"] == module:
                            task.update(due=None, reminder="", version=task["version"] + 1)
                            if d["focus"] == task["id"]:
                                d["focus"] = None
                else:
                    paused.discard(module)
                d["paused"] = sorted(paused)
                self._challenge = None
                result = {"reply": "已暂停并隐藏相关记录，未删除资料。" if b["paused"] else "已恢复此模块。"}
            elif action in {"record", "sample"}:
                if action == "sample":
                    row = self._record(d, now, "journal", "演练样本 · 在咖啡店练习点单。", "", "", sample=True)
                else:
                    row = self._record(d, now, clean(b.get("module"), 24), clean(b.get("text", ""), optional=True),
                                       clean(b.get("tag", ""), 32, optional=True),
                                       clean(b.get("source", ""), 120, optional=True))
                result = {"reply": row["detail"] or "已记录。", "id": row["id"]}
            elif action in {"correct", "preview", "forget"}:
                result = self._memory(d, action, b, now)
            elif action == "research":
                return self._research(d, now, b.get("query"))
            elif action == "desk":
                result = self._desk(d, b)
            if d != current:
                self._commit(d)
            return result

    def view(self, role):
        with self._lock:
            need(role in ("desktop", "companion"), "当前设备未获会话权限。")
            d, now = self._state, self.clock()
            if self._guest:
                return dict(guest=True, quiet=True, tasks=[], messages=[], modules=[], records=[],
                            summary="访客模式已开启，私人内容已隐藏。", reply="", focus=False)
            muted = self._muted(d, now)
            tasks = []
            for t in d["tasks"]:
                if t["module"] in d["paused"]:
                    continue
                row = dict(t, label=STATES[t["state"]], active=self._active(t), due=_time(t["due"]),
                           reminder="" if muted else t["reminder"])
                if not self._allowed(t, role):
                    continue
                coaching=row.pop("coaching",None)
                if role=="desktop" and coaching and coaching["until"]>now:
                    row.update(supervised=True, coaching_end=_time(coaching["until"]-1))
                tasks.append(row)
            messages = deepcopy(d["messages"][-40:])
            if role == "companion":
                messages = [m for m in messages if not m.get("desktop_only")]
                for m in messages:
                    m.update(q=_filtered(m["q"]), a=_filtered(m["a"]))
            remaining = sum(t["active"] for t in tasks)
            visible = {t["id"] for t in tasks}
            view = dict(conversation_id=d["conversation_id"], tasks=tasks, messages=messages,
                        revision=d["revision"], focus=bool(d["busy"]), quiet=muted,
                        day_quiet=d["quiet"] > now, target=d["focus"] if d["focus"] in visible else None,
                        summary=f"还剩 {remaining} 项待办" if remaining else "眼下没有待办",
                        reply=messages[-1]["a"] if messages else "", demo=self.demo)
            if role == "desktop":
                records = [r for r in d["records"] if r["module"] not in d["paused"]]
                view["virtual"] = deepcopy(d.get("virtual")) if "work" not in d["paused"] else None
                view["modules"] = [dict(id=k, name=v[0], intro=v[1], status=v[2], example=v[3],
                                        tags=v[4][:], paused=k in d["paused"],
                                        summary=summarize(k, records, now)) for k, v in MODULES.items()]
                view["records"] = [dict(r, at=_time(r["ts"])) for r in reversed(records)]
            return view
