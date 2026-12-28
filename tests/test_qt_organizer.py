"""Native desktop controls against a temporary Host, without web pages or real devices."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLabel, QLineEdit, QPushButton, QScrollArea,
)

from desktop.organizer import LifePage, MemoryPage, PlatformPage
from desktop.theme import QSS
from host import Host


@unittest.skipUnless(sys.platform == "win32", "Windows DPAPI fixture")
class OrganizerTests(unittest.TestCase):
    demo=True
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication(["halo-tests", "-platform", "offscreen"])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-qt-organizer-")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        env = patch.dict(os.environ, LOCALAPPDATA=temp.name)
        env.start()
        self.addCleanup(env.stop)
        self.host = Host(self.folder / "fixture", "http://127.0.0.1:0", demo=True,
                         voice=SimpleNamespace(clips={}, phrase="无声", name="模拟"), active=lambda: True)
        self.addCleanup(self.host.revoke)
        self.messages = []
        self.errors = []
        handler = patch.object(sys, "excepthook", lambda kind, value, trace: self.errors.append(value))
        handler.start()
        self.addCleanup(handler.stop)
        self.window = QScrollArea()
        self.window.setStyleSheet(QSS)
        self.window.resize(520, 730)
        self.window.setWidgetResizable(True)
        self.addCleanup(self.shutdown)

    def shutdown(self):
        self.window.close()
        self.window.deleteLater()
        self.wait()
        self.assertFalse(self.errors)

    def wait(self):
        for _ in range(5):
            self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if self.errors:
            raise self.errors.pop(0)

    def page(self, cls):
        self.current = cls(self)
        self.window.setWidget(self.current)
        self.current.refresh(self.host.snapshot("desktop"))
        self.window.show()
        self.wait()
        self.assertEqual(self.window.horizontalScrollBar().maximum(), 0)
        return self.current

    def notice(self, text):
        self.messages.append(text)

    def act(self, area, action, data=None, done=None):
        def invoke():
            result = self.host.handle(True, "POST", "/v1/work/" + area, self.host.desktop,
                                      dict(action=action, data=data or {}), uuid4().hex, self.host.epoch)
            self.current.refresh(result)
            if done:
                done(result["result"])
        QTimer.singleShot(0, invoke)

    def click(self, text, scope=None):
        self.wait()
        matches = [b for b in (scope or self.current).findChildren(QPushButton)
                   if b.text() == text and b.isVisible() and b.isEnabled()]
        self.assertTrue(matches, text)
        matches[0].click()
        self.wait()

    def combo(self, key, value):
        box = next(w for w in self.current.findChildren(QComboBox) if w.property("fieldKey") == key)
        index = box.findData(value)
        self.assertNotEqual(index, -1)
        box.setCurrentIndex(index)
        self.wait()

    def text(self):
        return " ".join(item.text() for item in self.current.findChildren(QLabel) if item.isVisible())

    def test_narrow_reflow_and_authorization_change(self):
        for cls in (LifePage, MemoryPage, PlatformPage):
            with self.subTest(page=cls.__name__):
                p = self.page(cls)
                for tab in (list(p.tabs) if cls is PlatformPage else [None]):
                    if tab:
                        p.switch(tab)
                    for width in (1024, 375, 520):
                        self.window.resize(width, 710)
                        self.wait()
                        self.wait()
                        self.assertEqual(self.window.horizontalScrollBar().maximum(), 0)
                owner = self.host.snapshot("desktop")
                p.refresh({**owner, "role": "companion"})
                self.wait()
                self.assertIsNone(p.view)
                self.assertTrue(p.hidden_note.isVisible())
                p.refresh(owner)
                self.assertTrue(p.container.isVisible())
                p.refresh({})
                self.wait()
                self.assertIsNone(p.view)

    def test_guest_or_changed_epoch_cancels_sensitive_review(self):
        p = self.page(MemoryPage)
        self.click("导出所选范围")
        self.assertTrue(p.findChild(QDialog).isVisible())
        self.host.stop()
        p.refresh(self.host.snapshot("desktop"))
        self.wait()
        self.assertFalse(p.findChildren(QDialog))
        self.click("导出所选范围")
        self.act("senses", "guest", {"enabled": True})
        self.wait()
        self.assertFalse(p.findChildren(QDialog))
        self.assertFalse((self.folder / "Halo" / "exports").exists())

    def test_14_modules_record_drafts_research_and_guest(self):
        p = self.page(LifePage)
        self.assertEqual(len(p.buttons), 14)
        p.note.setText("测试草稿，未提交")
        self.click("学习")
        self.click("开始练习")
        self.assertIn("decaf", self.text())
        self.click("睡眠")
        self.assertEqual(p.note.text(), "测试草稿，未提交")
        for key in list(p.buttons):
            p.buttons[key].click()
            self.wait()
            p.note.setText("32.50 午餐" if key == "money" else "手记 <img src='x'> " + key)
            if key == "info":
                p.source.setText("参考书")
            self.click({"growth": "本周目标", "agenda": "可移动任务"}.get(key, "保存记录"))
            self.assertFalse(p.note.text())
            self.assertIn("午餐" if key == "money" else key, self.text())
        self.click("信息")
        p.query.setText("参考书")
        self.click("查找资料")
        self.assertIn("本地资料匹配", self.text())
        self.click("暂停此模块")
        self.assertNotIn("参考书", self.text())
        self.click("恢复此模块")
        self.assertIn("参考书", self.text())
        self.click("工作")
        self.click("桌面演练")
        self.click("已确认保存进度")
        self.assertEqual(p.view["virtual"]["checked"], [0])
        self.click("退出演练")
        p.note.setText("不应留下私人草稿")
        self.act("senses", "guest", {"enabled": True})
        self.wait()
        self.assertIsNone(p.view)
        self.assertFalse(p.findChildren(QLineEdit))
        self.assertNotIn("桌面演练", self.text())

    def test_timeline_scope_correction_forget_and_export(self):
        p = self.page(MemoryPage)
        self.act("life", "record", {"text": "仅在临时档案", "module": "journal"})
        self.wait()
        self.click("更正")
        dialog = p.findChild(QDialog)
        dialog.findChild(QLineEdit).setText("更正测试手记")
        self.click("确认更正", dialog)
        self.assertIn("更正测试手记", self.text())
        p.search.setText("更正测试手记")
        self.click("遗忘范围")
        self.click("知道了", p.findChild(QDialog))
        self.assertEqual(len(p.matches), 1)
        self.click("新增遗忘演练样本")
        p.search.setText("在咖啡店练习点单")
        self.assertEqual(len(p.matches), 1)
        self.click("遗忘范围")
        dialog = p.findChild(QDialog)
        dialog.findChild(QLineEdit).setText("遗忘演练样本")
        self.click("确认遗忘", dialog)
        self.assertEqual(len(p.matches), 0)
        self.click("重置")
        self.click("导出所选范围")
        self.click("取消", p.findChild(QDialog))
        self.assertFalse((self.folder / "Halo" / "exports").exists())
        self.click("导出所选范围")
        with patch("storage.unlocked", return_value=True):
            self.click("确认导出", p.findChild(QDialog))
        exported = list((self.folder / "Halo" / "exports").glob("*.json"))
        self.assertEqual(len(exported), 1)
        self.assertEqual(json.loads(exported[0].read_text("utf-8")), p.matches)
        self.click("导出所选范围")
        p.refresh({})
        self.wait()
        self.assertFalse(p.matches)
        self.assertFalse(p.findChildren(QDialog))
        self.assertNotIn("更正测试手记", self.text())

    def test_plugin_skill_budget_and_rollback(self):
        p = self.page(PlatformPage)
        self.click("同意并登记示例")
        self.click("启用示例")
        self.click("运行样例")
        self.assertIn("余量偏少", self.text())
        self.combo("halo.bowl.threshold", 10)
        self.click("保存阈值")
        self.click("运行样例")
        self.assertIn("余量足量", self.text())
        self.click("切换到此版本")
        self.click("回退版本")
        self.click("撤权")
        self.click("移出演练区")
        self.click("保存并演练")
        self.combo("effect", "marker")
        self.click("保存并演练")
        self.click("恢复上一版")
        self.assertEqual(p.view["skills"][0]["effect"], "card")
        self.click("费用与额度")
        self.click("代入示例值")
        self.click("保存试算")
        self.click("试算预留")
        self.assertEqual(p.view["budget"]["reserved_week"], 100)
        self.click("取消预留")
        self.combo("category", "api.voice")
        self.click("试算预留")
        self.click("按预估结算")
        self.assertEqual(p.view["budget"]["spent"]["voice"], 100)
        self.click("暂存分配")
        self.click("模拟进入下个窗口")
        self.click("权限自检")
        self.click("运行核准自检")
        self.assertIn("拒绝 18 次", self.text())
        self.click("更新演练")
        self.click("复现并检查")
        self.click("拒绝")
        self.click("复现并检查")
        self.click("批准演练切换")
        self.combo("candidate", "broken")
        self.click("复现并检查")
        self.click("批准演练切换")
        self.assertEqual(p.view["current"], "1.0.1")
        self.assertEqual(p.view["latest"]["status"], "rolled_back")
        self.click("手动回退到 v1.0.0")
        self.assertEqual(p.view["current"], "1.0.0")
        self.act("senses", "guest", {"enabled": True})
        self.wait()
        self.assertIsNone(p.view)
        self.assertNotIn("英语提醒修复", self.text())
