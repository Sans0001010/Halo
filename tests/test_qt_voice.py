"""Qt foreground input lifecycle. A fake source is installed before every dialog."""
import os
import struct
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from desktop.voice_input import VoiceInput, _pcm16


class VoiceDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.state = {'speech': {'available': True, 'active': False, 'privacy': False,
                                 'guest': False}, 'demo': False, 'epoch': '1'}
        self.calls = []
        self.notice = Mock()
        fake = patch.object(VoiceInput, '_open_source', side_effect=self._fake_source)
        self.open_source = fake.start()
        self.addCleanup(fake.stop)
        # No hardware enumeration, imports of Qt Multimedia, or audio output.
        self.source = Mock()
        self.dialog = VoiceInput(self, None)
        self.addCleanup(self.dialog.close)

    def _fake_source(self):
        d = self.dialog
        d.phase = 'listening'
        d.source = self.source
        d.format = (16000, 1, 'Int16')
        d.limit = 256000
        d.elapsed.start()
        d.action.setEnabled(True)

    def act(self, area, action, data, done=None):
        self.calls.append((area, action, data))
        if area == 'speech':
            self.grant = done
        else:
            done({})

    def send(self, path, data, done=None):
        self.calls.append((path, data))
        self.state['epoch'] += 's'
        self.state['speech']['active'] = False
        self.dialog.refresh(self.state)
        if done:
            done({})

    def recognize(self, pcm, ticket, done):
        self.calls.append(('recognize', ticket, len(pcm)))
        self.transcript = done
        self.state['speech']['active'] = False

    def _arm(self):
        d = self.dialog
        d.open()
        self.app.processEvents()
        self.open_source.assert_not_called()
        d.action.click()
        self.assertEqual(self.calls, [('speech', 'arm', {})])
        self.open_source.assert_not_called()
        self.state['epoch'] = '2'
        self.state['speech']['active'] = True
        d.refresh(self.state)
        with patch.object(d, 'isActiveWindow', return_value=True), \
                patch.object(QApplication, 'applicationState', return_value=Qt.ApplicationActive):
            self.grant({'ticket': 'test-only'})

    def test_demo_and_missing_model_do_not_request_audio(self):
        d = self.dialog
        self.state['demo'] = True
        d.open()
        self.assertEqual(d.phase, 'review')
        self.assertFalse(self.calls)
        d.entry.setText('今天别催')
        d.action.click()
        self.assertEqual(self.calls, [('life', 'voice', {'text': '今天别催'})])
        self.assertFalse(d.isVisible())
        self.state['demo'] = False
        self.state['speech']['available'] = False
        d.open()
        self.assertEqual(d.phase, 'review')
        self.assertEqual(d.entry.text(), '')
        self.open_source.assert_not_called()

    def test_grant_record_stop_review_and_explicit_submit(self):
        self._arm()
        d = self.dialog
        d.raw.extend(b'\x01\x00'*16000)
        d.action.click()
        self.source.stop.assert_called_once()
        self.assertEqual(self.calls[-1], ('recognize', 'test-only', 32000))
        self.assertEqual(d.raw, b'')
        self.transcript({'text': '售后'})
        self.assertEqual(d.entry.text(), '售后')
        self.assertEqual(len(self.calls), 2)
        d.entry.setText('稍后')
        d.action.click()
        self.assertEqual(self.calls[-1], ('life', 'voice', {'text': '稍后'}))
        self.assertEqual(d.entry.text(), '')

    def test_one_cancel_and_no_late_grant_or_late_transcript(self):
        d = self.dialog
        d.open()
        d.action.click()
        d.reject()
        d.reject()
        self.grant({'ticket': 'old'})
        self.open_source.assert_not_called()
        self.assertEqual(self.calls.count(('playback/stop', {})), 1)
        self.calls.clear()
        self._arm()
        d.raw.extend(b'\0'*16000)
        d.action.click()
        d._application_changed(Qt.ApplicationInactive)
        self.transcript({'text': '完成'})
        self.assertFalse(d.isVisible())
        self.assertFalse(d.entry.text())
        self.assertNotIn(('life', 'voice', {'text': '完成'}), self.calls)

    def test_revocation_privacy_and_offline_release(self):
        for state in ({}, {'epoch': '2', 'speech': {'active': False}},
                      {'epoch': '2', 'speech': {'active': True, 'privacy': True}},
                      {'epoch': '2', 'speech': {'active': True, 'guest': True}}):
            self.calls.clear()
            self.source.reset_mock()
            self.open_source.reset_mock()
            self._arm()
            self.dialog.refresh(state)
            self.source.stop.assert_called_once()
            self.assertFalse(self.dialog.isVisible())
            self.assertEqual(len(self.calls), 1)

    def test_missing_device_revokes_ticket_and_offers_text(self):
        self.open_source.side_effect = ValueError('no-device')
        self._arm()
        self.assertEqual(self.calls[-1], ('playback/stop', {}))
        self.assertEqual(self.dialog.phase, 'review')
        self.assertIn('改用文字', self.dialog.hint.text())

    def test_eight_second_cutoff_and_conversion(self):
        self._arm()
        d = self.dialog
        d.stream = Mock()
        d.stream.read.side_effect = lambda count: bytes(count)
        d._read()
        self.source.stop.assert_called_once()
        self.assertEqual(self.calls[-1], ('recognize', 'test-only', 256000))
        block = struct.pack('<ff', .75, .25) * 48000
        mono = _pcm16(block, 48000, 2, 'Float')
        self.assertEqual(len(mono), 32000)
        self.assertEqual(struct.unpack('<h', mono[:2])[0], 16383)

    def test_interrupted_stream_drops_buffer(self):
        self._arm()
        d = self.dialog
        d.raw.extend(bytes(32000))
        d.stream = Mock()
        d.stream.read.side_effect = RuntimeError('simulated disconnect')
        d._read()
        self.assertEqual(d.raw, b'')
        self.assertEqual(d.phase, 'review')
        self.assertEqual(self.calls[-1], ('playback/stop', {}))
        self.source.stop.assert_called_once()
        self.assertFalse(any(call[0] == 'recognize' for call in self.calls))
