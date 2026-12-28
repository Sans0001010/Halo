"""Qt settings talking to an isolated host. No real foreground sampling or notification."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from desktop.attention_settings import SettingsPage
from desktop.theme import QSS, layout, scroll
from host import Host
from playback import DemoAudio


@unittest.skipUnless(sys.platform == "win32", "使用 Windows 隔离账户存储")
class SettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() == "offscreen":
            for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "segoeuib.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-qt-attention-")
        self.addCleanup(temp.cleanup)
        self.enterContext(patch("socket.socket", side_effect=AssertionError("禁止联网")))
        self.sample = self.enterContext(patch("attention_windows.sample_context", return_value=dict(kind="normal", idle=3)))
        self.output = self.enterContext(patch("attention_windows._display", side_effect=AssertionError("禁止系统通知")))
        self.host = Host(Path(temp.name)/"profile-test", "http://127.0.0.1:0", active=lambda:True,
                         adapter=DemoAudio(), voice=SimpleNamespace(name="模拟", phrase="", mandarin=True,
                                                                   clips={"preview":b"fake"}))
        self.addCleanup(self.host.revoke)
        self.calls, self.notices, self.errors = [], [], []
        self.enterContext(patch.object(sys, "excepthook", lambda kind, err, tb:self.errors.append(repr(err))))
        self.demo = False
        self.page = SettingsPage(self)
        wrap = QWidget()
        outer = layout(wrap, gap=0)
        outer.setContentsMargins(19,10,19,20)
        outer.addWidget(self.page)
        self.box = scroll(wrap)
        self.addCleanup(self.box.close)
        self.box.setStyleSheet(QSS)
        self.box.resize(760, 670)
        self.box.show()
        self.refresh()

    def tearDown(self):
        self.assertFalse(self.errors)
        self.output.assert_not_called()
        self.assertIsNone(self.host.sound.worker)
        self.assertIsNone(self.host.cloud.running)

    def notice(self, text):
        self.notices.append(text)

    def refresh(self):
        self.state = self.host.snapshot("desktop")
        self.page.refresh(self.state)
        self.app.processEvents()

    def act(self, area, action, data, done):
        self.assertEqual(area, "attention")
        self.calls.append((action, data))
        h = self.host
        state = h.handle(True, "POST", "/v1/work/attention", h.desktop, dict(action=action,data=data),
                         uuid4().hex,h.epoch)
        reply = state.pop("result")
        self.state = state
        self.page.refresh(state)
        done(reply)

    def click(self, widget):
        if widget.window() is self.box:
            self.box.ensureWidgetVisible(widget)
        self.app.processEvents()
        QTest.mouseClick(widget, Qt.LeftButton)
        self.app.processEvents()

    def memory(self, text="我的演练偏好是 <b>安静</b>"):
        self.act("attention","say", {"text":"记住"+text}, lambda result:None)
        self.calls.clear()
        return self.page.memories[0]["id"]

    def test_context_dependencies_and_one_manual_silent_notice(self):
        p, toggles = self.page, self.page.toggles
        self.assertFalse(toggles["voice"].isEnabled() or toggles["checkins"].isEnabled())
        self.assertFalse(p.test_notice.isEnabled())
        self.assertFalse(self.calls)
        self.click(toggles["context"])
        self.assertEqual(self.calls[-1], ("set", {"key":"context","value":True}))
        self.assertTrue(toggles["checkins"].isEnabled())
        self.assertFalse(toggles["voice"].isEnabled())
        self.assertIn("音箱", p.speaker.text())
        s = self.host.sound
        s.select("sim-speaker","模拟音箱","open")
        s.profiles[s.profile] = s.current.copy()
        self.refresh()
        self.click(toggles["voice"])
        self.click(toggles["checkins"])
        self.assertTrue(toggles["voice"].isChecked() and toggles["checkins"].isChecked())
        self.click(toggles["context"])
        self.assertFalse(toggles["voice"].isChecked() or toggles["checkins"].isChecked())
        self.click(toggles["notifications"])
        self.assertIsNone(self.host.attention.testing)
        self.click(p.test_notice)
        self.assertEqual(self.calls[-1], ("test_notice", {}))
        note = self.host.attention.take_notice()
        self.assertTrue(note)
        self.host.attention.notice_result(note["id"], False)
        self.refresh()
        self.assertIn("未确认展示",p.log.text())
        self.click(toggles["enabled"])
        self.assertFalse(p.test_notice.isEnabled())
        self.assertIn("暂停",p.situation.text())

    def test_share_requires_explicit_consent_then_revoke(self):
        p = self.page
        uid = self.memory()
        self.click(p.buttons[uid][0])
        self.assertFalse(self.calls or self.host.attention.shared())
        self.assertEqual(p.review.content.textFormat(), Qt.PlainText)
        self.assertEqual(p.review.content.text(), p.memories[0]["text"])
        p.review.reject()
        self.assertFalse(self.calls)
        self.click(p.buttons[uid][0])
        self.click(p.review.approve)
        self.assertEqual(self.calls, [("share",dict(id=uid,version=1,enabled=True))])
        self.assertEqual(self.host.attention.shared(), [p.memories[0]["text"]])
        self.click(p.buttons[uid][0])
        self.assertEqual(self.calls[-1], ("share",dict(id=uid,version=2,enabled=False)))
        self.assertFalse(self.host.attention.shared())

    def test_forget_exact_synthetic_record_requires_preview_and_confirmation(self):
        p = self.page
        uid = self.memory()
        self.click(p.buttons[uid][1])
        self.assertEqual(self.calls, [("preview", dict(id=uid, version=1))])
        self.assertEqual(p.review.content.text(), p.memories[0]["text"])
        p.review.reject()
        self.assertEqual(len(p.memories), 1)
        self.click(p.buttons[uid][1])
        ticket = p.review.ticket
        self.click(p.review.approve)
        self.assertEqual(self.calls[-1], ("forget",dict(id=uid, version=1, ticket=ticket, confirmed=True)))
        self.assertFalse(p.memories or p.buttons or p.review)

    def test_version_epoch_or_access_changes_cancel_open_review(self):
        p = self.page
        uid = self.memory()
        self.click(p.buttons[uid][0])
        updated = dict(self.state["attention"],memories=[dict(p.memories[0],version=2,text="已更正")])
        p.refresh(dict(self.state, attention=updated))
        self.assertIsNone(p.review)
        self.assertFalse(self.calls)
        self.refresh()
        self.click(p.buttons[uid][1])
        p.refresh(dict(self.state, epoch="different"))
        self.assertIsNone(p.review)
        for restricted in ({}, dict(self.state, role="companion"), dict(self.state, attention={}),
                           dict(self.state, speech={"privacy":True}), dict(self.state, speech={"guest":True})):
            self.refresh()
            self.click(p.buttons[uid][1])
            self.assertTrue(p.review.isVisible())
            p.refresh(restricted)
            self.assertFalse(p.review or p.memories or p.log.text() or p.panel.isVisible())
        self.assertTrue(all(call[0] == "preview" for call in self.calls))

    def test_late_preview_never_reopens_after_hide_and_demo_is_limited(self):
        p = self.page
        uid = self.memory()
        with patch.object(self, "act") as send:
            self.click(p.buttons[uid][1])
            self.assertTrue(p.pending)
            self.box.hide()
            self.box.show()
            send.call_args.kwargs["done"](dict(ticket="stale", reply="过期回执"))
            self.assertIsNone(p.review)
        p.refresh(dict(self.state, demo=True))
        for key in ("voice", "notifications", "context", "checkins"):
            self.assertFalse(p.toggles[key].isEnabled())
        self.assertFalse(p.test_notice.isEnabled() or p.buttons[uid][0].isEnabled())
        self.assertTrue(p.demo_note.isVisible())
        self.assertFalse(self.calls)

    def test_narrow_reflow_and_stable_controls(self):
        p = self.page
        uid = self.memory("演练"*85)
        share = p.buttons[uid][0]
        for width in (410, 980, 410):
            self.box.resize(width, 470)
            for _ in range(4):
                self.refresh()
            self.assertEqual(self.box.horizontalScrollBar().maximum(), 0)
            self.assertIs(share, p.buttons[uid][0])
            self.assertTrue(all(toggle.width() >= 40 for toggle in p.toggles.values()))
