"""No personal data. Real Qt messages, Win32 DPAPI, local HTTP and a wall-clock host."""
import os
from datetime import datetime
from pathlib import Path
import threading
import time
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from desktop.connect import Bridge
from desktop.window import MainWindow
from desktop.theme import QSS
from host import Host, Server
from house import watch
from playback import DemoAudio


class ProactiveFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)
        if cls.app.platformName()=="offscreen":
            for font in ("msyh.ttc","msyhbd.ttc","segoeui.ttf","segoeuib.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+font)

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory(prefix="halo-conversation-delivery-"))
        self.server = Server(port=0)
        self.h = Host(Path(root), self.server.origin, active=lambda:True, adapter=DemoAudio(),
                      voice=SimpleNamespace(name="无声",phrase="测试",clips={}))
        self.notices=[]
        self.server.start(self.h)
        self.addCleanup(self.h.revoke)
        self.addCleanup(self.server.end)
        self.enterContext(patch("gpt_text.http.client.HTTPSConnection",side_effect=AssertionError("offline")))
        self.enterContext(patch("attention_windows._notice_api",side_effect=AssertionError("offline")))
        self.enterContext(patch("attention_windows.sample_context",return_value={"kind":"normal","idle":10}))
        self.open()

    def open(self):
        self.api=Bridge(False,port=self.server.server_port,token=self.h.desktop)
        self.api.alert.connect(self.notices.append)
        self.w=MainWindow(self.api)
        self.addCleanup(self.w.close)
        self.w.show()
        self.w.activateWindow()
        self.api.start()
        self.wait(lambda:self.w.online_state)
        self.page=self.w.pages["chat"]

    def wait(self, ok, timeout=5):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            self.app.processEvents()
            if not self.api.writing and ok():return
            time.sleep(.012)
        self.fail("No expected state. "+str(self.notices[-2:]))

    def enter(self, q):
        self.page.input.setPlainText(q)
        QTest.keyClick(self.page.input,Qt.Key_Return)
        self.wait(lambda:self.page.pending is None)
        self.assertEqual(self.page.thread.turns[-1].q,q)
        self.assertFalse(self.page.thread.turns[-1].error)
        return self.page.thread.turns[-1]

    def click(self, text):
        self.wait(lambda:any(b.isVisible() and b.text()==text for b in self.page.feed.findChildren(QPushButton)))
        for b in self.page.feed.findChildren(QPushButton):
            if b.isVisible() and b.text()==text:
                b.click()
                return
        self.fail("Button missing: "+text)

    def test_window_closed_during_real_time_due_then_reopen_complete(self):
        worker=threading.Thread(target=watch,args=(self.h,),daemon=True)
        worker.start()
        self.addCleanup(worker.join,2)
        self.addCleanup(self.h.closing.set)
        self.enter("2秒后提醒我喝水")
        self.assertFalse(self.page.inbox)
        self.w.close()
        self.assertTrue(self.api.closed)
        self.wait(lambda:len(self.h.attention.view()["inbox"])==1)
        row=self.h.attention.view()["inbox"][0]
        self.assertFalse(row["seen"])
        self.assertEqual(self.h.life.view("desktop")["tasks"][-1]["attempts"],0)
        self.open()
        self.wait(lambda:bool(self.page.inbox))
        self.assertEqual(self.page.thread.turns[-1].action["id"],row["id"])
        self.assertIn("喝水",self.page.thread.turns[-1].a)
        # The offscreen plugin does not have a Windows foreground window.
        # Simulate only OS focus, leaving visibility, IPC and delivery real.
        if self.app.platformName()=="offscreen":
            self.enterContext(patch.object(self.w, "isActiveWindow", return_value=True))
        self.wait(lambda:self.h.attention.view()["inbox"][0]["seen"])
        self.click("完成")
        self.wait(lambda:not self.page.inbox)
        t=self.h.life.view("desktop")["tasks"][0]
        self.assertEqual(t["state"],"done")
        self.assertFalse(t["due"])
        self.assertIsNone(self.h.sound.worker)

    def test_plain_text_time_clarification_and_active_task(self):
        now=datetime(2027,1,2,11,30).timestamp()
        self.h.life.clock=lambda:now
        self.enter("提醒我喝水")
        self.assertTrue(self.page.thread.question)
        self.assertEqual(self.page.view["tasks"],[])
        self.enter("半小时后")
        self.assertFalse(self.page.thread.question)
        self.assertIn("12:00",self.page.view["tasks"][-1]["due"])
        self.enter("明天三点提醒我拿快递")
        self.assertTrue(self.page.thread.question)
        self.enter("下午")
        self.assertIn("2027-01-03T15:00",self.page.view["tasks"][-1]["due"])
        self.enter("提醒我10分钟后散步")
        self.assertIn("11:40",self.page.view["tasks"][-1]["due"])
        self.enter("十分钟后再叫我")
        self.assertEqual(self.page.view["tasks"][-1]["state"],"later")
        self.enter("完成")
        self.assertEqual(self.page.view["tasks"][-1]["state"],"done")

    def test_missing_item_keeps_the_original_time_without_an_active_task(self):
        now=datetime(2027,1,2,11,30).timestamp()
        self.h.life.clock=lambda:now
        self.enter("20分钟后提醒我")
        self.assertTrue(self.page.thread.question)
        now+=60
        self.enter("取快递")
        self.assertIn("11:50",self.page.view["tasks"][-1]["due"])
        self.enter("明早八点提醒我")
        self.assertTrue(self.page.thread.question)
        self.enter("买牛奶")
        self.assertEqual(self.page.view["tasks"][-1]["title"],"买牛奶")
        self.assertIn("2027-01-03T08:00",self.page.view["tasks"][-1]["due"])

    def test_quiet_wins_over_open_time_clarification(self):
        self.enter("提醒我练英语")
        self.assertTrue(self.page.thread.question)
        self.enter("今天别催")
        self.assertFalse(self.page.thread.question)
        self.assertTrue(self.h.life.view("desktop")["day_quiet"])
        self.assertFalse(self.page.view["tasks"])

    def test_local_memory_and_conditional_english_skip(self):
        self.enter("记住我喜欢早上练英语")
        result=self.enter("记住了什么")
        self.assertIn("早上练英语",result.a)
        self.assertEqual(len(self.api.state["attention"]["memories"]),1)
        now=datetime(2027,1,2,21,59).timestamp()
        self.h.life.clock=lambda:now
        self.enter("今天晚上十点之前如果我还没练英语，提醒我一下")
        self.h.life.act("record",dict(module="study",text="英语",tag="练习完成"),"desktop")
        now+=61
        self.h.attention.tick()
        self.assertFalse(self.h.attention.view()["inbox"])
        self.assertEqual(self.h.life.view("desktop")["tasks"][-1]["state"],"done")

    def test_gpt_proposal_click_only_once_and_context_local(self):
        self.h.cloud.budget._clock=lambda:datetime(2026,12,28,15,0)
        self.h.cloud.budget.save_key("sk-FAKE-dummy-for-test")
        self.h.cloud.budget.confirm(1_000_000,confirmed=True)
        self.api.poll()
        self.wait(lambda:self.page.using_gpt)
        tool={"name":"create_reminder","args":{"title":"散步","when":"半小时后"}}
        with patch("gpt_text.TextTurn.run",return_value=dict(tool=tool,text="建议",cost_micros=300)) as call:
            turn=self.enter("帮我安排半小时后散步")
            self.assertEqual(turn.mode,"proposal")
            self.assertFalse(self.page.view["tasks"])
            self.click("确认")
            self.wait(lambda:turn.mode=="tool")
            self.assertEqual(self.page.view["tasks"][-1]["title"],"散步")
            self.assertTrue(self.page.view["tasks"][-1]["due"])
            self.assertEqual(self.page.thread.context(True),[])
            call.assert_called_once()

    def test_proactive_card_later_and_today_quiet(self):
        now=datetime(2027,1,2,11,30).timestamp()
        self.h.life.clock=lambda:now
        self.enter("10分钟后提醒我休息")
        now+=601
        self.h.attention.tick()
        self.api.poll()
        self.wait(lambda:bool(self.page.inbox))
        self.click("稍后 10 分钟")
        self.wait(lambda:not self.page.inbox)
        now+=601
        self.h.attention.tick()
        self.api.poll()
        self.wait(lambda:bool(self.page.inbox))
        self.click("今天别催")
        self.wait(lambda:not self.page.inbox)
        self.assertTrue(self.h.life.view("desktop")["day_quiet"])
        self.assertFalse(self.h.life.view("desktop")["tasks"][-1]["due"])
