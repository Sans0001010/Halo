"""Qt Widgets to the real loopback API with synthetic data only."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from uuid import uuid4

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtGui import QFontDatabase
from desktop.connect import Bridge
from desktop.theme import QSS
from desktop.window import MainWindow,PAGES
from host import Server,Host


class DesktopFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        if cls.app.platformName()=="offscreen":
            for f in ("msyh.ttc","msyhbd.ttc","segoeui.ttf","segoeuib.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+f)
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(QSS)

    def wait(self,predicate):
        end=time.monotonic()+6
        while time.monotonic()<end:
            QApplication.processEvents()
            if predicate():return
            time.sleep(.012)
        self.fail("No expected Qt state. "+str(self.errors[-2:]))

    def setUp(self):
        d=tempfile.TemporaryDirectory(prefix="halo-qt-")
        self.addCleanup(d.cleanup)
        self.online=True
        srv=Server(port=0)
        self.host=Host(Path(d.name),srv.origin,demo=True,voice=SimpleNamespace(
            name="模拟音色",phrase="无声测试",clips={}),active=lambda:self.online)
        srv.start(self.host)
        self.addCleanup(self.host.revoke)
        self.addCleanup(srv.end)
        self.api=Bridge(True,port=srv.server_port,token=self.host.desktop)
        self.errors=[]
        self.api.alert.connect(self.errors.append)
        self.w=MainWindow(self.api)
        self.w.show()
        self.addCleanup(self.w.close)
        self.api.start()
        self.wait(lambda: self.api.state and self.w.online_state)

    def test_Qt_native_layout_connect_and_lock(self):
        for width,height in ((1280,850),(948,640)):
            self.w.resize(width,height)
            for key in PAGES:
                if key in ("chat","today"):
                    self.w.nav[key].click()
                else:
                    self.w.nav[key].trigger()
                QTest.qWait(40)
                self.assertEqual(self.w.active,key)
                box=self.w.boxes[key]
                if key=="chat":
                    box=box.history
                self.assertEqual(box.horizontalScrollBar().maximum(),0,(key,width))
        self.w.go("chat")
        page=self.w.pages["chat"]
        page.input.setPlainText("测试草稿")
        self.online=False
        self.api.poll()
        self.wait(lambda:not self.w.online_state)
        self.assertEqual(page.input.toPlainText(),"")
        self.assertFalse(self.api.state)
        self.online=True
        self.api.poll()
        self.wait(lambda:self.w.online_state)

    def test_main_chat_history_search_narrow_and_restore(self):
        w=self.w
        self.assertEqual(w.active,"chat")
        chat=w.pages["chat"]
        self.assertTrue(chat.call.isVisible() and not chat.submit.isVisible())
        chat.input.setPlainText("今天有什么安排？")
        self.assertTrue(chat.submit.isVisible() and not chat.call.isVisible())
        chat.submit.click()
        self.wait(lambda:chat.pending is None and len(chat.thread.turns)==1)
        old=chat.thread
        self.assertIn("交项目",old.turns[0].a)
        w.new_btn.click()
        self.assertFalse(chat.thread.turns)
        w.search_btn.click()
        w.find.setText("交项目")
        self.assertEqual(w.listing.count(),2)
        w.listing.itemAt(0).widget().click()
        self.assertIs(chat.thread,old)
        w.search_btn.click()
        w.resize(436,650)
        QTest.qWait(80)
        self.assertFalse(w.side.isVisible())
        self.assertTrue(chat.frame.isVisible())
        w.menu_btn.click()
        self.assertTrue(w.side.isVisible())
        w.close_panel.click()
        self.assertTrue(w.body.isVisible())
        chat.set_temporary(True)
        chat.send("今天有什么安排？")
        self.wait(lambda:chat.pending is None and bool(chat.temporary_result.text()))
        self.assertEqual(len(chat.thread.turns),1)
        self.assertEqual(len(chat.view["messages"]),1)
        w.new_chat()
        self.assertFalse(chat.temporary_result.text())
        w.go("today")
        w.back.click()
        self.assertEqual(w.active,"chat")

    def test_voice_dialog_demo_verified_shortcut_returns_to_chat(self):
        chat=self.w.pages["chat"]
        chat.speak.click()
        self.wait(lambda:chat.dialog is not None and chat.dialog.phase=="review")
        chat.dialog.action.click()
        self.wait(lambda:chat.dialog is None and chat.thread.turns)
        self.assertIn("交项目",chat.thread.turns[-1].a)
        self.assertIsNone(self.host.listen_ticket)

    def test_Qt_A01_silent_select_gain_stop_save_reconnect(self):
        self.w.go("listen")
        p=self.w.pages["listen"]
        p.confirm.click()
        self.wait(lambda:p.preview.isEnabled())
        p.plus.click()
        self.wait(lambda:self.api.state["audio"]["volume"]==4)
        p.delay.setCurrentIndex(1)
        p.preview.click()
        self.wait(lambda:p.stop.isEnabled())
        p.stop.click()
        self.wait(lambda:self.api.state["audio"]["playback"]["state"]=="stopped")
        p.delay.setCurrentIndex(0)
        p.preview.click()
        self.wait(lambda:self.host.sound.tested)
        self.wait(lambda:not self.api.writing)
        self.w.stop.click()
        self.wait(lambda:self.api.state["audio"]["playback"]["state"]=="stopped")
        p.save.click()
        self.wait(lambda:self.api.state["audio"]["saved"])
        self.assertEqual(self.host.sound.profiles["open"]["volume"],4)

    def test_Qt_A07_real_protocol_companion_and_revoke(self):
        self.w.go("listen")
        p=self.w.pages["listen"]
        p.issue.click()
        self.wait(lambda:self.api.state["pairing"]["code"])
        code=self.api.state["pairing"]["code"]
        h=self.host
        token=h.handle(False,"POST","/v1/pair","",dict(code=code))["token"]
        self.api.poll()
        self.wait(lambda:p.approve.isVisible())
        p.extra.setChecked(True)
        p.approve.click()
        self.wait(lambda:self.api.state["pairing"]["companion"])
        self.w.go("today")
        page=self.w.pages["today"]
        page.task.setText("练习一次")
        page.create_task()
        self.wait(lambda:len(page.view["tasks"])==3)
        task=page.view["tasks"][-1]
        h.handle(False,"POST","/v1/work/life",token,
                 dict(action="task",data=dict(id=task["id"],version=task["version"],state="done")),
                 uuid4().hex,h.epoch)
        self.api.poll()
        self.wait(lambda:not page.view["tasks"][-1]["active"])
        self.w.go("chat")
        page=self.w.pages["chat"]
        page.send("今天第一件事是什么")
        self.wait(lambda:page.view["messages"])
        self.w.privacy.click()
        self.wait(lambda:self.api.state["speech"]["privacy"])
        self.assertFalse(self.host.pair.approved)
        self.assertFalse(page.speak.isEnabled())
        self.w.go("controls")
        self.w.pages["controls"].guest.click()
        self.wait(lambda:self.api.state["speech"]["guest"])
        self.w.go("chat")
        self.assertFalse(page.thread.turns)
        self.assertFalse(page.threads)
