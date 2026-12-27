"""Offline Qt integration with a real temp Host, no device, network or sound."""
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QTime
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea
from desktop.observation import DemoPage, HomePage, ScenesPage
from host import Host


@unittest.skipUnless(sys.platform == 'win32', 'Windows DPAPI required for the isolated host')
class TestObservationWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='halo-qt-observe-')
        self.addCleanup(tmp.cleanup)
        self.host = Host(Path(tmp.name), 'http://127.0.0.1:0', demo=True, active=lambda: True,
                         voice=SimpleNamespace(clips={}, name='合成语音', phrase='无声样本'))
        self.addCleanup(self.host.revoke)
        self.pages = []
        self.commands = []
        self.notices = []
        self.viewport = QScrollArea()
        self.viewport.setWidgetResizable(True)
        self.viewport.resize(1000, 830)
        self.addCleanup(self.viewport.close)

    def send(self, path, body=None, method='POST', done=None):
        self.commands.append((path, body))
        h = self.host
        response = h.handle(True, method, '/v1/'+path, h.desktop, body or {}, uuid4().hex, h.epoch)
        for page in self.pages:
            page.refresh(response)
        if done:
            done(response.get('result', {}))

    def act(self, area, action, data=None, done=None):
        self.send('work/'+area, {'action': action, 'data': data}, done=done)

    def notice(self, text):
        self.notices.append(text)

    def go(self, key):
        self.notices.append(key)

    def mount(self, cls):
        page = cls(self)
        page.refresh({})
        self.assertTrue(page.content.isHidden())
        page.refresh(self.host.snapshot('desktop'))
        self.pages.append(page)
        if self.viewport.widget():
            self.viewport.takeWidget()
        self.viewport.setWidget(page)
        self.viewport.show()
        for _ in range(3):
            self.app.processEvents()
        self.assertTrue(page.isVisible())
        self.assertFalse(self.viewport.horizontalScrollBar().maximum())
        self.assertFalse(self.viewport.grab().isNull())
        return page

    def test_morning_one_step_permission_and_receipts(self):
        page = self.mount(DemoPage)
        self.assertFalse(page.speak.isEnabled())
        page.events['alarm'].click()
        self.assertEqual(page.status.text(), '可能已醒')
        page.events['activity'].click()
        self.assertIn('仅显示文字', page.outcome.text())
        self.assertTrue(page.replay.isEnabled())
        page.replay.click()
        self.assertIsNone(self.host.sound.worker)
        self.assertTrue(all(not body['speak'] for _, body in self.commands))
        # Simulate a known saved and ready output in the UI only. No playback request.
        view = self.host.snapshot('desktop')
        view['audio'].update(saved=True, default_profile='open', ready=True, profile='open')
        page.refresh(view)
        page.speak.click()
        self.assertTrue(page.speak.isChecked())
        page.refresh(dict(view, epoch='replacement'))
        self.assertFalse(page.speak.isChecked())
        page.speak.click()
        page.hide()
        self.assertFalse(page.speak.isChecked())
        page.show()
        page.speak.click()
        page.refresh({})
        self.assertFalse(page.speak.isChecked())
        self.assertFalse(page.speak.isEnabled())
        self.assertFalse(page.report.text())

    def test_context_feeds_quiet_expiry_and_time_drafts(self):
        p = self.mount(ScenesPage)
        p.times['late'].setTime(QTime(22, 10))
        p.signals['weather'].click()
        p.signals['calendar'].click()
        self.assertNotIn('无可用日程', p.facts.text())
        p.signals['activity'].click()
        p.signals['interaction'].click()
        self.assertEqual(p.status.text(), '已记录一次')
        self.assertTrue(p.brief.text())
        self.assertEqual(p.times['late'].time(), QTime(22, 10))
        p._save()
        self.assertEqual(p.view['late'], '22:10')
        p.network.click()
        self.assertFalse(p.signals['weather'].isEnabled())
        self.assertIn('无可用日程', p.facts.text())
        scene = p.choices['scene']
        scene.activated.emit(scene.findData('meeting'))
        p._signal('reminder')
        self.assertIn('稍后处理', p.reminder.text())
        p.signals['advance'].click()
        self.assertIn('已过期', p.reminder.text())
        scene.activated.emit(scene.findData('locked'))
        self.assertFalse(p.signals['activity'].isEnabled())
        self.assertIsNone(self.host.sound.worker)

    def test_simulated_default_one_play_stop_and_no_implicit_replay(self):
        page = self.mount(DemoPage)
        self.send('audio/select', dict(device_id='sim-speaker', profile='open', alias='无声音箱'))
        self.send('voice/preview', dict(delay=0))
        deadline = time.monotonic() + 2
        while self.host.sound.tested is None and time.monotonic() < deadline:
            time.sleep(.01)
        self.send('playback/stop', {})
        self.host.sound.worker.join(2)
        self.send('audio/profiles/open', {}, method='PUT')
        self.send('audio/default', dict(profile='open'))
        page.events['alarm'].click()
        page.speak.click()
        self.assertTrue(page.speak.isChecked())
        page.events['activity'].click()
        self.assertTrue(self.commands[-1][1]['speak'])
        self.assertFalse(page.speak.isChecked())
        self.assertTrue(page.stop.isEnabled())
        page.stop.click()
        self.host.sound.worker.join(2)
        page.refresh(self.host.snapshot('desktop'))
        self.assertIn('已停止', page.outcome.text())
        page.replay.click()
        self.assertFalse(self.commands[-1][1]['speak'])
        self.assertIn('仅显示文字', page.outcome.text())

    def test_two_channel_alerts_crop_and_bridge_to_wake(self):
        p = self.mount(HomePage)
        a, b = p.cameras.values()
        for _ in range(3):
            b.samples['low'].click()
        self.assertTrue(b.alert.isVisible())
        self.assertEqual(b.camera['notices'], 1)
        a.faults['offline'].click()
        self.assertEqual(a.camera['status'], '离线')
        self.assertTrue(b.camera['alert'])
        b.samples['full'].click()
        b.samples['full'].click()
        self.assertFalse(b.camera['alert'])
        a.fields['area'][0].setValue(99)
        self.assertFalse(a.save.isEnabled())
        a.revert.click()
        self.assertEqual(a.fields['area'][0].value(), 25)
        a.fields['area'][0].setValue(26)
        b.light.click()
        self.assertEqual(a.fields['area'][0].value(), 26)
        self.assertFalse(a.samples['low'].isEnabled())
        a.save.click()
        self.assertEqual(a.camera['area'][0], 26)
        self.assertFalse(a.camera['refs'])
        a.calibration['day'].click()
        a.calibration['night'].click()
        self.assertEqual(set(a.camera['refs']), {'day', 'night'})
        a.room['bed_exit'].click()
        s = self.mount(ScenesPage)
        s.signals['interaction'].click()
        self.assertEqual(s.status.text(), '已记录一次')
        self.assertIsNone(self.host.sound.worker)

    def test_guard_and_small_layout(self):
        p = self.mount(HomePage)
        self.viewport.resize(560, 730)
        for btn in p.findChildren(QPushButton):
            if btn.isCheckable():
                btn.click()
        for _ in range(4):
            self.app.processEvents()
        self.assertFalse(self.viewport.horizontalScrollBar().maximum())
        p.toggles['guest'].click()
        self.assertFalse(p.content.isVisible())
        self.assertFalse(p.content.isEnabled())
        self.assertTrue(self.host.guest)
        p.toggles['guest'].click()
        self.assertTrue(p.content.isVisible())
        p.toggles['privacy'].click()
        self.assertTrue(self.host.privacy)
        self.assertTrue(p.content.isHidden())
        p.refresh({})
        self.assertFalse(p.guard.isVisible())
        self.assertIsNone(self.host.sound.worker)
