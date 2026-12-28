"""Brief owner-visible leads. Never store transcripts, tool results or raw prompts."""
from copy import deepcopy
from datetime import datetime
import json
import re

from assistant_memory import data
from gpt_tools import _unsafe
from life import key, need, SENSITIVE
from reminder_rules import SECRET


KINDS = ("未完话题","偏好","习惯线索")
PRIVATE = re.compile(r"私密|隐私|保密|别记|不要记|不许记|不记录|不要保存|别保存|仅本机|住址|电话|邮箱|病|诊断|血氧|心率|用药|睡眠数据|oura|摄像头|监控画面|银行卡|工资|账单|借款|家庭地址|\d{6}",re.I)
INSTRUCTIONS = (
    " 这是主管家会话。正常接话；需要调用工具时仍直接调用，工具回执不提炼。"
    "普通回答的 reply 是完整自然的回复，其他字段不可在回复中解释。"
    "仅从本轮用户亲自表达的非敏感内容中提炼一条值得以后接续的线索。用第三人称短语改述，不能复制原文。"
    "未完话题记录具体进展或自然的后续切入点，偏好需用户明确表达，习惯推测必须保留不确定性。"
    "不要把你的建议、示例、他人的事、隐私、健康、家庭音视频、凭据、工具内容或旧背景当作新线索。"
    "没有值得记的就用 kind=无、note 为空。更新同一件事时用已有线索的序号 replace，新增则为0。"
    "若此刻有值得之后关心的事，after_minutes 给出下次适合考虑联系的分钟数，否则为0。"
)
FORMAT = dict(type="json_schema",name="halo_dialogue",strict=True,schema=dict(
    type="object",additionalProperties=False,required=["reply","kind","note","replace","after_minutes"],
    properties=dict(reply=dict(type="string"),kind=dict(type="string",enum=["无",*KINDS]),
                    note=dict(type="string",maxLength=88),replace=dict(type="integer",minimum=0,maximum=8),
                    after_minutes=dict(type="integer",minimum=0,maximum=1440))))


def safe(s):
    return (type(s) is str and bool(s.strip()) and s.isprintable() and not _unsafe(s)
            and not SENSITIVE.search(s) and not SECRET.search(s) and not PRIVATE.search(s))


def permitted(owner):
    return (owner.companion.allowed() and owner.options["tools"] and owner.options["learning"]
            and owner.host.cloud.budget.view().get("continuous"))


def visible(a):
    shared={m["id"] for m in a["memories"] if m["shared"]}
    return [r for r in a.get("leads",[]) if set(r.get("refs",[]))<=shared and safe(r["text"])]


def context(a,now,*,background=False):
    rows=visible(a)
    if background:
        rows.sort(key=lambda r:not (0<r.get("due",0)<=now))
    return [dict(序号=i+1,类型=r["kind"],内容=r["text"],用户更正=r["owner"],已到建议时间=0<r.get("due",0)<=now,
                 时间=datetime.fromtimestamp(r["at"]).strftime("%m-%d %H:%M"))
            for i,r in enumerate(rows[:8])]


def attach(body):
    # Sent together with the normal text reply, never an extra inference.
    body["instructions"]+=INSTRUCTIONS
    body["text"]=dict(format=FORMAT)


def partial(raw):
    """Stream just the first JSON string, withholding incomplete escape sequences."""
    header=re.match(r'^\s*\{\s*"reply"\s*:\s*"',raw)
    if not header:
        return ""
    start=header.end()
    try:
        return json.decoder.scanstring(raw,start)[0]
    except ValueError:
        try:
            part=json.decoder.scanstring(raw+'"',start)[0]
            return part[:-1] if part and 0xD800<=ord(part[-1])<=0xDBFF else part
        except ValueError:
            return ""


def unpack(result):
    raw=result["text"]
    try:
        obj=json.loads(raw)
        if type(obj) is not dict or type(obj.get("reply")) is not str:
            raise ValueError()
        result["text"]=obj.pop("reply").strip()
        result["lead"]=obj
    except (ValueError,TypeError):
        result["text"]=partial(raw).strip()


def retain(owner, lead, question):
    if not permitted(owner) or not safe(question) or not isinstance(lead,dict):
        return
    text=lead.get("note")
    kind=lead.get("kind")
    idx=lead.get("replace")
    after=lead.get("after_minutes")
    if (kind not in KINDS or not safe(text) or len(text)>88 or len(text)<3
            or question.strip() in text or text in question or type(idx) is not int or not 0<=idx<=8):
        return
    life=owner.life
    with life._lock:
        d=deepcopy(life._state)
        a=data(d)
        now=int(life.clock())
        if any(m["text"] in text for m in a["memories"]):
            return
        rows=a.setdefault("leads",[])
        old=visible(a)
        if idx and (idx>len(old) or old[idx-1]["owner"]):
            return
        if any(r["text"]==text for r in rows):
            return
        prior=old[idx-1] if idx else None
        if prior:
            rows.remove(prior)
        elif len(rows)>=48:
            last=next((r for r in reversed(rows) if not r["owner"]),None)
            if last is None:
                return
            rows.remove(last)
        rows.insert(0,dict(id=prior["id"] if prior else key(),version=prior["version"]+1 if prior else 1,
                      text=text,kind=kind,owner=False,at=now,refs=[m["id"] for m in a["memories"] if m["shared"]]))
        if type(after) is int and 1<=after<=1440:
            rows[0]["due"]=now+after*60
        life._commit(d)


def edit(owner,a,p):
    need(set(p)=={"id","version","text"} and type(p["version"]) is int and type(p["text"]) is str)
    r=next((i for i in a.get("leads",[]) if i["id"]==p["id"] and i["version"]==p["version"]),None)
    need(r,"这条线索已更新，请重新打开。")
    text=p["text"].strip()
    if text:
        need(len(text)<=88 and safe(text),"请使用不含私密信息的简短描述。")
    # Old versions must not return on a profile restore.
    gone=owner.life._tombstones.load()
    gone["ids"]=sorted(set(gone.get("ids",[]))|{r["id"]})
    owner.life._tombstones.save(gone)
    a["leads"].remove(r)
    if text:
        a["leads"].insert(0,dict(r,id=key(),text=text,owner=True,refs=[],at=int(owner.life.clock())))
        a["leads"][0].pop("due",None)
