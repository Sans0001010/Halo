"""Local proactive delivery. A timer becoming due is not proof the user saw it."""
from copy import deepcopy
from datetime import datetime
import time
import re
import continuity

from assistant_memory import DEFAULTS, OwnerActions, data
from life import key, need, SENSITIVE
from pairing import Denied
from reminder_rules import roll

KIND = {"normal":"当前可交流", "work":"创作或工作中", "meeting":"会议应用在前台",
        "game":"游戏在前台", "fullscreen":"全屏应用在前台", "unknown":"状态未知"}
VOICE = "有一件约好的事到时间了，方便的时候看看吧。"
PROMPTS = (
    ("早上好。今天想先把哪件事做好？我可以帮你把它拆成一个小步骤。", "早上好，今天想先做点什么？"),
    ("忙了一阵了。想歇一会儿，还是聊聊接下来的安排？", "忙了一阵了，要不要一起聊两句？"),
    ("今天有没有一件值得记住的小事？想聊聊的话，我在。", "今天过得怎么样？想聊一会儿吗？"),
)


def _log(a, now, text):
    a["log"] = [dict(at=datetime.fromtimestamp(now).strftime("%m-%d %H:%M:%S"), detail=text, stamp=now)] + [
        r for r in a["log"] if r["stamp"] >= now-30*86400][:29]


def _task(d, row):
    return next((t for t in d["tasks"] if t["id"] == row["task"] and t["version"] == row["version"]
                 and t["module"] not in d["paused"] and t["state"] not in ("done","cancel")), None)


def _valid(d, row, now):
    if row.get("goal"):
        from dialogue import goals
        if not any(t["id"]==row["goal"] for t in goals(d,now)):return False
    return (not row.get("dismissed") and row["expires"] > now and
            (not row["task"] or _task(d, row) is not None))


def _label(d, row):
    if not row["task"]:
        return row["text"]
    task = _task(d, row)
    return f"「{task['title']}」{row['text']}" if task else ""


class Attention(OwnerActions):
    def __init__(self, host):
        from companion import Companion
        self.companion=Companion(self)
        self.host = host
        self.life = host.life
        self.reset_owner()
        self.reset_context()
        self.pending_notice = False
        self.playing = None
        self.last_input = self.life.clock()
        self.started = self.last_input
        self.stopped_at = 0
        self.reason = "等待下一条提醒。"
        self.last_alert = 0
        self.last_sample = 0
        self.delivery_session = key()
        self.notified = {}
        self.testing = None
        self.last_test = 0
        self.test_id = None

    @property
    def options(self):
        return {**DEFAULTS, **data(self.life._state)["options"]}

    def reset_context(self):
        self.work_started = 0
        self.kind = "unknown"
        self.idle = -1
        self.previous = ""
        self.free_since = None
        self.just_free = 0
        self.just_back = 0
        self.in_game_since = None
        self.game_ended = 0

    def revoke(self):
        self.companion.opener=None
        self.reset_owner()
        self.reset_context()
        self.delivery_session = key()
        self.testing = None
        self.pending_notice = False
        self.started = self.life.clock()
        self.last_input = self.started
        self.notified.clear()

    def silence(self):
        self.stopped_at = self.life.clock()
        self.pending_notice = False
        self.testing = None
        self.delivery_session = key()
        self.notified.clear()

    def _context(self, now):
        if not self.options["context"] or self.host.demo:
            self.reset_context()
            return
        try:
            from attention_windows import sample_context
            raw = sample_context()
            kind, idle = raw["kind"], raw["idle"]
            if kind == "unknown" or kind not in KIND or type(idle) is not int or idle < 0:
                raise ValueError()
        except Exception:
            self.reset_context()
            return
        self.last_sample = now
        if kind=="work" and self.kind!="work":
            self.work_started=now
        elif kind!="work":
            self.work_started=0
        if kind == "game":
            if self.kind != "game":
                self.in_game_since = now
        elif self.kind == "game" and self.in_game_since is not None:
            self.game_ended = now
        if self.idle >= 300 and 0 <= idle < 30:
            self.just_back = now
        if kind == "normal":
            if self.free_since is None:
                self.free_since = now
                if self.kind not in ("unknown", "normal"):
                    self.just_free = now
        else:
            self.free_since = None
        self.previous = self.kind
        self.kind, self.idle = kind, idle

    def _quiet(self, d, now):
        h = self.host
        return (h.closing.is_set() or h.privacy or h.guest or not self.options["enabled"]
                or self.life._muted(d, now) or h.listen_ticket or h.transcribing or h.cloud.running or h.cloud.monitoring()
                or h.writer.view().get("busy") or now < self.stopped_at+10)

    def _busy(self, now):
        return self.options["context"] and (self.kind != "normal" or now-self.last_sample > 4
               or self.free_since is None or (self.just_free and now-self.free_since < 20))

    def _speaker(self, audio=None):
        s = self.host.sound
        if self.host.demo:
            return "演示模式不会外放。"
        if not getattr(s.voice,"mandarin",None):
            return "本机中文语音不可用。"
        if not s.current["volume"] or s.profiles.get(s.profile) != s.current:
            return "先到「声音与手机」确认实体音箱、试听并保存当前档。"
        if audio is not None:
            return "" if audio["ready"] else audio["reason"]
        try:
            s.check(s.current)
        except (ValueError, OSError):
            return "音箱不可用、已静音或输出发生变化。"
        return ""

    def _valid_voice_time(self):
        return 8 <= datetime.fromtimestamp(self.life.clock()).hour < 23

    def _ready_to_play(self, uid):
        # Chinese synthesis can take several seconds. Sample again before opening audio.
        with self.host.lock, self.life._lock:
            now = self.life.clock()
            d = self.life._state
            if not self.host.active() or self._quiet(d, now) or not self.options["voice"]:
                return False
            self._context(now)
            return (self._valid_voice_time() and not self._busy(now) and 0 <= self.idle < 120
                    and self.options["context"]
                    and self.host.sound.profiles.get(self.host.sound.profile) == self.host.sound.current
                    and any(r["id"]==uid and _valid(d,r,now) for r in data(d)["deliveries"]))

    def _may_speak(self, now):
        return (self.options["voice"] and self.options["context"] and not self.host.demo
                and 8 <= datetime.fromtimestamp(now).hour < 23 and 0 <= self.idle < 120
                and not self._busy(now) and not self._quiet(self.life._state, now)
                and not self.host.sound.cancel and not self._speaker())

    def _event(self, d, a, now, text, *, task=None, kind="task"):
        item = dict(id=key(), at=now, task=task["id"] if task else "", version=task["version"] if task else 0,
                    text=text, kind=kind, expires=now+(3600 if task else 1800), seen=False,
                    notice="pending" if self.options["notifications"] and not self.host.demo else "off",
                    voice="off", session=self.delivery_session, delivered=False)
        a["deliveries"].append(item)
        a["deliveries"] = a["deliveries"][-100:]
        _log(a, now, "已放入聊天，等待查看。" if task else "已在聊天里发起话题。")
        return item

    def _delivered(self, d, row, now):
        if row["delivered"]:
            return
        row["delivered"] = True
        if not self.host.demo and not row.get("smart"):
            self.host.cloud.history.prompt(row,_label(d,row))
        t = _task(d, row)
        if not t or t.get("outstanding") != row["id"]:
            return
        t["attempts"] += 1
        t["outstanding"] = None
        if t.get("repeat","once") != "once":
            # A recurring reminder has its own next opportunity, never stack follow-ups.
            t["due"] = t.get("next_cycle")
        elif t.get("model_message"):
            t["due"] = None
        elif t["attempts"] < 3:
            t["due"] = now + t["attempts"] * 900
        else:
            t["due"] = None

    @staticmethod
    def feedback(a,row,event,now):
        if row.get("smart"):
            mode="语音" if row.get("voice")=="sent" else "文字"
            kind="监督" if row.get("goal") else row.get("topic","交流")
            recent=[r for r in a.get("feedback",[]) if 0<=now-r["at"]<14*86400]
            a["feedback"]=(recent+[dict(at=int(now),event=f"{kind}·{mode}·{event}")])[-32:]

    def _prune(self, d, a, now):
        kept = []
        for row in a["deliveries"]:
            if _valid(d,row,now):
                kept.append(row)
            elif row.get("smart") and row["expires"]<=now and not row.get("dismissed"):
                self.feedback(a,row,"看过未接话" if row["seen"] else "未确认看到",now)
            elif row["expires"] <= now and row["task"]:
                t = _task(d,row)
                if t and t.get("outstanding") == row["id"]:
                    t.update(outstanding=None, reminder="", due=t.get("next_cycle"))
                    _log(a,now,"未确认送达，已过期，不补发。")
        a["deliveries"] = kept

    def _next_task(self, d, a, now, blocked):
        from reminder_rules import next_date
        for t in sorted(d["tasks"], key=lambda t:t.get("due") or float("inf")):
            due = t.get("due")
            if not due or due > now or not self.life._active(t) or t["module"] in d["paused"]:
                continue
            condition = t.get("condition","")
            if t.get("next_cycle") == due:
                t.update(next_cycle=None, occurrence=due, attempts=0, outstanding=None, reminder="",
                         state="pending", version=t["version"]+1)
            if now-due >= (43200 if condition in ("game_end","idle") else 3600):
                if not roll(t,now):
                    t.update(due=None, reminder="",outstanding=None)
                _log(a,now,"已跳过过期的提醒。")
                continue
            if blocked:
                continue
            qualifier = re.match(r"^(?:如果|若|要是)(?:我)?(?:还|仍然)?没(?:有)?([^，,]+)", t["title"])
            if qualifier:
                topic = qualifier[1].strip()
                day = datetime.fromtimestamp(now).date()
                completed = any(other["id"]!=t["id"] and other["state"]=="done" and other["done_at"]
                                and other["module"] not in d["paused"]
                                and datetime.fromtimestamp(other["done_at"]).date()==day
                                and topic==other["title"].strip() for other in d["tasks"])
                if topic in ("练英语","练口语","练习英语","练习口语") and "study" not in d["paused"]:
                    completed = completed or any(r["module"]=="study" and r["tag"]=="练习完成"
                                    and datetime.fromtimestamp(r["ts"]).date()==day for r in d["records"])
                if completed:
                    if not roll(t,now):
                        t.update(state="done", due=None, done_at=now, reminder="", version=t["version"]+1)
                    _log(a,now,"已找到今天的完成记录，跳过这次条件提醒。")
                    continue
            if condition and not t["attempts"]:
                if not self.options["context"]:
                    self.reason = "有条件提醒在等待本机状态授权。"
                    continue
                if condition == "game_end" and not (self.game_ended >= due and now-self.game_ended <= 1800):
                    self.reason = "等待检测到游戏离开前台。"
                    continue
                if condition == "idle" and not (self.free_since is not None and now-self.free_since >= 30
                                                 and 1 <= self.idle <= 180):
                    continue
                if condition == "at_pc" and not 0 <= self.idle <= 120:
                    continue
            if t.get("outstanding"):
                continue
            if t["attempts"] >= 3:
                t["due"] = None
                continue
            message = t.get("model_message")
            if not message:
                message = "" if self.host.cloud.budget.view()["enabled"] else (
                    "到时间了，准备开始吗？","现在方便继续吗？","最后问一次，接下来交给你安排。")[t["attempts"]]
            row = self._event(d, a, now, message, task=t)
            t.update(reminder=message, due=None, outstanding=row["id"], next_cycle=next_date(t,now))
            if t["next_cycle"]:
                row["expires"] = min(row["expires"], t["next_cycle"])
                t["due"] = t["next_cycle"]
            d["focus"] = t["id"]
            self.reason = "到达约定时间，已写入聊天。"
            return row
        return None

    def _checkin(self, d, a, now):
        opt = self.options
        if not (opt["context"] and opt["checkins"]) or not 0 <= self.idle < 120:
            return
        local = datetime.fromtimestamp(now)
        if not 8 <= local.hour < 23 or self.free_since is None or now-self.free_since < 45:
            return
        day = str(local.date())
        count = a.get("count",0) if a.get("day") == day else 0
        if count >= 2 or now-a.get("last_chat",0)<4*3600 or now-self.last_input<180:
            return
        if any(not r["seen"] for r in a["deliveries"]):
            return
        eligible = [t for t in d["tasks"] if self.life._active(t) and t["module"] not in d["paused"]
                    and t["module"] != "health" and not t["reminder"] and not t.get("condition")
                    and not t.get("due") and not SENSITIVE.search(t["title"]) and t["state"]=="pending"]
        returned = max(self.just_free, self.just_back)
        if (returned > self.started and 45 <= now-returned <= 300) and eligible:
            t = eligible[0]
            # A suggestion about an unscheduled goal never changes task status or reminder count.
            row = self._event(d,a,now,"现在有空了，要不要先花五分钟开始？",task=t,kind="chat")
            d["focus"] = t["id"]
            self.reason = "忙碌结束或重新回来，发现一项没有约定时间的待办。"
        elif (returned > self.started and 45 <= now-returned <= 300) or (
                now-self.started >= 900 and 8 <= self.idle <= 65):
            index = 0 if local.hour<12 else 1 if local.hour<18 else 2
            row = self._event(d,a,now,PROMPTS[index][0],kind="chat")
            self.reason = "日间有一段空闲，近期没有打扰你。"
        else:
            return
        a.update(day=day,count=count+1,last_chat=now)
        return row

    def _play(self, row, now,spoken=None):
        h, s = self.host, self.host.sound
        idx = 0 if datetime.fromtimestamp(now).hour<12 else 1 if datetime.fromtimestamp(now).hour<18 else 2
        sentence = VOICE if row["kind"] == "task" else PROMPTS[idx][1]
        if row.get("smart"):
            if not spoken:
                return
            sentence=spoken
        try:
            if h.active() and self._may_speak(now):
                uid = row["id"]
                s.play(0,"assistant",reply=sentence, ready=lambda:self._ready_to_play(uid),
                       time_allowed=self._valid_voice_time)
                self.playing = row["id"], s.run_id
                return
        except (ValueError, OSError):
            pass
        self._outcome(row["id"],"voice",False)

    def _finish_audio(self,now):
        if not self.playing:
            return
        uid, run = self.playing
        s = self.host.sound
        d = self.life._state
        row = next((r for r in data(d)["deliveries"] if r["id"] == uid), None)
        if s.run_id == run and s.cancel:
            if (not row or not _valid(d,row,now) or self._quiet(d,now) or self._busy(now)
                    or not self.options["voice"] or not self._valid_voice_time() or self.idle >= 120):
                s.stop()
            else:
                return
        self.playing = None
        receipt = s.assistant_result
        ok = s.run_id==run and s.state=="completed"
        if receipt and receipt[0] == run:
            ok = receipt[1]
            s.assistant_result = None
        self._outcome(uid, "voice", ok)

    def tick(self):
        h = self.host
        with self.life._lock:
            now = self.life.clock()
            if h.privacy or h.guest or not self.options["enabled"]:
                self.reset_context()
                self.pending_notice = False
                return
            self.companion.prune(now)
            self._context(now)
            self._finish_audio(now)
            current = self.life._state
            old = data(current)
            self.pending_notice = bool(self.testing or any(r["notice"]=="pending" for r in old["deliveries"]))
            blocked = bool(self._quiet(current, now) or self._busy(now) or h.sound.cancel)
            if blocked:
                self.reason = "暂缓主动联系，空闲后再核对有效期。"
            elif self.reason.startswith("暂缓"):
                self.reason = "等待下一条提醒。"
            # No per-second writes or copying of the timeline while idle.
            due = any(t["due"] and t["due"] <= now for t in current["tasks"])
            dirty = any(not _valid(current,r,now) for r in old["deliveries"])
            # Work can be an opportunity for a quiet card. Audio, meetings,
            # explicit focus and user controls still have their own veto.
            smart=self.options["smart"]
            opportunity=not blocked or (smart and self.kind=="work"
                         and not self._quiet(current,now) and not h.sound.cancel)
            check = self.options["checkins"] and opportunity and now-self.last_input >= (60 if smart else 180)
            if not (due or dirty or check):
                return
            d = deepcopy(current)
            a = data(d)
            self._prune(d,a,now)
            row = self._next_task(d,a,now,blocked)
            pending=None
            if not row and check and now-self.last_alert > (60 if smart else 300):
                if self.options["smart"]:
                    pending=self.companion.propose(d,a,now)
                elif not h.cloud.budget.view().get("has_key"):
                    # Standalone offline profiles only. Never substitute a scripted chat after disconnect.
                    row = self._checkin(d,a,now)
            speak = False
            if row:
                speak = now-self.last_alert>=60 and self._may_speak(now)
                row["voice"] = "claimed" if speak else "off"
                self.last_alert = now
                self.pending_notice = self.pending_notice or row["notice"]=="pending"
            if d != current:
                self.life._commit(d)
            if pending:
                self.companion.begin(pending)
            elif row and speak:
                self._play(row,now)

    def take_notice(self):
        with self.host.lock, self.life._lock:
            now = self.life.clock()
            if (self.host.demo or not self.options["notifications"] or not self.host.active()
                    or self._quiet(self.life._state, now)):
                return None
            if self.testing:
                uid, until = self.testing
                self.testing = None
                if now<until:
                    self.test_id = uid
                    self.notified[uid] = now
                    return dict(id=uid)
            if self._busy(now):
                return None
            d = deepcopy(self.life._state)
            a = data(d)
            for r in a["deliveries"]:
                if r["notice"] != "pending":
                    continue
                if (not _valid(d,r,now) or r["seen"] or r["session"] != self.delivery_session
                        or now-r["at"]>60):
                    r["notice"] = "skipped"
                    continue
                r["notice"] = "claimed"
                self.life._commit(d)
                self.notified[r["id"]] = now
                return dict(id=r["id"])
            if d != self.life._state:
                self.life._commit(d)
            self.pending_notice = False
            return None

    def _outcome(self, uid, channel, ok):
        d, now = deepcopy(self.life._state), self.life.clock()
        a = data(d)
        row = next((r for r in a["deliveries"] if r["id"] == uid), None)
        if row and row[channel] == "claimed":
            row[channel] = "sent" if ok else "unknown"
            if ok and _valid(d, row, now):
                self._delivered(d, row, now)
        prefix = "语音已播放。" if channel=="voice" else "Windows 已回报通知展示。"
        fail = "语音未完成，已停止。" if channel=="voice" else "Windows 未确认展示，保留应用内提示。"
        _log(a,now,prefix if ok else fail)
        self.life._commit(d)

    def notice_allowed(self, uid):
        with self.host.lock, self.life._lock:
            d, now = self.life._state, self.life.clock()
            if (not self.options["notifications"] or self.host.demo or self._quiet(d, now)
                    or not self.host.active()):
                return False
            if uid == self.test_id:
                return now-self.last_test < 35
            return not self._busy(now) and any(r["id"]==uid and r["session"]==self.delivery_session
                and not r["seen"] and r["notice"] in ("claimed","sent")
                and _valid(d,r,now) for r in data(d)["deliveries"])

    def notice_result(self, uid, ok):
        with self.host.lock, self.life._lock:
            if self.notified.pop(uid,None) is not None:
                self._outcome(uid,"notice",ok is True)

    def quiet_today(self):
        with self.host.lock:
            if self.host.active() and not self.host.guest and not self.host.privacy:
                self.life.act("quiet",dict(enabled=True),"desktop")
                self.after_change()

    def after_change(self):
        if self.playing:
            self._finish_audio(self.life.clock())

    def view(self, audio=None):
        with self.life._lock:
            d, now = self.life._state, self.life.clock()
            a = data(d)
            opt = self.options
            state = KIND[self.kind] if opt["context"] else "未读取电脑活动"
            if self.idle>=300:
                state = "暂时离开电脑"
            if not opt["enabled"]:
                state = "已暂停主动联系"
            inbox = [dict(id=r["id"],at=r["at"],text=_label(d,r),seen=r["seen"],task=r["task"],
                          version=r["version"],kind=r["kind"],smart=r.get("smart",False)) for r in a["deliveries"] if _valid(d,r,now)]
            if self.life._muted(d, now) or not opt["enabled"]:
                inbox = []
            reason = self.reason
            if d["quiet"] > now:
                reason = "今天别催已开启。可在聊天里输入「恢复提醒」，或等明天自动恢复。"
            elif d["busy"]:
                reason = "当前已设为忙碌，普通提醒稍后再检查。"
            elif opt["smart"] and opt["checkins"] and opt["enabled"] and not self._busy(now) and self.companion.last_result:
                reason=self.companion.last_result
            rhythm=None
            if self.companion.allowed():
                import halo_core
                try:
                    rhythm=halo_core.call("rhythm",now=int(now),history=a.get("habits",{}))
                except ValueError:
                    pass  # unavailable measurements must not prevent private-mode controls
            return dict(options=opt,situation=state,reason=reason,speaker=self._speaker(audio),rhythm=rhythm,
                        leads=[{k:r[k] for k in ("id","text","kind","owner","version","at")} for r in continuity.visible(a)],
                        log=deepcopy(a["log"][:10]),memories=deepcopy(a["memories"][::-1]),
                        inbox=inbox, supports=True)

    def act(self, action, p):
        with self.life._lock:
            h = self.host
            if h.guest or h.privacy:
                raise Denied("隐私或访客模式下已暂停主动联系。")
            now, d = self.life.clock(), deepcopy(self.life._state)
            a = data(d)
            opt = a["options"]
            result = {}
            if action == "set":
                need(set(p)=={"key","value"} and type(p["key"]) is str and p["key"] in DEFAULTS
                     and type(p["value"]) is bool)
                k, value = p["key"], p["value"]
                need(not h.demo or k not in ("voice","notifications","context","checkins","smart","weather","location","learning") or not value,
                     "无声演示不启用主动外放或系统通知。")
                if k=="direct_actions":
                    need(not h.demo and not h.cloud.running,"请先结束当前请求。")
                    need(not value or opt["tools"],"请先开启 GPT 工具。")
                    self.review=None
                if value and k=="smart":
                    need(opt["context"] and opt["checkins"],"请先开启电脑使用状态和主动聊天。")
                if value and k=="location":
                    need(opt.get("weather"),"请先开启在线天气。")
                if not value and k=="weather":
                    opt["location"]=False
                if not value and k in ("context","checkins"):
                    opt["smart"]=False
                if value and k in ("voice","checkins"):
                    need(opt["context"],"请先开启本机状态判断。")
                if k=="context" and not value:
                    opt.update(voice=False,checkins=False)
                    self.reset_context()
                if k=="enabled" and not value:
                    self.reset_context()
                    self.silence()
                if k=="notifications" and not value:
                    self.silence()
                    self.test_id = None
                    for r in a["deliveries"]:
                        if r["notice"]=="pending":
                            r["notice"]="off"
                if k=="tools" and not value:
                    opt["direct_actions"]=False
                    self.review = None
                if not value and k in ("smart","enabled","tools","context","checkins","learning"):
                    self.companion.opener=None
                    self.companion.last_result=""
                    a["deliveries"]=[r for r in a["deliveries"] if not r.get("linked")]
                if not value and h.cloud.running:
                    work=h.cloud.running[0]
                    if ((k in ("smart","context","enabled","checkins","tools","learning") and work.get("decision")) or
                            (k in ("weather","location") and work.get("weather"))):
                        h.cloud.stop()
                opt[k] = value
                result["reply"] = "已保存。"
            elif action=="edit_lead":
                need(not h.demo and not h.cloud.running,"请等待这轮对话结束。")
                continuity.edit(self,a,p)
                self.companion.opener=None
                self.review=None
                a["deliveries"]=[r for r in a["deliveries"] if not r.get("linked")]
                h.cloud.stop(clear=True)
            elif action=="test_notice" and not p:
                need(opt["notifications"] and opt["enabled"] and not h.demo and not self._quiet(d,now),
                     "请在可接收通知时重试。")
                need(now-self.last_test>30,"刚刚已请求展示，请稍后再试。")
                self.testing = key(), now+10
                self.pending_notice = True
                self.last_test = now
                result["reply"] = "已请 Windows 显示一条静音测试通知。"
            elif action in ("share","preview","forget"):
                need(not h.cloud.running,"请先等待 GPT 完成本轮回答。")
                result = self.edit_memory(action,p,a)
                if action=="forget" or (action=="share" and p.get("enabled") is False):
                    a["leads"]=[r for r in a.get("leads",[]) if p["id"] not in r.get("refs",[])]
                    a["deliveries"]=[r for r in a["deliveries"] if not r.get("linked") and not r.get("shared")]
                    h.cloud.stop(clear=True)
                    self.companion.opener=None
                    self.review = None
            elif action=="stop_coaching":
                need(set(p)=={"id","version"})
                task=self.life._item(d,p["id"])
                need(task["version"]==p["version"] and task.get("coaching"),"跟进状态已变化。")
                task.pop("coaching")
                self.companion.opener=None
                self.review=None
                result={"reply":"已停止跟进"}
            elif action=="say":
                result = self.say(p,d,a,now)
                self.companion.activity(a=a)
                self.last_input = now
            elif action=="resolve":
                result = self.resolve(p,d,a,now)
            elif action in ("seen","dismiss","respond") and set(p)=={"id"}:
                item = next((r for r in a["deliveries"] if r["id"]==p["id"] and _valid(d,r,now)),None)
                need(item,"这次提醒已结束。")
                if not item["seen"]:
                    item["seen"] = True
                    self._delivered(d,item,now)
                    _log(a,now,"提醒已在前台显示。")
                if action in ("dismiss","respond"):
                    if item.get("smart"):
                        self.feedback(a,item,"接话" if action=="respond" else "略过",now)
                        self.companion.activity("reply" if action=="respond" else "decline",a=a)
                    item["dismissed"] = True
                self.last_input = now
            else:
                raise Denied("没有开放这项操作。")
            if d != self.life._state:
                self.life._commit(d)
            if action=="resolve" and not h.demo:
                h.cloud.history.resolved(p["id"],p["allow"],result)
            self.after_change()
            return result
