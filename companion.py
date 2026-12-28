"""Bridge between the native decision engine, the encrypted profile and GPT's shared ledger."""
from copy import deepcopy
from datetime import datetime
import json
import continuity

from assistant_memory import data
from life import SENSITIVE, key
from reminder_rules import SECRET
from gpt_tools import _unsafe
import gpt_text
import halo_core
import dialogue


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

    def foreground(self,*,linked=False):
        if not self.allowed() or not self.owner.options["tools"]:
            return {}
        d=self.owner.life._state
        now=int(self.owner.life.clock())
        try:
            signals=halo_core.call("habits",history=data(d).get("habits",{}),now=now)
        except halo_core.CoreError:
            # Optional interaction counts cannot veto an incoming chat or
            # grant permission to start a new background conversation.
            signals={}
        if linked:
            signals["主管家线索"]=continuity.context(data(d),now)
        signals["已授权跟进"]=[dict(title=t["title"],progress=t["coaching"]["progress"],
                                  until=datetime.fromtimestamp(t["coaching"]["until"]-1).date().isoformat())
                               for t in dialogue.goals(d,now)]
        return signals

    def propose(self,d,a,now):
        owner=self.owner
        h=owner.host
        if not self.allowed() or now<self.next_poll:
            return None
        self.next_poll=now+10
        if (not 0<=owner.idle<300 or owner.kind not in ("normal","work") or
                any(not r["seen"] for r in a["deliveries"])):
            return None
        history=a.get("habits",{})
        eligible=[t for t in dialogue.goals(d,now) if t["coaching"]["next"]<=now] if owner.options["tools"] else []
        last=history.get("last",0)
        changed=max(owner.just_back,owner.just_free,owner.work_started)
        event=last<int(changed)<=now and now-changed<600
        revisit=any(0<r.get("due",0)<=now for r in a.get("leads",[])) and continuity.permitted(owner)
        if (history.get("next",0)>now and not (eligible or event or revisit)) or now-last<60:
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
            goal=min(eligible,key=lambda t:t["coaching"]["next"],default=None)
            approved=None
            token=None
            if goal:
                meta=goal["coaching"]
                approved=dict(title=goal["title"],progress=meta["progress"],until=int(meta["until"]))
                token=(goal["id"],goal["version"],meta["revision"])
            since=owner.work_started if owner.kind=="work" else owner.free_since
            can_speak=owner._may_speak(now)
            result=halo_core.call("consider",approved_goal=approved,history=history,now=int(now),idle=owner.idle,
                kind=owner.kind,clear=int(now-(since or now)),since_input=int(now-owner.last_input),
                opportunity=bool(event or revisit),voice=can_speak,
                count=a.get("count",0) if a.get("day")==day else 0,transition=transition,preferences=shared)
            if not result:
                return None
            # The model sees only derived notes, aggregate feedback and permissioned facts.
            body=gpt_text.payload(result["prompt"],[])
            body["text"]={"format":result["format"]}
            facts={"近期反馈":[r["event"] for r in a.get("feedback",[]) if now-r["at"]<14*86400][-8:]}
            if continuity.permitted(owner):
                facts["主管家线索"]=continuity.context(a,now,background=True)
                if revisit:
                    facts["事件"]="到达前文建议的关心时间"
            while True:
                extra=json.dumps(facts,ensure_ascii=False,separators=(",",":"))
                body["input"][-1]["content"]=result["prompt"]+"\n"+extra
                if len(json.dumps(body,ensure_ascii=False).encode())<7800 or not facts.get("主管家线索"):
                    break
                facts["主管家线索"].pop()
            if goal:
                goal["coaching"]["next"]=now+900
            if revisit:
                for r in continuity.visible(a):
                    if 0<r.get("due",0)<=now and any(c["内容"]==r["text"] for c in facts["主管家线索"]):
                        r.pop("due",None)
            a["habits"]=result["history"]
            proof=(owner.delivery_session,owner.last_input,owner.free_since,now,day,bool(shared),token,
                   owner.kind,can_speak,bool(facts.get("主管家线索")))
            return body,proof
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
            session,last_input,free,started,original_day,shared,token,kind,can_speak,used_leads=proof
            if not self.allowed() or session!=owner.delivery_session or not h.active():
                return
            d=deepcopy(owner.life._state)
            a=data(d)
            goal=None
            if token:
                goal=next((t for t in dialogue.goals(d,now) if (t["id"],t["version"],t["coaching"]["revision"])==token),None)
                if not goal or not owner.options["tools"]:return
            if (not text or not 0<=now-started<40 or day!=original_day or last_input!=owner.last_input
                    or free!=owner.free_since or owner._quiet(d,now) or h.sound.cancel
                    or owner.last_alert>=started or any(not r["seen"] for r in a["deliveries"])
                    or any(t["due"] and t["due"]<=now and owner.life._active(t)
                           and t["module"] not in d["paused"] for t in d["tasks"])):
                self.last_result="状态已变化，本次保持安静。"
                return
            owner._context(now)
            if (owner.kind!=kind or owner.free_since!=free or not 0<=owner.idle<300
                    or kind not in ("normal","work") or (used_leads and not continuity.permitted(owner))):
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
            if goal:
                goal["coaching"]["next"]=now+(answer.get("goal_minutes") or answer["next_minutes"])*60
            if answer["action"]=="wait":
                self.last_result="GPT 选择暂不打扰。"
                _log(a,now,self.last_result)
                owner.life._commit(d)
                return
            count=a.get("count",0) if a.get("day")==day else 0
            row=owner._event(d,a,now,msg,kind="chat")
            row.update(smart=True,shared=shared,topic=answer["topic"],linked=used_leads)
            if kind=="work" or not owner._valid_voice_time() or used_leads:
                row["notice"]="off"
            if goal:
                row["goal"]=goal["id"]
                row["notice"]="off"
                d["focus"]=goal["id"]
            a.update(count=count+1,day=day,last_chat=now)
            sentence=answer.get("spoken","")
            safe=continuity.safe
            ordinary=(answer.get("private") is False and safe(msg) and
                      (not goal or (safe(goal["title"]) and
                      (not goal["coaching"]["progress"] or safe(goal["coaching"]["progress"])))))
            if not ordinary:
                row["notice"]="off"
            speak=(answer.get("channel")=="voice" and can_speak and ordinary
                   and safe(sentence) and owner._may_speak(now))
            row["voice"]="claimed" if speak else "off"
            owner.life._commit(d)
            self.opener=(row["id"],now,msg,not ordinary)
            h.cloud.history.prompt(row,msg)
            owner.last_alert=now
            owner.pending_notice=owner.pending_notice or row["notice"]=="pending"
            self.last_result="GPT 发起了一次聊天。"
            owner.reason=self.last_result
            if speak:
                owner._play(row,now,sentence)
