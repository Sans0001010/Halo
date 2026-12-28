"""Native settings with the real local host, simulated hardware and offline fixtures."""
from base64 import b64decode
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QWidget

from desktop.gpt_settings import BILLING, GPTPage
from desktop.theme import QSS, layout, scroll
from gpt_budget import Budget
from host import Host
from playback import DemoAudio
from storage import protect


@unittest.skipUnless(sys.platform == "win32", "使用 Windows 当前用户的 DPAPI")
class GPTSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() == "offscreen":
            for font in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "segoeuib.ttf"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+font)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="halo-qt-settings-")
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch("socket.socket", side_effect=AssertionError("设置不得联网")))
        self.browser = self.enterContext(patch.object(QDesktopServices, "openUrl", return_value=True))
        folder = Path(tmp.name)/"local"/"profile-primary"
        self.now = datetime(2026, 12, 28, 12)
        self.host = Host(folder, "http://127.0.0.1:0", active=lambda:True, adapter=DemoAudio(),
                         voice=SimpleNamespace(name="无声测试", phrase="", clips={}))
        self.addCleanup(self.host.revoke)
        self.host.cloud.budget = Budget(folder, clock=lambda:self.now)
        self.fake = "sk-proj-FAKE_offline_test"
        self.errors, self.calls, self.routes, self.notices = [], [], [], []
        self.enterContext(patch.object(sys, "excepthook", lambda kind, err, tb:self.errors.append(repr(err))))
        self.demo = False
        self.page = GPTPage(self)
        wrapper = QWidget()
        l = layout(wrapper, gap=0)
        l.setContentsMargins(19, 10, 19, 20)
        l.addWidget(self.page)
        self.box = scroll(wrapper)
        self.addCleanup(self.box.close)
        self.box.setStyleSheet(QSS)
        self.box.resize(810, 700)
        self.box.show()
        self.refresh()

    def tearDown(self):
        self.assertFalse(self.errors)
        self.assertIsNone(self.host.cloud.running)
        self.assertIsNone(self.host.sound.worker)

    def go(self, key):
        self.routes.append(key)

    def notice(self, text):
        self.notices.append(text)

    def refresh(self):
        self.state = self.host.snapshot("desktop")
        self.page.refresh(self.state)
        self.app.processEvents()

    def act(self, area, action, data, done):
        self.assertEqual(area, "gpt")
        self.assertIn(action, ("save_key", "confirm", "close","use_provider"))
        self.calls.append((action, data))
        h = self.host
        state = h.handle(True, "POST", "/v1/work/gpt", h.desktop, {"action":action, "data":data},
                         uuid4().hex, h.epoch)
        result = state.pop("result")
        self.state = state
        self.page.refresh(state)
        done(result)

    def click(self, widget):
        self.box.ensureWidgetVisible(widget)
        self.app.processEvents()
        QTest.mouseClick(widget, Qt.LeftButton, pos=QPoint(12, widget.height()//2))
        self.app.processEvents()

    def save(self):
        self.page.key.setText(self.fake)
        self.click(self.page.save)
        self.assertTrue(self.state["gpt"]["has_key"])
        if not self.page.details.isChecked():
            self.page.details.click()

    def test_provider_control_does_not_require_a_balance(self):
        p=self.page
        self.assertFalse(p.amount.isVisible())
        p.key.setText(self.fake)
        self.click(p.save)
        self.click(p.provider)
        self.assertTrue(self.state["gpt"]["provider"])
        self.assertTrue(self.state["gpt"]["text_ready"])
        self.assertFalse(p.amount.isVisible() or p.balance_line.isVisible())
        self.assertEqual(self.routes,["chat"])

    def test_sealed_save_explicit_dollar_balance_and_switch_back(self):
        p = self.page
        self.assertEqual(p.key.echoMode(), QLineEdit.Password)
        self.assertFalse(p.amount.text() or p.confirmed.isChecked() or p.enable.isEnabled())
        self.save()
        self.assertEqual(self.calls[0][0], "save_key")
        self.assertEqual(set(self.calls[0][1]), {"sealed"})
        self.assertEqual(protect(b64decode(self.calls[0][1]["sealed"]), read=True).decode(), self.fake)
        self.assertNotIn(self.fake, str([self.calls,self.notices,self.state]))
        self.assertFalse(p.key.text() or p.key.isUndoAvailable())
        self.assertFalse(self.state["gpt"]["enabled"])
        self.assertIsNone(self.state["gpt"]["balance"])
        p.amount.setText("1.230001")
        self.assertFalse(p.enable.isEnabled())
        self.click(p.confirmed)
        self.refresh()
        self.assertTrue(p.enable.isEnabled())
        p.amount.setText("1.230002")
        self.assertFalse(p.confirmed.isChecked() or p.enable.isEnabled())
        self.click(p.confirmed)
        self.click(p.enable)
        self.assertEqual(self.calls[-1], ("confirm", {"balance":1_230_002, "confirmed":True}))
        self.assertEqual(self.routes, ["chat"])
        self.assertIn("$1.230002", p.balance_line.text())
        self.assertFalse(p.amount.text() or p.confirmed.isChecked())
        self.click(p.local)
        self.assertEqual(self.calls[-1], ("close", {}))
        self.assertFalse(self.state["gpt"]["enabled"])
        self.assertTrue(self.state["gpt"]["has_key"])
        self.assertIsNone(self.state["gpt"]["balance"])
        self.browser.assert_not_called()

    def test_zero_cent_expiry_and_malformed_amounts(self):
        self.save()
        p = self.page
        for value in ("", "1e-2", "1.0000001", "-0.01", " 0.1", ".01", "0,01", "NaN", "１.００"):
            p.amount.setText(value)
            self.assertFalse(p.confirmed.isEnabled() or p.enable.isEnabled())
        for value, expected in (("0", 0), ("0.01", 10_000)):
            p.amount.setText(value)
            self.click(p.confirmed)
            self.click(p.enable)
            self.assertEqual(self.calls[-1][1]["balance"], expected)
            self.assertEqual(self.state["gpt"]["balance"], expected)
            self.assertFalse(self.state["gpt"]["ready"])
            self.assertIn("暂停", p.status.text())
            self.assertFalse(self.routes)
        self.now += timedelta(minutes=10)
        self.refresh()
        self.assertIsNone(self.state["gpt"]["balance"])
        self.assertIn("未核对", p.balance_line.text())

    def test_replacement_requires_separate_confirmation_and_errors_are_private(self):
        self.save()
        p = self.page
        p.amount.setText("0.10")
        self.click(p.confirmed)
        p.key.setText("sk-FAKE_new")
        self.assertFalse(p.amount.text() or p.confirmed.isChecked() or p.save.isEnabled())
        self.click(p.replace)
        self.assertTrue(p.save.isEnabled())
        p.key.setText("sk-FAKE_edited")
        self.assertFalse(p.replace.isChecked() or p.save.isEnabled())
        self.click(p.replace)
        with patch("desktop.gpt_settings.protect", side_effect=OSError(self.fake)):
            self.click(p.save)
        self.assertFalse(p.key.text())
        self.assertNotIn(self.fake, str(self.notices))
        self.assertEqual(len(self.calls), 1)
        p.key.setText("sk-非 ASCII")
        self.click(p.replace)
        self.click(p.save)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(p.key.text())

    def test_disconnected_private_demo_and_hidden_clear_every_input(self):
        self.save()
        p = self.page
        for restricted in ({}, dict(self.state, role="companion"), dict(self.state, demo=True),
                           dict(self.state, speech={"privacy":True}), dict(self.state, speech={"guest":True}),
                           dict(self.state, gpt={})):
            self.refresh()
            p.amount.setText("12.34")
            self.click(p.confirmed)
            p.refresh(restricted)
            self.assertFalse(p.panel.isVisible() or p.view or p.amount.text() or p.confirmed.isChecked())
            self.refresh()
            p.key.setText(self.fake)
            p.refresh(restricted)
            self.assertFalse(p.key.text() or p.key.isUndoAvailable() or p.amount.isUndoAvailable())
            self.assertFalse(p.billing.isEnabled() or p.save.isEnabled() or p.enable.isEnabled())
        self.refresh()
        p.key.setText(self.fake)
        self.box.hide()
        self.assertFalse(p.key.text())
        self.box.show()
        p.amount.setText("12.34")
        self.click(p.confirmed)
        self.box.hide()
        self.assertFalse(p.amount.text() or p.confirmed.isChecked())
        self.browser.assert_not_called()
        self.assertEqual(len(self.calls), 1)

    def test_click_only_official_link_and_compact_layout(self):
        p = self.page
        self.save()
        self.refresh()
        self.browser.assert_not_called()
        self.click(p.billing)
        self.browser.assert_called_once()
        self.assertEqual(self.browser.call_args.args[0].toString(), BILLING)
        self.assertEqual(BILLING, "https://platform.openai.com/settings/organization/billing/credit-grants")
        terms = " ".join(w.text() for w in p.panel.findChildren(QLabel))
        for term in ("$75", "$150", "10 分钟", "$0.03", "$0.05", "最近最多 3 轮", "上一轮回复"):
            self.assertIn(term, terms)
        for width in (410, 880, 410):
            self.box.resize(width, 460)
            for _ in range(4):
                self.app.processEvents()
            self.assertEqual(self.box.horizontalScrollBar().maximum(), 0)
            self.assertGreaterEqual(p.confirmed.width(), p.confirmed.sizeHint().width())
