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
        self.assertEqual(len(self.calls),2)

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

    def test_winui_plan_cannot_switch_models_or_disclose_secrets(self):
        values=dict(last="",day=0,waiting=False,follow=False,question="",cloud=True)
        for text,mode in [("今天上海天气","weather"),("我想学弹琴","gpt"),("半小时后提醒我出门","direct"),
                          ("停止播放","task"),("你知道怎么发送邮件吗","gpt")]:
            self.assertEqual(self.cloud.act("plan",dict(values,text=text))["mode"],mode)
        self.assertRaises(ValueError,self.cloud.act,"plan",dict(values,text="sk-123456789"))
        self.assertRaises(ValueError,self.cloud.act,"plan",dict(values,text="测试",cloud=False))
        self.assertEqual(self.b.view()["spent"],0)
        self.client.assert_not_called()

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
