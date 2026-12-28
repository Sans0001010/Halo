"""Real Rust planner + service, temporary encrypted state. No capture, cloud or sound."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from host import Host
from playback import DemoAudio
from gpt_budget import Budget, USD
import halo_core


class IntelligentContact(unittest.TestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))/"profile-proof"
        self.now=int(datetime(2027,1,3,10).timestamp())
        self.activity=self.enterContext(patch("attention_windows.sample_context", return_value={"kind":"normal","idle":15}))
        self.h=Host(folder,"http://127.0.0.1:1",voice=SimpleNamespace(name="test",phrase="test",clips={}),
                    adapter=DemoAudio(),active=lambda:True)
        self.addCleanup(self.h.revoke)
        self.h.life.clock=lambda:self.now
        self.att=self.h.attention
        self.att.last_input=self.att.started=self.now
        self.cloud=self.h.cloud
        self.b=self.cloud.budget
        self.b._clock=lambda:self.now
        self.b.save_key("sk-fake")
        self.b.use_provider()
        self.socket=self.enterContext(patch("socket.create_connection",side_effect=AssertionError("offline only")))
        self.client=self.enterContext(patch("gpt_text.TextTurn.run",side_effect=self.response))
        self.choice="talk"
        self.calls=[]
        self.setting("context");self.setting("checkins");self.setting("smart")
        self.att.tick()

    def setting(self,k,value=True):
        self.att.act("set",{"key":k,"value":value})

    def response(self,key,body,emit):
        self.calls.append(body)
        if self.choice=="wait":
            msg=dict(action="wait",topic="不打扰",message="",next_minutes=48)
        else:
            msg=dict(action="talk",topic="兴趣",message="如果只带一支铅笔出门，你会画街角的树还是咖啡店？",next_minutes=55)
        return dict(text=json.dumps(msg,ensure_ascii=False),cost_micros=890)

    def wait(self):
        limit=time.monotonic()+4
        while time.monotonic()<limit:
            with self.h.lock:
                if not self.cloud.running:return
            time.sleep(.01)
        self.fail("request did not finish")

    def advance(self,s):
        self.now+=s
        with self.h.lock:self.att.tick()
        self.wait()

    def test_growth_is_aggregate_and_owner_only(self):
        self.att.companion.activity()
        self.h.device_labels={"sleep":"sample ring","first":"sample camera"}
        view=self.h.snapshot("desktop")
        rhythm=view["attention"]["rhythm"]
        self.assertEqual(sum(p["turns"] for p in rhythm["periods"]),1)
        self.assertEqual(set(rhythm),{"days","periods"})
        self.assertNotIn("demo_nights",view)
        self.assertEqual(view["device_labels"],self.h.device_labels)
        self.assertNotIn("device_labels",self.h.snapshot("phone"))
        self.setting("context",False)
        self.assertIsNone(self.att.view()["rhythm"])
        self.h.hide()
        protected=self.h.snapshot("desktop")
        self.assertNotIn("rhythm",protected["attention"])
        self.assertNotIn("device_labels",protected)

    def test_gpt_chooses_topic_without_personal_text_then_learns_feedback(self):
        self.att.act("say",{"text":"记住我喜欢速写"})
        self.att.act("say",{"text":"记住我最喜欢番茄"})
        m=self.att.view()["memories"][-1]
        self.att.act("share",dict(id=m["id"],version=m["version"],enabled=True))
        self.h.life.act("add",{"title":"个人任务样本"},"desktop")
        self.advance(181)
        self.assertEqual(len(self.calls),1)
        req=self.calls[0]
        self.assertFalse(req["store"])
        self.assertNotIn("tools",req)
        self.assertTrue(req["text"]["format"]["strict"])
        prompt=req["input"][-1]["content"]
        self.assertIn("速写",prompt)
        for s in ("个人任务样本","番茄","window_title","sk-fake"):self.assertNotIn(s,prompt)
        row=self.att.view()["inbox"][0]
        self.assertIn("铅笔",row["text"])
        self.assertFalse(self.cloud.chat["id"])
        self.assertEqual(self.b.view()["spent"],890)
        self.att.act("respond",{"id":row["id"]})
        self.advance(55*60)
        self.assertEqual(len(self.calls),2)
        self.assertIn('"接话":1', self.calls[1]["input"][0]["content"])
        self.assertNotIn("一支铅笔",self.calls[1]["input"][0]["content"])
        self.advance(4*3600)
        self.assertEqual(len(self.calls),3)
        self.assertEqual(self.h.life._state["assistant"]["count"],3)

    def test_opener_is_scoped_and_expires(self):
        self.advance(181)
        row=self.att.view()["inbox"][0]
        self.att.act("respond",dict(id=row["id"]))
        self.assertIsNone(self.att.companion.follow("wrong-id"))
        self.client.side_effect=lambda key,body,emit:dict(text="那就先画树吧。",cost_micros=700)
        self.cloud.act("ask",dict(text="选第一种。",opener=row["id"]))
        self.wait()
        lines=self.client.call_args.args[1]["input"]
        self.assertEqual(lines[-2],dict(role="assistant",content=row["text"]))
        self.assertEqual(lines[-1]["content"],"选第一种。")
        self.now+=1800
        self.assertIsNone(self.att.companion.follow(row["id"]))

    def learn(self):
        self.setting("learning")
        self.b.continuous(True)
        self.b.select_model("text","gpt-6.2-sol",180000)
        self.client.side_effect=lambda key,body,emit:dict(text="先从调配青绿开始吧。",cost_micros=440,
            lead=dict(kind="未完话题",note="尝试给松林插图上色",replace=0,after_minutes=4))

    def test_primary_lead_restarts_and_can_be_corrected_or_forgotten(self):
        from life import Life
        self.learn()
        q="我最近想给森林的画试一下水彩"
        self.cloud.act("ask",dict(text=q,primary=True))
        self.wait()
        self.assertEqual(self.client.call_args.args[1]["text"]["format"]["name"],"halo_dialogue")
        self.assertEqual(self.client.call_count,1)
        clone=Life(self.b.path.parent/"profile-proof",clock=lambda:self.now)
        self.h.life=self.att.life=clone
        note=self.att.view()["leads"][0]
        self.assertNotIn(q,str(clone._state))
        self.assertNotIn("调配青绿",str(clone._state))
        self.assertNotIn(note["text"],str(self.att.companion.foreground()))
        self.cloud.act("ask",dict(text="那上次的事情呢",primary=True))
        self.wait()
        self.assertIn(note["text"],str(self.client.call_args.args[1]["input"]))
        self.client.side_effect=self.response
        self.choice="wait"
        self.advance(181)
        self.advance(61)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[-1]["model"],"gpt-6.2-sol")
        self.assertEqual(self.calls[-1]["max_output_tokens"],768)
        prompt=self.calls[-1]["input"][-1]["content"]
        self.assertIn(note["text"],prompt)
        self.assertNotIn(q,prompt)
        self.assertNotIn("调配青绿",prompt)
        self.assertIn("关心时间",prompt)
        def change(row,text):
            self.att.act("edit_lead",dict(id=row["id"],version=row["version"],text=text))
        change(note,"正在画一幅落日")
        current=self.att.view()["leads"][0]
        self.assertTrue(current["owner"])
        self.assertNotEqual(note["id"],current["id"])
        self.assertIn("一幅落日",str(self.att.companion.foreground(linked=True)))
        self.assertRaises(ValueError,change,note,"")
        change(current,"")
        self.assertFalse(self.att.view()["leads"])
        self.assertNotIn("一幅落日",str(self.att.companion.foreground(linked=True)))

    def test_lead_excludes_child_private_and_unapproved_turns(self):
        self.learn()
        for text,main in [("想画一只鹿",False),("这是私密想法",True),("Oura 数据",True),
                          ("不要记这次的打算",True)]:
            self.cloud.act("ask",dict(text=text,primary=main))
            self.wait()
            self.assertNotIn("halo_dialogue",str(self.client.call_args.args[1]))
        self.setting("learning",False)
        self.cloud.act("ask",dict(text="想画水彩",primary=True))
        self.wait()
        self.assertFalse(self.att.view()["leads"])

    def test_thirteenth_assessment_can_contact_and_unread_still_blocks(self):
        self.choice="wait"
        for _ in range(12):self.advance(48*60+1)
        self.choice="talk"
        self.advance(48*60+1)
        self.assertEqual(len(self.calls),13)
        self.assertTrue(self.att.view()["inbox"])
        self.activity.return_value={"kind":"work","idle":10}
        self.advance(150)
        self.assertEqual(len(self.calls),13)

    def test_due_goal_preempts_later_general_schedule(self):
        self.goal()
        self.choice="wait"
        self.advance(181)
        self.assertNotIn("画完海报",str(self.calls[0]))
        self.advance(1020)
        self.assertIn("画完海报",str(self.calls[1]))

    def voice_scenario(self,message="海报的线稿画得怎样了？",muted=False,private=False):
        s=self.h.sound
        output=[]
        s.voice.clips={"preview":b"x"}
        s.voice.mandarin=True
        s.voice.reply=lambda text:text.encode()
        s.current.update(device_id="sim-speaker",volume=3,reference=55,calibrated_at=self.now)
        s.profiles[s.profile]=s.current.copy()
        def render(device,wav,reference,gain,stop,started):
            started()
            output.append((device,wav.decode(),gain()))
            return "completed"
        s.adapter.play=render
        if muted:
            devices=s.adapter.devices()
            devices[0]["muted"]=True
            s.adapter.devices=lambda:devices
        self.setting("voice")
        self.client.side_effect=lambda key,body,emit:dict(cost_micros=700,text=json.dumps(dict(
            action="talk",message=message,topic="计划",channel="voice",spoken="海报现在画到哪里了？",
            next_minutes=30,goal_minutes=6,private=private),ensure_ascii=False))
        self.advance(1201)
        if s.worker:s.worker.join(2)
        self.assertEqual(self.att.view()["inbox"][0]["text"],message)
        return output

    def test_natural_coaching_voice_uses_pinned_speaker_and_own_schedule(self):
        import dialogue
        self.goal()
        self.assertEqual(self.voice_scenario(),[("sim-speaker","海报现在画到哪里了？",3)])
        self.assertEqual(next(dialogue.goals(self.h.life._state,self.now))["coaching"]["next"],self.now+360)

    def test_private_topic_is_text_even_when_model_picks_voice(self):
        self.assertFalse(self.voice_scenario("这件私密的事还想聊聊吗？"))

    def test_model_can_mark_innocent_sounding_topic_private(self):
        self.assertFalse(self.voice_scenario(private=True))
        self.learn()
        self.cloud.act("ask",dict(text="可以，接着说。",primary=True,opener=self.att.view()["inbox"][0]["id"]))
        self.wait()
        self.assertIsNone(self.cloud.read_turn)
        self.assertFalse(self.att.view()["leads"])

    def test_muted_output_is_text_even_when_model_picks_voice(self):
        self.assertFalse(self.voice_scenario(muted=True))

    def test_work_allows_quiet_text_only(self):
        self.activity.return_value={"kind":"work","idle":12}
        self.assertFalse(self.voice_scenario())

    def test_winui_plan_cannot_switch_models_or_disclose_secrets(self):
        values=dict(last="",day=0,waiting=False,follow=False,question="",cloud=True)
        for text,mode in [("今天上海天气","gpt"),("我想学弹琴","gpt"),("半小时后提醒我出门","gpt"),
                          ("停止播放","gpt"),("你知道怎么发送邮件吗","gpt")]:
            self.assertEqual(self.cloud.act("plan",dict(values,text=text))["mode"],mode)
        self.assertRaises(ValueError,self.cloud.act,"plan",dict(values,text="sk-123456789"))
        self.assertRaises(ValueError,self.cloud.act,"plan",dict(values,text="测试",cloud=False))
        self.assertEqual(self.b.view()["spent"],0)
        self.client.assert_not_called()

    def propose(self, question, name, args, context=None):
        self.client.side_effect=lambda key,body,emit:dict(text="核对",tool=dict(name=name,args=args),cost_micros=600)
        self.cloud.act("ask",dict(text=question,context=context or []))
        self.wait()
        self.client.side_effect=self.response
        return self.cloud.view()["chat"]

    def approve(self, result, allow=True):
        return self.att.act("resolve",dict(id=result["review"]["id"],allow=allow))

    def goal(self):
        self.h.life.act("add",dict(title="不可发送的私人待办"),"desktop")
        turn=self.propose("监督我","start_coaching",
                dict(title="画完海报",minutes="20",until="today",reply="我们先把海报的第一版做出来。"),
                [dict(q="提醒我今天画完海报",a="打算怎么推进？")])
        self.assertEqual(len(self.h.life.view("desktop")["tasks"]),1)
        return self.approve(turn)["id"]

    def chat(self, text):
        """Exercise the desktop plan and ask routes with only the network stubbed."""
        from uuid import uuid4
        def post(action, **params):
            return self.h.handle(True,"POST","/v1/work/gpt",self.h.desktop,
                                 dict(action=action,data=params),uuid4().hex,self.h.epoch)["result"]
        plan=post("plan",text=text,last="",day=0,waiting=False,follow=False,question="",cloud=True)
        self.assertEqual(plan["mode"],"gpt")
        self.client.reset_mock()
        self.client.side_effect=lambda key,body,emit:dict(text="在呀，今天过得怎么样？",cost_micros=700)
        turn=post("ask",text=text)
        self.wait()
        reply=self.cloud.view()["chat"]
        self.assertEqual(reply["id"],turn["id"])
        self.assertFalse(reply["error"])
        self.assertEqual(reply["text"],"在呀，今天过得怎么样？")
        self.client.assert_called_once()
        body=self.client.call_args.args[1]
        self.assertEqual(body["input"][-1],dict(role="user",content=text))
        self.assertNotIn("format",body.get("text",{}))
        return body

    def test_real_clock_after_rescheduling_coaching_can_chat(self):
        self.now+=.625
        self.att.companion.activity()
        history=self.h.life._state["assistant"]["habits"]
        history["next"]=int(self.now)+3600
        self.goal()
        expected=int(self.now)+1201
        updated=self.h.life._state["assistant"]["habits"]["next"]
        self.assertIs(type(updated),int)
        self.assertEqual(updated,expected)
        self.assertIn("画完海报",str(self.chat("在吗？")["input"]))
        self.assertIsNotNone(self.att.view()["rhythm"])

    def test_old_fractional_schedule_loads_without_losing_history(self):
        from life import Life
        self.att.companion.activity()
        state=self.h.life._state
        history=state["assistant"]["habits"]
        history.update(next=self.now+1472.5,checks=4)
        self.h.life._commit(state)
        reopened=Life(self.b.path.parent/"profile-proof",clock=lambda:self.now)
        self.h.life=self.att.life=reopened
        self.assertIsNotNone(self.att.view()["rhythm"])
        body=self.chat("可以陪我聊聊吗")
        self.assertIn("过去14天",str(body["input"]))
        restored=reopened._state["assistant"]["habits"]
        self.assertEqual(restored["next"],self.now+1473)
        self.assertEqual(restored["checks"],4)
        self.assertEqual(restored["slots"][0]["turns"],2)

    def test_bad_optional_history_cannot_veto_an_incoming_message(self):
        self.goal()
        self.h.life._state["assistant"]["habits"]={"slots":"invalid"}
        body=self.chat("今天有点累")
        self.assertNotIn("过去14天",str(body["input"]))
        self.assertIn("画完海报",str(body["input"]))
        self.assertNotIn("不可发送的私人待办",str(body))
        self.assertIsNone(self.att.view()["rhythm"])

    def test_owner_delegates_tasks_supervision_progress_and_completion_in_chat(self):
        import dialogue
        from life import Life
        self.setting("direct_actions")
        title="把海报画完"
        task=self.propose("提醒我今天把海报画完","add_task",dict(title=title,action_scope="direct",reply="今天的清单上加上海报了。"))
        self.assertTrue(task["executed"])
        self.assertNotIn("review",task)
        goal=self.propose("监督我","start_coaching",
                dict(title=title,minutes="20",until="today",reply="我会跟进海报。",action_scope="direct"),
                [dict(q="提醒我今天把海报画完",a=task["spoken"])])
        self.assertTrue(goal["executed"])
        self.assertIsNone(self.att.review)
        self.assertEqual(len(self.h.life._state["tasks"]),1)
        progress=self.propose("画完了线稿","change_task",
            dict(target="current",action="progress",detail="画完了线稿",reply="线稿成了，接下来上色？",action_scope="direct"))
        self.assertTrue(progress["executed"])
        state=Life(self.b.path.parent/"profile-proof",clock=lambda:self.now)._state
        self.assertTrue(state["assistant"]["options"]["direct_actions"])
        self.assertEqual(next(dialogue.goals(state,self.now))["coaching"]["progress"],"画完了线稿")
        done=self.propose("搞定啦","change_task",
            dict(target="current",action="done",detail="-",reply="收工！",action_scope="direct"))
        self.assertTrue(done["executed"])
        self.assertFalse(list(dialogue.goals(self.h.life._state,self.now)))

    def test_direct_reminder_memory_and_private_readback(self):
        self.setting("direct_actions")
        result=self.propose("十分钟后提醒我喝水","create_reminder",
            dict(title="喝水",when="10分钟后",message="喝口水，放松下肩膀。",reply="十分钟后叫你。",action_scope="direct"))
        self.assertTrue(result["executed"])
        self.assertEqual(self.h.life._state["tasks"][0]["due"],self.now+600)
        memo=self.propose("记住我喜欢蓝色","remember",dict(text="我喜欢蓝色",reply="蓝色，记下了。",action_scope="direct"))
        self.assertTrue(memo["executed"])
        self.assertFalse(self.att.shared())
        lookup=self.propose("有哪些偏好","recall",dict(query="*",reply="这些是你的偏好。",action_scope="direct"))
        self.assertIn("蓝色",lookup["text"])
        self.assertNotIn("蓝色",lookup["spoken"])
        self.assertIsNone(self.att.review)

    def test_permission_off_ambiguous_and_protected_actions_cannot_bypass_review(self):
        args=dict(title="画海报",reply="海报加好了。",action_scope="direct")
        manual=self.propose("画海报","add_task",args)
        self.assertIn("review",manual)
        self.assertFalse(self.h.life._state["tasks"])
        self.setting("direct_actions")
        ask=self.propose("画海报","add_task",args|dict(action_scope="review",reply="要加进今天的待办吗？"))
        self.assertTrue(ask["needs_detail"])
        self.assertNotIn("review",ask)
        self.assertFalse(self.h.life._state["tasks"])
        for line in ("不要添加画海报","举例画海报","别再提醒我画海报","付款后画海报","完全无关"):
            blocked=self.propose(line,"add_task",args)
            self.assertFalse(blocked.get("executed"))
            self.assertFalse(self.h.life._state["tasks"])
        self.propose("记一下画海报","add_task",args)
        cancel=self.propose("取消画海报","change_task",
            dict(target="current",action="cancel",detail="-",reply="取消好了。",action_scope="direct"))
        self.assertIn("review",cancel)
        self.assertNotIn("取消好了",cancel["text"])
        self.assertNotEqual(self.h.life._state["tasks"][0]["state"],"cancel")
        self.setting("tools",False)
        self.assertFalse(self.att.options["direct_actions"])
        self.assertIsNone(self.att.review)

    def test_coaching_context_persists_and_waits_then_stops(self):
        import dialogue
        from life import Life
        uid=self.goal()
        clone=Life(self.b.path.parent/"profile-proof",clock=lambda:self.now)
        self.assertEqual(next(dialogue.goals(clone._state,self.now))["id"],uid)
        progress=self.propose("已经画完了线稿","change_task",
                dict(target="current",action="progress",detail="画完了线稿",reply="线稿先记到这一阶段。"))
        self.approve(progress)
        self.choice="wait"
        self.advance(1201)
        self.assertEqual(len(self.calls),1)
        prompt=self.calls[-1]["input"][-1]["content"]
        self.assertIn("画完海报",prompt)
        self.assertIn("画完了线稿",prompt)
        self.assertNotIn("不可发送的私人待办",prompt)
        self.assertFalse(self.att.view()["inbox"])
        self.choice="talk"
        self.advance(48*60+1)
        self.assertTrue(self.att.view()["inbox"])
        self.assertEqual(self.h.life._state["assistant"]["deliveries"][-1]["voice"],"off")
        self.assertIn("画完海报",str(self.att.companion.foreground()))
        self.att.act("stop_coaching",dict(id=uid,version=1))
        self.assertNotIn("画完海报",str(self.att.companion.foreground()))
        self.assertFalse(self.att.view()["inbox"])
        self.assertEqual(len(self.h.life.view("desktop")["tasks"]),2)

    def test_complete_target_during_assessment_drops_late_message(self):
        uid=self.goal()
        begun=threading.Event()
        done=threading.Event()
        def block(*args):
            begun.set()
            done.wait(2)
            return self.response(*args)
        self.client.side_effect=block
        self.now+=1500
        with self.h.lock:self.att.tick()
        self.assertTrue(begun.wait(1))
        with self.h.lock:self.h.life.act("task",dict(id=uid,version=1,state="done"),"desktop")
        done.set()
        self.wait()
        self.assertFalse(self.att.view()["inbox"])
        self.assertNotIn("画完海报",str(self.att.companion.foreground()))

    def test_coaching_decline_no_plan_and_cloud_disabled_no_template(self):
        r=self.propose("今天盯着我画海报","start_coaching",
            dict(title="画海报",minutes="30",until="today",reply="今天关注海报进度。"))
        self.approve(r,False)
        with self.assertRaises(ValueError):self.approve(r)
        self.assertEqual(self.h.life.view("desktop")["tasks"],[])
        self.b.close()
        self.advance(1600)
        self.assertFalse(self.att.view()["inbox"])

    def test_turn_after_pending_local_question_is_never_forced_into_time_parser(self):
        draft=self.att.act("say",{"text":"提醒我今天把海报画完"})
        self.assertIn("question",draft)
        params=dict(last="",day=0,waiting=False,follow=False,cloud=True,question=draft["question"])
        with patch("reminder_rules.assistant_command",side_effect=AssertionError("No keyword routing")):
            for q in ("监督我","我改主意了","你帮我记住喜欢蓝色","把这件事放进待办"):
                plan=self.cloud.act("plan",dict(params,text=q))
                self.assertEqual((plan["mode"],plan["use_question"]),("gpt",False))
        r=self.propose("监督我","start_coaching",dict(title="画完海报",minutes="25",until="today",reply="海报画到哪里了？"),
                       [dict(q="提醒我今天把海报画完",a="准备几点开始？")])
        self.assertIn("画完海报",r["review"]["preview"])
        self.assertFalse(self.h.life.view("desktop")["tasks"])

    def test_agent_reminder_uses_gpt_wording_no_canned_followup(self):
        self.setting("checkins",False)
        r=self.propose("喝水那件事十分钟后叫我","create_reminder",
                dict(title="喝水",when="10分钟后",message="画到哪了？手边的水喝一口吧。",reply="十分钟后休息一下。"))
        self.approve(r)
        self.advance(601)
        row=self.att.view()["inbox"][0]
        self.assertIn("手边的水",row["text"])
        self.att.act("seen",dict(id=row["id"]))
        self.advance(901)
        self.assertEqual(len(self.att.view()["inbox"]),1)

    def test_tool_results_stay_local_and_private_memories_are_not_auto_shared(self):
        r=self.propose("记着我喜欢看短篇","remember",dict(text="喜欢看短篇",reply="把这个阅读偏好留下？"))
        self.approve(r)
        self.assertFalse(self.att.shared())
        r=self.propose("上一回说过喜欢看什么？","recall",dict(query="*",reply="在这里找一下。"))
        self.assertNotIn("短篇",str(self.client.call_args.args[1]))
        self.assertIn("短篇",self.approve(r)["reply"])

    def test_model_can_skip_and_schedule_own_retry(self):
        self.choice="wait"
        self.advance(200)
        self.assertFalse(self.att.view()["inbox"])
        self.advance(47*60)
        self.assertEqual(len(self.calls),1)
        self.advance(61)
        self.assertEqual(len(self.calls),2)
        self.assertFalse(self.att.view()["inbox"])

    def test_do_not_deliver_when_state_changes_during_request(self):
        def override(*args):
            self.activity.return_value=dict(kind="game",idle=0)
            return self.response(*args)
        self.client.side_effect=override
        self.advance(190)
        self.assertTrue(self.calls)
        self.assertFalse(self.att.view()["inbox"])
        self.assertEqual(self.b.view()["spent"],890)

    def test_unconfirmed_or_bad_decision_never_becomes_a_template(self):
        self.client.return_value=dict(text="invalid",cost_micros=723)
        self.client.side_effect=None
        self.advance(201)
        self.assertFalse(self.att.view()["inbox"])
        self.assertEqual(self.b.view()["spent"],723)
        self.b.close()
        self.advance(4000)
        self.assertFalse(self.att.view()["inbox"])
        self.assertEqual(self.client.call_count,1)

    def test_withdraw_while_in_flight(self):
        started=threading.Event()
        release=threading.Event()
        def block(*args):
            started.set()
            release.wait(2)
            return self.response(*args)
        self.client.side_effect=block
        self.now+=202
        with self.h.lock:self.att.tick()
        self.assertTrue(started.wait(1))
        with self.h.lock:self.setting("smart",False)
        release.set()
        self.wait()
        self.assertFalse(self.att.view()["inbox"])
        self.assertEqual(self.b.view()["spent"],890)

    def test_external_billing_persists_caps_and_unknown_hold(self):
        self.now+=86401
        b=Budget(self.b.path.parent/"profile-proof",clock=lambda:self.now)
        self.assertTrue(b.view()["ready"] and b.view()["provider"])
        self.assertIsNone(b.view()["balance"])
        self.assertEqual(b.view()["remaining"],150*USD)
        self.assertRaises(ValueError,b.reserve,151*USD)
        ticket=b.reserve(30000)
        b.settle(ticket,None)
        self.assertFalse(b.view()["ready"])
        self.assertEqual(b.view()["reserved"],30000)
        b.use_provider()
        self.assertTrue(b.view()["ready"])
        self.assertEqual(b.view()["remaining"],150*USD-30000)
        b.save_key("sk-another")
        self.assertFalse(b.view()["ready"])

    def test_weather_interpretation_no_coordinates_and_no_history(self):
        self.setting("weather")
        self.setting("location")
        actual=halo_core.call
        sent=[]
        def capture(op,**fields):
            if op=="weather":
                sent.append(fields)
                return dict(facts="上海 · 今天 晴 10°C\nOpen-Meteo",card=dict(title="上海"))
            return actual(op,**fields)
        self.client.side_effect=lambda k,p,emit:dict(text="可以出门晒太阳。",cost_micros=500)
        with patch("halo_core.call",side_effect=capture):
            rid=self.cloud.act("weather",dict(text="上海今天天气如何",last="",waiting=False,day=0,follow=False))
            self.wait()
        self.assertEqual(rid["id"],self.cloud.chat["id"])
        self.assertEqual(len(sent),1)
        self.assertEqual(sent[0]["city"],"上海")
        self.assertIn("晒太阳",self.cloud.chat["text"])
        self.assertIn("Open-Meteo",self.cloud.chat["text"])
        body=self.client.call_args.args[1]
        self.assertEqual(len(body["input"]),1)
        self.assertNotIn("tools",body)
        self.assertNotIn("longitude",str(body))
        self.assertEqual(self.b.view()["spent"],500)

    def test_offline_no_hidden_cloud_calls_for_unavailable_weather(self):
        params=dict(text="今天天气",last="",day=0,waiting=False,follow=False)
        self.assertRaises(ValueError,self.cloud.act,"weather",params)
        self.setting("weather")
        self.cloud.act("weather",params)
        self.wait()
        self.assertTrue(self.cloud.chat["waiting_city"])
        self.client.assert_not_called()
        self.socket.assert_not_called()
