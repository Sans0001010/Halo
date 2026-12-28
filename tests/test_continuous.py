"""No network or real account. Verify transcript boundaries and accounting with synthetic turns."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import dialogue
import gpt_text
import gpt_tools
from host import Host
from playback import DemoAudio
from voice import reply_parts


class Conversation(TestCase):
    def setUp(self):
        self.history=[dict(q="问"+str(i),a="回答"+str(i)) for i in range(80)]

    def test_size_not_turn_count(self):
        body=gpt_text.payload("然后呢",self.history,continuous=True,summary="旧的细节")
        self.assertEqual(len(body["input"]),162)
        self.assertEqual(body["input"][1]["content"],"问0")
        self.assertEqual(body["input"][-2]["content"],"回答79")
        self.assertEqual(body["input"][0]["role"],"assistant")
        self.assertNotIn("旧的细节",dialogue.user_lines(body))
        self.assertFalse(body["store"])
        with self.assertRaises(ValueError):
            gpt_text.payload("继续",self.history)
        with self.assertRaises(ValueError):
            gpt_text.payload("继续",[dict(q="a",a="树"*5400)],continuous=True)

    def test_summary_cannot_supply_an_action(self):
        body=gpt_text.payload("就这么办",[],continuous=True,summary="创建待办画海报")
        args=dict(title="画海报",action_scope="direct",reply="加好了。")
        with self.assertRaises(gpt_tools.NotRequested):
            dialogue.validated("add_task",args,dialogue.user_lines(body))

    def test_chinese_questions_and_private_values(self):
        for line in ("密码管理器值得用吗？","忘记密码了怎么办？","我为什么收不到验证码？","银行卡和信用卡有什么区别？"):
            self.assertEqual(gpt_text.payload(line,[])["input"][-1]["content"],line)
            self.assertTrue(reply_parts(line))
        for line in ("密码是示例","验证码 123456","密钥：sk-exampleonly","123456是我的验证码"):
            with self.assertRaises(ValueError):
                gpt_text.payload(line,[])
            self.assertFalse(reply_parts(line))
            with self.assertRaises(ValueError):
                gpt_text.compact_payload([dict(q="你好",a=line)],"")

    def test_differentiate_action_from_conversation(self):
        # A harmless use of a verb in the spoken reply cannot change the operation.
        item=dialogue.validated("add_task",dict(title="画海报",reply="画完再决定要不要发布。",action_scope="direct"),
                                ["今天记个待办，画海报"])
        self.assertEqual(item["name"],"add_task")
        with self.assertRaises(gpt_tools.NotRequested):
            dialogue.validated("add_task",dict(title="发布海报",reply="好的。",action_scope="direct"),
                               ["发布海报"])

    def test_no_memory_tools_or_extra_information_in_summary_request(self):
        body=gpt_text.compact_payload(self.history,"曾经说过的背景")
        self.assertTrue(body["stream"])
        self.assertFalse(body["store"])
        self.assertNotIn("tools",body)
        self.assertTrue(body["input"][0]["content"].endswith("曾经说过的背景"))
        self.assertEqual(len(body["input"]),161)
        for context in ([dict(q="x",a="y",extra="secret")],[],[dict(q="过长",a="长"*7400)]):
            with self.assertRaises(ValueError):
                gpt_text.compact_payload(context,"")


class CompactHost(TestCase):
    def setUp(self):
        self.dir=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("no network")))
        self.run=self.enterContext(patch("gpt_text.TextTurn.run"))
        self.h=Host(self.dir,"http://localhost",adapter=DemoAudio(),active=lambda:True,
                    voice=SimpleNamespace(name="test",phrase="",clips={"preview":b"x"}))
        self.addCleanup(self.h.revoke)
        self.cloud=self.h.cloud
        self.budget=self.cloud.budget
        self.budget.save_key("sk-fake")
        self.budget.use_provider()
        self.args=dict(context=[dict(q="当时在画什么？",a="松林")],summary="")
        self.run.return_value=dict(text="早期目标是松林画。",cost_micros=237)

    def do(self,action,**kw):
        return self.h.handle(True,"POST","/v1/work/gpt",self.h.desktop,dict(action=action,data=kw),
                             uuid4().hex,self.h.epoch)

    def enable(self):
        self.do("continuous",enabled=True,confirmed=True)

    def wait(self):
        limit=time.monotonic()+4
        while self.cloud.running and time.monotonic()<limit:
            time.sleep(.01)
        self.assertFalse(self.cloud.running)
        return self.cloud.view()["chat"]

    def test_grant_required_and_revocation_persists(self):
        with self.assertRaises(ValueError):
            self.do("compact",**self.args)
        self.enable()
        self.assertTrue(self.budget.view()["continuous"])
        self.do("continuous",enabled=False,confirmed=True)
        self.assertFalse(self.budget.view()["continuous"])
        with self.assertRaises(ValueError):
            self.do("ask",text="你好",summary="记忆")
        self.run.assert_not_called()

    def test_two_folds_then_reply_separate_receipts_no_speech(self):
        self.enable()
        self.do("compact",**self.args)
        first=self.wait()
        self.assertTrue(first["compacting"])
        self.assertIsNone(self.cloud.read_turn)
        self.run.return_value=dict(text="松林画改成水彩。",cost_micros=270)
        self.do("compact",summary=first["text"],context=[dict(q="改用水彩吧",a="可以。")])
        second=self.wait()
        self.assertIn(first["text"],self.run.call_args.args[1]["input"][0]["content"])
        self.run.return_value=dict(text="水彩可以先试一张小稿。",cost_micros=119)
        self.do("ask",text="接着说",context=self.args["context"],summary=second["text"])
        result=self.wait()
        self.assertNotIn("compacting",result)
        self.assertIn(second["text"],self.run.call_args.args[1]["input"][0]["content"])
        self.assertEqual(self.budget.view()["spent"],626)
        self.assertEqual(self.budget.view()["reserved"],0)
        self.assertEqual(self.run.call_count,3)
        self.assertFalse(self.h.sound.worker)

    def test_no_precharge_when_budget_only_covers_one_turn(self):
        self.budget.confirm(59000,confirmed=True)
        self.enable()
        with self.assertRaises(ValueError):
            self.do("compact",**self.args)
        self.assertEqual(self.budget.view()["reserved"],0)
        self.run.assert_not_called()

    def test_cancel_no_intermediate_text_leak_or_retry(self):
        self.enable()
        started,release=Event(),Event()
        def wait_for_user(key,body,emit):
            emit("内部压缩片段")
            started.set()
            release.wait(2)
            return dict(text="已过期",cost_micros=91)
        self.run.side_effect=wait_for_user
        self.do("compact",**self.args)
        self.assertTrue(started.wait(1))
        self.assertEqual(self.cloud.view()["chat"]["text"],"")
        self.do("cancel")
        release.set()
        result=self.wait()
        self.assertTrue(result["error"])
        self.assertFalse(result["text"])
        self.assertEqual(self.budget.view()["spent"],91)
        self.assertEqual(self.run.call_count,1)

    def test_oversize_or_tool_response_is_never_applied(self):
        self.enable()
        for extra in (dict(text="长"*1500),dict(text="未验证",tool={"name":"add_task","args":{}})):
            self.run.return_value=dict(cost_micros=123,**extra)
            self.do("compact",**self.args)
            job=self.wait()
            self.assertTrue(job["error"])
            self.assertFalse(job["text"])
        self.assertEqual(self.budget.view()["spent"],246)
        self.assertFalse(self.h.life._state["tasks"])
