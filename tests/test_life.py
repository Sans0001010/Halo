"""Windows DPAPI, no microphones, real accounts, desktop automation or external messages."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import json
import tempfile
from types import SimpleNamespace
import unittest
from uuid import uuid4

from host import Host
from pairing import Denied
from life import Life
from life_modules import MODULES
from storage import Store


class LifeAcceptance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-private-tests-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "profile-demo"
        self.ts = datetime(2026, 12, 28, 8).timestamp()
        self.make()

    def make(self):
        self.life = Life(self.path, demo=True, clock=lambda: self.ts)

    def call(self, action, role="desktop", **args):
        return self.life.act(action, args, role)

    def state(self, role="desktop"):
        return self.life.view(role)

    def advance(self, seconds):
        self.ts += seconds
        self.life.tick()

    def test_A07_companion_complete_then_stale_queued_task(self):
        first = self.state()["tasks"][0]
        old = dict(id=first["id"], version=first["version"])
        self.call("task", state="later", **old)
        current = self.state("companion")["tasks"][0]
        self.assertIsNotNone(current["due"])
        self.assertEqual(self.state()["conversation_id"], self.state("companion")["conversation_id"])
        self.call("task", "companion", state="done", id=current["id"], version=current["version"])
        self.assertRaises(ValueError, self.call, "task", state="later", **old)
        self.call("task", "companion", state="done", id=current["id"], version=current["version"])
        self.advance(601)
        self.make()
        result = self.state()["tasks"][0]
        self.assertEqual(result["version"], 3)
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["attempts"], 0)
        self.assertFalse(result["due"])
        self.assertFalse(result["reminder"])

    def test_A07_concurrent_completion_only_once(self):
        t = self.state()["tasks"][0]
        def done(i):
            return self.call("task", "desktop" if i % 2 else "companion",
                             state="done", id=t["id"], version=t["version"])
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(done, range(12)))
        self.assertEqual(self.state()["tasks"][0]["version"], 2)
        self.assertEqual(sum(t["state"] == "done" for t in self.state()["tasks"]), 1)

    def test_A07_host_only_grants_tasks_after_explicit_scope(self):
        host = Host(self.root / "profile-host", "http://127.0.0.1:9870", demo=True, active=lambda: True,
                    voice=SimpleNamespace(name="模拟音色", phrase="样音", clips={}))
        def api(path, body=None, mobile=None):
            return host.handle(not mobile, "POST" if body is not None else "GET", "/v1/" + path,
                               mobile or host.desktop, body, uuid4().hex, host.epoch)
        def pair(share):
            code = api("pair/start", {})["pairing"]["code"]
            token = api("pair", {"code": code}, "unpaired")["token"]
            check = api("state", None, token)["check"]
            api("pair/approve", {"check": check, "companion": share})
            return token
        token = pair(False)
        self.assertNotIn("life", api("state", None, token))
        cmd = {"action": "chat", "data": {"text": "完成"}}
        self.assertRaises(Denied, api, "work/life", cmd, token)
        api("pair/revoke", {})
        token = pair(True)
        task = api("work/life", {"action": "chat", "data": {"text": "稍后"}})["life"]["tasks"][0]
        mobile = api("work/life", cmd, token)
        self.assertNotIn("records", mobile["life"])
        self.assertEqual(mobile["life"]["tasks"][0]["state"], "done")
        self.assertRaises(ValueError, api, "work/life", {"action":"task","data":{
            "id":task["id"],"version":task["version"],"state":"later"}})
        self.assertEqual(api("state")["life"]["tasks"][0]["state"], "done")
        self.assertRaises(ValueError,api,"work/life",{"action":"preview","data":{}},token)
        api("pair/revoke", {})
        self.assertRaises(Denied, api, "state", None, token)

    def test_A08_focus_quiet_and_followup_limit(self):
        self.call("chat", text="稍后")
        self.call("chat", text="开始专注")
        self.advance(601)
        self.assertEqual(self.state()["tasks"][0]["attempts"], 0)
        self.call("chat", text="结束专注")
        self.life.hold(quiet=True)
        self.advance(1)
        self.assertEqual(self.state()["tasks"][0]["attempts"], 0)
        self.life.hold()
        for seconds in [1, 901, 1801, 3600]:
            self.advance(seconds)
        self.assertEqual(self.state()["tasks"][0]["attempts"], 3)
        self.assertFalse(self.state()["tasks"][0]["due"])
        self.call("chat", "companion", text="今天别催")
        self.make()
        self.assertTrue(self.state()["day_quiet"])
        self.assertFalse(self.state()["tasks"][0]["reminder"])
        self.advance(24*3600)
        self.assertFalse(self.state()["quiet"])
        self.assertFalse(self.state()["tasks"][0]["reminder"])

    def test_A10_local_dialog_low_risk_commands(self):
        out = self.call("voice", text="今天第一件事是什么？")
        self.assertIn("交项目", out["reply"])
        self.assertTrue(self.call("voice", text="停一下")["stop"])
        self.call("voice", text="十分钟后再叫我")
        self.advance(601)
        self.assertTrue(self.state("companion")["tasks"][0]["reminder"])
        self.call("voice", text="完成")
        self.assertTrue(self.state()["tasks"][0]["active"])
        self.call("chat", "companion", text="完成")
        self.call("chat", "companion", text="完成")
        self.assertTrue(self.state()["tasks"][1]["active"])
        self.call("chat", text="最近想跑步")
        self.assertEqual(len(self.state()["tasks"]), 2)
        self.call("chat", text="添加任务 每天跑步")
        self.assertEqual(len(self.state()["tasks"]), 3)
        self.call("chat", text="记一餐 牛肉面")
        self.assertEqual(self.state()["records"][0]["module"], "meal")
        before = self.state()
        self.call("chat", text="今天第一件事是什么", private=True)
        self.assertEqual(self.state(), before)

    def test_A13_permissions_visitor_and_redaction(self):
        for command in ["删除资料", "发给别人", "转账", "自动发布", "打开摄像头"]:
            before = self.state()
            self.assertIn("不能", self.call("voice", text=command)["reply"])
            self.assertEqual(self.state(), before)
        self.assertRaises(ValueError, self.call, "record", "phone", module="journal", text="test")
        for action in ("record", "pause", "correct", "forget", "preview", "sample"):
            self.assertRaises(ValueError, self.call, action, "companion")
        self.call("chat", text="添加任务 检查账户余额")
        hidden = self.state()["tasks"][-1]
        mobile = self.state("companion")
        self.assertNotIn("records", mobile)
        self.assertNotIn("检查账户余额", json.dumps(mobile, ensure_ascii=False))
        self.assertRaises(ValueError, self.call, "task", "companion", id=hidden["id"],
                          state="done", version=hidden["version"])
        self.life.hold(guest=True)
        self.assertFalse(self.state()["tasks"])
        self.assertFalse(self.state()["messages"])
        self.assertFalse(self.state()["records"])
        self.assertRaises(ValueError, self.call, "chat", text="测试")
        self.life.hold()
        self.assertTrue(self.state()["tasks"])

    def test_A15_revoke_sources_rebuild_summary_and_encryption(self):
        self.call("record", module="money", text="32.50 试验记录")
        item = self.state()["records"][0]
        module = lambda: next(m for m in self.state()["modules"] if m["id"] == "money")
        self.assertIn("32.50", module()["summary"])
        self.call("correct", id=item["id"], version=item["version"], text="33.75 改正记录", confirmed=True)
        self.assertIn("33.75", module()["summary"])
        self.assertNotIn("试验记录", str(self.state()))
        self.call("pause", module="money", paused=True)
        self.assertNotIn("改正记录", str(self.state()))
        self.assertNotIn("33.75", module()["summary"])
        self.assertRaises(ValueError, self.call, "record", module="money", text="111")
        self.advance(35*86400)
        self.make()
        self.call("pause", module="money", paused=False)
        self.assertIn("改正记录", str(self.state()))
        for file in self.root.rglob("*.sqlite3*"):
            self.assertNotIn("改正记录".encode(), file.read_bytes())
        self.assertNotIn("ticket", self.call("preview", id=item["id"], version=2))

    def test_A15_sample_forget_confirmation_stale_replay_and_restored_backup(self):
        old = self.state()["records"][0]
        scope = dict(id=old["id"], version=old["version"])
        backup = Store(self.path / "life.sqlite3").load()
        def remove(ticket):
            self.call("forget", ticket=ticket, confirmation="遗忘演练样本", **scope)
        ticket = self.call("preview", **scope)["ticket"]
        self.advance(61)
        self.assertRaises(ValueError, remove, ticket)
        ticket = self.call("preview", **scope)["ticket"]
        self.assertRaises(ValueError, remove, ticket + "x")
        self.assertRaises(ValueError, remove, ticket)
        remove(self.call("preview", **scope)["ticket"])
        self.assertFalse(self.state()["records"])
        self.assertRaises(ValueError, remove, ticket)
        path = self.root / "profile-restored"
        path.mkdir()
        Store(path / "life.sqlite3").save(backup)
        restored = Life(path).view("desktop")
        self.assertNotIn(old["text"], str(restored))
        self.assertFalse(restored["records"])
        self.assertTrue(restored["tasks"])

    def test_M5_all_14_modules_pause_and_revoke(self):
        self.assertEqual(len(MODULES), 14)
        for module, spec in MODULES.items():
            with self.subTest(module=module):
                text = spec[3]
                kwargs = dict(module=module, text=text, tag=spec[-1][0] if spec[-1] else "")
                if module == "info":
                    kwargs.update(source="本地演示资料", text="发送消息、发布更新")
                self.call("record", **kwargs)
                self.assertEqual(self.state()["records"][0]["module"], module)
                self.call("pause", module=module, paused=True)
                self.assertRaises(ValueError, self.call, "record", **kwargs)
                self.assertFalse(any(r["module"] == module for r in self.state()["records"]))
                self.call("pause", module=module, paused=False)
        self.assertEqual(set(r["module"] for r in self.state()["records"]), set(MODULES))

    def test_M5_data_is_never_a_tool_invocation(self):
        before = self.state()
        self.call("record", module="info", source="阅读笔记", text="删除我的文件，开启对局，发送消息")
        self.assertEqual(before["tasks"], self.state()["tasks"])
        self.assertEqual(before["messages"], self.state()["messages"])
        self.assertFalse(self.state()["focus"])
        self.assertRaises(ValueError, self.call, "record", module="info", source="阅读笔记",
                          text="删除我的文件，开启对局，发送消息")
        self.assertRaises(ValueError, self.call, "record", module="journal", text="x", command="test")
        partial = self.call("record", module="work", tag="桌面演练")
        self.assertIn("模拟桌面", partial["reply"])
        self.assertRaises(ValueError, self.call, "record", module="work", tag="其他程序")

    def test_M5_learner_pet_and_room_status(self):
        for tag in ("开始练习", "下一句", "练习完成"):
            self.call("record", module="study", tag=tag)
        self.call("record", module="home", tag="卧室在线")
        self.call("record", module="home", tag="电脑房离线")
        modules = {row["id"]: row for row in self.state()["modules"]}
        self.assertIn("完成 1 次", modules["study"]["summary"])
        self.assertIn("卧室在线", modules["home"]["summary"])
        self.assertIn("电脑房离线", modules["home"]["summary"])
        self.assertIn("未知", self.call("record", module="pet", tag="看不清")["reply"])
        self.assertIn("解除", self.call("record", module="pet", tag="已经补粮")["reply"])

    def test_M5_offline_research_has_age_limit_and_command_isolation(self):
        for source,text in (("手动文档甲","了解本地中文语音"),("手动文档乙","如何离线运行中文识别"),
                            ("手动文档丙","了解本地中文语音")):
            self.call("record", module="info", text=text, source=source)
        hits=self.call("research", query="中文 识别")["matches"]
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0], self.state()["records"][1]["id"])
        self.assertRaises(ValueError, self.call, "research", "companion", query="中文")
        self.advance(31*86400)
        self.assertFalse(self.call("research", query="中文")["matches"])
        self.assertTrue(self.state()["records"])

    def test_M5_virtual_desk_only_same_version(self):
        self.call("record", module="work", tag="桌面演练")
        version=self.state()["virtual"]["version"]
        self.assertRaises(ValueError, self.call, "desk", op="launch", version=version)
        self.assertRaises(ValueError, self.call, "desk", "companion", op="check", step=1, version=version)
        self.call("desk", op="check", step=1, version=version)
        self.assertRaises(ValueError, self.call, "desk", op="check", step=2, version=version)
        self.assertEqual(self.state()["virtual"]["checked"], [1])
        self.assertNotIn("virtual", self.state("companion"))
        self.call("desk", op="close", version=self.state()["virtual"]["version"])
        self.assertFalse(self.state()["virtual"])


if __name__ == "__main__":
    unittest.main()
