"""Native task controls on an isolated Windows demo host, no device or network."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea
from desktop.today import TodayPage
from host import Host


@unittest.skipUnless(sys.platform == 'win32', 'Desktop fixtures use Windows DPAPI')
class TaskControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='halo-qt-tasks-')
        self.addCleanup(temp.cleanup)
        self.host = Host(Path(temp.name), 'http://127.0.0.1:0', demo=True, active=lambda: True,
                         voice=SimpleNamespace(name='无声演示', phrase='', clips={}))
        self.addCleanup(self.host.revoke)
        self.calls = []
        self.page = TodayPage(self)
        self.addCleanup(self.page.close)
        self.page.resize(618, 520)
        self.page.refresh(self.host.snapshot('desktop'))
        self.page.show()
        self.app.processEvents()

    def act(self, area, action, data, done=None):
        self.calls.append((area, action, data))
        h = self.host
        state = h.handle(True, 'POST', '/v1/work/'+area, h.desktop,
                         {'action': action, 'data': data}, uuid4().hex, h.epoch)
        self.page.refresh(state)
        if done:
            done(state['result'])

    def click(self, name, title):
        self.app.processEvents()
        for b in self.page.rows.findChildren(QPushButton):
            if b.isVisible() and b.accessibleName() == name + '待办 ' + title:
                b.click()
                self.app.processEvents()
                return
        self.fail('没有可操作的任务按钮')

    def test_create_remind_transition_and_filter(self):
        page = self.page
        page.task.setText('整理会议笔记')
        page.remind.setCurrentIndex(page.remind.findData(15))
        page.add.click()
        self.assertEqual(page.task.text(), '')
        self.assertEqual(page.remind.currentData(), 0)
        item = page.view['tasks'][-1]
        self.assertTrue(item['due'])
        self.assertEqual(self.calls[-1], ('life', 'add', {'title': '整理会议笔记', 'minutes': 15}))
        self.click('开始', item['title'])
        self.click('稍后 10 分钟', item['title'])
        self.assertTrue(page.view['tasks'][-1]['due'])
        self.click('完成', item['title'])
        self.assertEqual(page.view['tasks'][-1]['state'], 'done')
        self.assertFalse(any(w.isVisible() and w.text() == item['title'] for w in page.rows.findChildren(QLabel)))
        page.past.click()
        self.app.processEvents()
        self.assertTrue(any(w.isVisible() and w.text() == item['title'] for w in page.rows.findChildren(QLabel)))
        page.quiet.click()
        self.assertTrue(page.view['day_quiet'])
        page.quiet.click()
        self.assertFalse(page.view['day_quiet'])
        self.click('取消', page.view['tasks'][0]['title'])
        self.assertEqual(page.view['tasks'][0]['state'], 'cancel')
        self.assertIsNone(self.host.sound.worker)

    def test_guest_lock_stale_click_and_agenda_pause(self):
        page = self.page
        task = page.view['tasks'][0]
        page.task.setText('未提交的任务')
        page.remind.setCurrentIndex(1)
        page.past.setChecked(True)
        self.act('senses', 'guest', {'enabled': True})
        self.assertTrue(page.guard.isVisible())
        self.assertFalse(page.task.text() or page.past.isChecked() or page.remind.currentData() or page.view)
        self.act('senses', 'guest', {'enabled': False})
        self.act('life', 'pause', {'module': 'agenda', 'paused': True})
        self.assertFalse(page.task.isEnabled())
        self.assertTrue(page.info.isVisible())
        self.act('life', 'pause', {'module': 'agenda', 'paused': False})
        self.assertTrue(page.task.isEnabled())
        self.click('开始', task['title'])
        attempts = len(self.calls)
        page._transition(task['id'], task['version'], 'done')
        self.assertEqual(len(self.calls), attempts)
        page.task.setText('锁屏前的内容')
        page.refresh({})
        self.assertEqual(page.task.text(), '')
        self.assertFalse(page.panel.isVisible())

    def test_repeat_refresh_preserves_draft_and_long_title_wraps(self):
        page = self.page
        page.task.setText('X'*100)
        page.create_task()
        self.app.processEvents()
        page.task.setText('新的输入')
        for _ in range(3):
            page.refresh(self.host.snapshot('desktop'))
        self.assertEqual(page.task.text(), '新的输入')
        self.assertEqual(page.findChild(QScrollArea).horizontalScrollBar().maximum(), 0)
        self.assertEqual(page.view['tasks'][-1]['title'], 'X'*100)
        self.assertNotIn('messages', page.view)
