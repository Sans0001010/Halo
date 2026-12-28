"""Bridge between the native decision engine, the encrypted profile and GPT's shared ledger."""
from copy import deepcopy
from datetime import datetime

from assistant_memory import data
from life import SENSITIVE, key
from reminder_rules import SECRET
from gpt_tools import _unsafe
import gpt_text
import halo_core


class Companion:
    def __init__(self, owner):
        self.owner=owner
        self.next_poll=0
        self.pruned=""
        self.last_result=""
        self.opener=None

    def follow(self,uid):
        # Only the GPT-produced line the user is replying to, never a task or a local card.
        if not self.allowed() or not self.opener or self.opener[0]!=uid:
            return None
        if not 0<=self.owner.life.clock()-self.opener[1]<1800:
            self.opener=None
            return None
        return self.opener[2]

    def allowed(self):
        h=self.owner.host
        opt=self.owner.options
        return (not h.demo and not h.guest and not h.privacy and opt["enabled"] and opt["context"]
                and opt["checkins"] and opt["smart"])

    def activity(self,event="turn",*,a=None,seen=None):
        owner=self.owner
        if not self.allowed():
            return
        with owner.life._lock:
            if a is None:
                d=deepcopy(owner.life._state)
                self.activity(event,a=data(d),seen=seen)
                if d!=owner.life._state:
                    owner.life._commit(d)
                return
            now=int(owner.life.clock())
            history=a.get("habits",{})
            if seen is None:
                seen=any(row.get("smart") and row["seen"] and row["at"]>=history.get("offered",now)
                         for row in a["deliveries"])
            try:
                a["habits"]=halo_core.call("learn",now=now,event=event,history=history,seen=seen)
            except ValueError:
                self.last_result="暂时无法更新习惯统计。"

    def prune(self,now):
        life=self.owner.life
        day=str(datetime.fromtimestamp(now).date())
        if day==self.pruned:
            return
        a=data(life._state)
        if a.get("habits"):
            try:
                history=halo_core.call("learn",now=int(now),event="prune",history=a["habits"])
                if history!=a["habits"]:
                    d=deepcopy(life._state)
                    data(d)["habits"]=history
                    life._commit(d)
            except ValueError:
                return
        self.pruned=day

    def propose(self,d,a,now):
        owner=self.owner
        h=owner.host
        if not self.allowed() or now<self.next_poll:
            return None
        self.next_poll=now+10
        if (not 0<=owner.idle<120 or owner.free_since is None or
                any(not r["seen"] for r in a["deliveries"])):
            return None
        history=a.get("habits",{})
        if history.get("next",0)>now or history.get("checks",0)>=12:
            return None
        day=str(datetime.fromtimestamp(now).date())
        state=h.cloud.view()
        if not state["text_ready"]:
            self.last_result="GPT 暂停中，定时提醒仍可用。"
            return None
        transition="normal"
        if 0<now-owner.just_back<=600:
            transition="returned"
        elif 0<now-owner.just_free<=600:
            transition="free"
        shared=[s for s in owner.shared() if not _unsafe(s)]
        try:
            result=halo_core.call("consider",history=history,now=int(now),idle=owner.idle,
                kind=owner.kind,clear=int(now-owner.free_since),since_input=int(now-owner.last_input),
                count=a.get("count",0) if a.get("day")==day else 0,transition=transition,preferences=shared)
            if not result:
                return None
            body=gpt_text.payload(result["prompt"],[])
            body["text"]={"format":result["format"]}
            a["habits"]=result["history"]
            return body, (owner.delivery_session,owner.last_input,owner.free_since,now,day,bool(shared))
        except ValueError:
            self.last_result="当前无法判断，保持安静。"

    def begin(self,pending):
        try:
            self.owner.host.cloud._start(pending[0],background=pending[1])
        except ValueError:
            self.last_result="本次没有启动后台判断。"

    def finish(self,proof,text):
        from attention import _log
        owner=self.owner
        h=owner.host
        with owner.life._lock:
            now=owner.life.clock()
            day=str(datetime.fromtimestamp(now).date())
            session,last_input,free,started,original_day,shared=proof
            if not self.allowed() or session!=owner.delivery_session or not h.active():
                return
            d=deepcopy(owner.life._state)
            a=data(d)
            if (not text or not 0<=now-started<40 or day!=original_day or last_input!=owner.last_input
                    or free!=owner.free_since or owner._quiet(d,now) or h.sound.cancel
                    or now-owner.last_alert<=300 or any(not r["seen"] for r in a["deliveries"])
                    or any(t["due"] and t["due"]<=now for t in d["tasks"])):
                self.last_result="状态已变化，本次保持安静。"
                return
            owner._context(now)
            if (owner._busy(now) or owner.free_since!=free or not 0<=owner.idle<120
                    or not 8<=datetime.fromtimestamp(now).hour<23):
                self.last_result="当前不方便，稍后再考虑。"
                return
            try:
                answer=halo_core.call("validate",text=text)
                msg=answer["message"]
                if _unsafe(msg) or SENSITIVE.search(msg) or SECRET.search(msg):
                    raise ValueError()
                a["habits"]=halo_core.call("learn",history=a["habits"],now=int(now),event=answer["action"],
                                            minutes=answer["next_minutes"],topic=answer["topic"])
            except (ValueError,KeyError,TypeError):
                self.last_result="没有合适的话题，本次保持安静。"
                return
            if answer["action"]=="wait":
                self.last_result="GPT 选择暂不打扰。"
                _log(a,now,self.last_result)
                owner.life._commit(d)
                return
            count=a.get("count",0) if a.get("day")==day else 0
            if count>=2:
                return
            row=owner._event(d,a,now,msg,kind="chat")
            row.update(smart=True,shared=shared,topic=answer["topic"])
            a.update(count=count+1,day=day,last_chat=now)
            speak=owner._may_speak(now)
            row["voice"]="claimed" if speak else "off"
            owner.life._commit(d)
            self.opener=(row["id"],now,msg)
            owner.last_alert=now
            owner.pending_notice=owner.pending_notice or row["notice"]=="pending"
            self.last_result="GPT 发起了一次聊天。"
            owner.reason=self.last_result
            if speak:
                owner._play(row,now)
