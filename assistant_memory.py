"""Owner-controlled memories and one-shot local review of proposed GPT tools."""
from copy import deepcopy
import re
import secrets
import time

from life import clean, key, need, SENSITIVE
from reminder_rules import SECRET, REMEMBER, RECALL, create, summary

DEFAULTS = dict(enabled=True, context=False, notifications=False, checkins=False, voice=False, tools=True,
                smart=False,weather=False,location=False,direct_actions=False,learning=False)


def data(d):
    return d.setdefault("assistant", dict(options=DEFAULTS.copy(), memories=[], deliveries=[], log=[]))


def recall(rows, query):
    search = re.sub(r"[你我吗么的？?，。、：: ]|哪些|什么|事情|关于|知道|还记得", "", query)
    found = [r["text"] for r in reversed(rows) if not search or search.casefold() in r["text"].casefold()]
    if not found:
        return "没有找到相关的长期记忆。你可以说「记住我喜欢早上散步」。"
    return "我记得这些。\n" + "\n".join("• "+s for s in found[:8])


def remember(rows, text):
    text = clean(text)
    need(not SECRET.search(text), "不记录密码、密钥、验证码或支付凭证。")
    if any(m["text"] == text for m in rows):
        return "已经记住这件事了。"
    need(len(rows) < 200, "目前最多保留 200 条明确记忆，请先整理不再需要的内容。")
    rows.append(dict(id=key(), text=text, shared=False, version=1))
    return "记住了。只存在本机，可在「主动提醒与记忆」里管理。"


class OwnerActions:
    def reset_owner(self):
        self.review = None
        self.deletion = None
        self.questions = {}

    def shared(self):
        d = self.life._state
        if self.host.demo or self.host.privacy or self.host.guest or not self.options["tools"]:
            return []
        return [r["text"] for r in data(d)["memories"] if r["shared"] and
                not SECRET.search(r["text"]) and not SENSITIVE.search(r["text"])][-6:]

    def suggest_tool(self, tool, user_text):
        """Generate an expiring proposal. No local write and no follow-up API call."""
        from gpt_tools import validate_tool
        from reminder_parse import parse_when
        need(self.options["tools"] and not self.host.demo, "已暂停 GPT 工具。")
        validate_tool(tool["name"], tool["args"], user_text)
        now = self.life.clock()
        name, args = tool["name"], tool["args"]
        plan = None
        if name == "create_reminder":
            parsed = parse_when(args["when"], now)
            need(parsed and "due" in parsed and "clarify" not in parsed, "请重新说明准确的提醒时间。")
            plan = dict(parsed, title=clean(args["title"], 80))
            preview = "创建本机提醒，" + summary(plan)
        elif name == "list_tasks":
            preview = "在本机列出当前待办，结果不发送给 GPT。"
        elif name == "remember":
            preview = "保存到本机长期记忆，默认不共享给 GPT。\n" + clean(args["text"])
        elif name == "recall":
            preview = "仅在本机查询记忆「" + clean(args["query"], 80) + "」，结果不发送给 GPT。"
        else:
            raise ValueError("未知的工具请求。")
        self.review = dict(id=key(), name=name, args=deepcopy(args), plan=plan, preview=preview,
                           until=time.monotonic()+90, epoch=self.host.epoch)
        return {k:self.review[k] for k in ("id", "preview")}

    def resolve(self, p, d, a, now):
        need(set(p) == {"id", "allow"} and type(p["allow"]) is bool)
        item = self.review
        need(item and item["id"] == p["id"] and item["until"] > time.monotonic()
             and self.options["tools"] and self.host.epoch == item["epoch"], "提议已失效，没有执行。")
        self.review = None
        if not p["allow"]:
            return {"reply": "没有执行这次建议。"}
        if item.get("agent"):
            import dialogue
            return dialogue.execute(self,item,d,a,now)
        name, args = item["name"], item["args"]
        if name == "create_reminder":
            plan = item["plan"]
            need(plan["due"] > now or plan["condition"] in ("game_end","idle"), "提醒时间已过，请重新安排。")
            return create(self.life, d, plan, now)
        if name == "list_tasks":
            names = [t["title"] for t in d["tasks"] if self.life._active(t) and t["module"] not in d["paused"]]
            return {"reply": "\n".join("• "+s for s in names[:20]) or "现在没有待办。"}
        if name == "remember":
            return {"reply": remember(a["memories"], args["text"])}
        need(name == "recall")
        return {"reply": recall(a["memories"], args["query"])}

    def say(self, p, d, a, now):
        from reminder_parse import parse_reminder, parse_when
        need(set(p) in ({"text"}, {"text","question"}))
        text = clean(p["text"])
        if p.get("question"):
            need(type(p["question"]) is str)
            draft = self.questions.pop(p["question"], None)
            need(draft and draft[0] > time.monotonic(), "上次时间确认已过期，请重新说明。")
            if text in ("取消","算了","不用了","不提醒了"):
                return {"reply": "已取消这次创建。"}
            if draft[4]:
                plan = draft[4]
                if plan["due"] <= now and plan["condition"] not in ("game_end","idle"):
                    return {"reply":"刚才的时间已经过了，请重新告诉我时间和事项。"}
                if parse_when(text, now) or text.endswith(("？","?")):
                    return {"reply":"还没有创建。请把时间和事项一起告诉我。"}
                return create(self.life,d,dict(plan,title=clean(text,100)),now)
            when = text
            if text in ("上午","下午","早上","晚上","中午","凌晨"):
                when = text+draft[3]
            if draft[2] and re.match(r"^(?:上午|下午|晚上|中午|凌晨|早上|\d{1,2}:)",when):
                when = draft[2]+when
            result = parse_when(when, now)
            if result is None:
                return {"reply":"没有听懂新的时间，这次没有安排提醒。"}
            result = dict(result, title=draft[1])
        elif match := RECALL.fullmatch(text):
            return {"reply": recall(a["memories"], match[1])}
        elif match := REMEMBER.fullmatch(text):
            return {"reply": remember(a["memories"], match[1])}
        elif text == "恢复提醒":
            d["quiet"] = 0
            return {"reply": "已恢复普通提醒。"}
        else:
            result = parse_reminder(text, now)
        if not result:
            numeric = re.fullmatch(r"([1-9]\d{0,2}分钟后)提醒我[。！!？?]?", text)
            if numeric:
                result = {"clarify":"需要提醒你做什么？", "waiting_for_item":parse_when(numeric[1],now)}
        if not result:
            return {"reply": "还没设置提醒。请告诉我具体时间和事项，例如「十分钟后提醒我喝水」。"}
        if "clarify" in result:
            reply = {"reply": result["clarify"]}
            if result.get("title") or result.get("waiting_for_item"):
                ticket = key()
                self.questions = {i:v for i,v in self.questions.items() if v[0]>time.monotonic()}
                day = re.search(r"今天|明天|后天|(?:下|本|这)?周[一二三四五六日天]",text)
                clock = re.search(r"[0-9两一二三四五六七八九十]+点(?:半|[一二三四五六七八九十0-9]+分)?",text)
                self.questions[ticket] = (time.monotonic()+180, result.get("title",""),
                                          day[0] if day else "",clock[0] if clock else "",
                                          result.get("waiting_for_item"))
                reply["question"] = ticket
            return reply
        return create(self.life, d, result, now)

    def edit_memory(self, action, p, a):
        fields = {"id", "version"}
        if action == "share":
            fields.add("enabled")
        elif action == "forget":
            fields.update(("ticket","confirmed"))
        need(set(p) == fields and type(p["version"]) is int)
        rows = a["memories"]
        item = next((m for m in rows if m["id"] == p["id"] and m["version"] == p["version"]), None)
        need(item, "记忆已变化，请重新核对。")
        if action == "share":
            need(type(p["enabled"]) is bool)
            if p["enabled"]:
                need(not self.host.demo and not SENSITIVE.search(item["text"]) and not SECRET.search(item["text"]),
                     "本条记忆仅可留在本机。")
            item.update(shared=p["enabled"], version=item["version"]+1)
            return {"reply": "已更新这条记忆的使用范围。"}
        if action == "preview":
            token = secrets.token_urlsafe(24)
            self.deletion = (item["id"], item["version"], token, time.monotonic()+60, self.host.epoch)
            return dict(ticket=token, reply="确认从 Halo 长期记忆中移除下列一条内容？恢复旧档案也会排除它。"
                        "不会清除其他对话、已传给服务商的内容或原备份文件。\n\n"+item["text"])
        need(action == "forget")
        proof, self.deletion = self.deletion, None
        need(proof and proof[:3] == (item["id"], item["version"], p["ticket"]) and
             p["confirmed"] is True and proof[3] > time.monotonic() and proof[4] == self.host.epoch,
             "确认已失效或内容已变更，没有删除。")
        removed = self.life._tombstones.load()
        removed["ids"] = sorted(set(removed.get("ids", [])) | {item["id"]})
        self.life._tombstones.save(removed)
        rows.remove(item)
        return {"reply": "这条长期记忆已移除。"}
