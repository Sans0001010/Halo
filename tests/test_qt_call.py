"""No devices. Feed short synthetic PCM to a mock stream, drive Bridge callbacks manually."""
import os
import struct
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from desktop.voice_call import VoiceCall, _Utterance


_VOICED = struct.pack('<hh', 1400, -1400) * 3200
_QUIET = bytes(640 * 38)


class VoiceCallHarness:
    """Shared in-memory Bridge and fake microphone for the two voice providers."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.state = dict(role='desktop', device_id='simulated-speaker', demo=False, epoch=1,
                          speech=dict(active=False, available=True, ready=True, call_supported=True),
                          writer=dict(available=True, generation=101, busy=False, supports_context=True),
                          audio=dict(saved=True, volume=12, ready=True, playback={}))
        self.notice = Mock()
        self.go = Mock()
        self.calls = []
        self.exchanges = []
        self.finished = Mock()
        patcher = patch.object(VoiceCall, '_open_source', side_effect=self._source)
        self.open_source = patcher.start()
        self.addCleanup(patcher.stop)
        self.dialog = d = VoiceCall(self)
        d.exchanged.connect(lambda q, a: self.exchanges.append((q, a)))
        d.finished.connect(self.finished)
        d._foreground = Mock(return_value=True)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.close)

    def _source(self):
        d = self.dialog
        d.source = self.source = Mock()
        d.stream = Mock()
        d.clip = _Utterance((16000, 1, 'Int16'))
        d._stage('listening', '正在听', action='说完了', enabled=False)

    def act(self, area, action, data, done=None):
        self.calls.append((area, action, data))
        if (area, action) == ('speech', 'arm'):
            self.grant = done
            return
        if (area, action) == ('writer', 'ask'):
            writer = self.state['writer']
            writer.update(busy=True, answer='', generation=writer['generation'] + 1)
        elif (area, action) == ('speech', 'answer'):
            self.state['audio']['playback'] = dict(id='sim', state='playing')
        else:
            self.fail('Unexpected route')
        self.dialog.refresh(self.state)
        done({})

    def send(self, path, data, done=None):
        self.calls.append((path, data))
        self.assertEqual(path, 'playback/stop')
        self.state['epoch'] += 1
        self.state['writer']['generation'] += 1
        self.state['writer']['busy'] = False
        self.state['speech']['active'] = False
        self.dialog.refresh(self.state)
        if done:
            done({})

    def recognize(self, pcm, ticket, done):
        self.calls.append(('recognize', ticket, len(pcm)))
        self.state['speech']['active'] = False
        self.transcript = done

    def _begin(self):
        d = self.dialog
        d.open()
        self.assertEqual(d.phase, 'consent')
        self.assertFalse(self.calls)
        d.action.click()
        self._advance()
        self.assertEqual(self.calls, [('speech', 'arm', {})])
        self.open_source.assert_not_called()
        return d

    def _arm(self):
        self.state['epoch'] += 1
        self.state['speech']['active'] = True
        self.dialog.refresh(self.state)
        self.grant({'ticket': 'simulated'})
        self.assertEqual(self.dialog.phase, 'listening')

    def _advance(self):
        self.dialog.since -= 2.2
        self.dialog._tick()

    def _speak(self):
        d = self.dialog
        d.stream.read.return_value = _VOICED + _QUIET
        d._read()
        self.source.stop.assert_called_once()
        self.assertIsNone(d.clip)
        self.assertEqual(d.phase, 'recognizing')

    def _answer(self, text):
        self.state['writer'].update(busy=False, answer=text)
        self.dialog.refresh(self.state)


class VoiceCallTests(VoiceCallHarness, unittest.TestCase):
    def test_demo_two_turns_with_context_no_speech_io(self):
        self.state['demo'] = True
        self.state['speech'].update(ready=False, available=False)
        self.state['audio'].update(saved=False)
        d = self.dialog
        d.context = [dict(q='other', a='private')]
        d.open()
        self.assertIn('无声演示', d.note.text())
        for i in range(2):
            self._advance()
            self.assertEqual(d.phase, 'demo_input')
            self._advance()
            self.assertEqual(d.phase, 'thinking')
            self.assertEqual(self.calls[i][:2], ('writer', 'ask'))
            if i:
                q, a = self.exchanges[0]
                self.assertEqual(self.calls[i][2]['context'], [dict(q=q, a=a)])
            else:
                self.assertNotIn('context', self.calls[i][2])
            self._answer('第%d轮回答。' % (i+1))
            self.assertEqual(d.phase, 'demo_read')
        self._advance()
        self.assertEqual(len(self.exchanges), 2)
        self.assertFalse(d.context)
        self.open_source.assert_not_called()
        self.assertEqual(self.calls[2:], [('playback/stop', {})])
        self.finished.assert_called_once()

    def test_consent_arm_quiet_recognize_play_wait_rearm_then_stop(self):
        d = self._begin()
        self._arm()
        self._speak()
        self.assertEqual(self.calls[-1], ('recognize', 'simulated', len(_VOICED + _QUIET)))
        self.transcript({'text': '请设置提醒'})
        self.assertEqual(self.calls[-1], ('writer', 'ask', {'text': '请设置提醒'}))
        self._answer('通话中只提供问答。')
        self.assertEqual(self.calls[-1], ('speech', 'answer', {'generation': 102}))
        self.assertEqual(self.exchanges, [('请设置提醒', '通话中只提供问答。')])
        self._advance()
        d.refresh(self.state)
        self.assertEqual(d.phase, 'speaking')
        self.open_source.assert_called_once()
        self.state['audio']['playback']['state'] = 'completed'
        d.refresh(self.state)
        self._advance()
        self.assertEqual(self.calls[-1], ('speech', 'arm', {}))
        self._arm()
        self._speak()
        self.transcript({'text': '结束通话。'})
        self.assertEqual(self.calls[-1], ('playback/stop', {}))
        self.assertEqual(len(self.calls), 7)
        self.finished.assert_called_once()

    def test_setup_and_cancel_do_not_grant(self):
        self.state['audio']['saved'] = False
        d = self.dialog
        d.open()
        self.assertEqual(d.phase, 'setup')
        d.action.click()
        self.go.assert_called_once_with('listen')
        self.state['audio']['saved'] = True
        d.open()
        d.hang.click()
        self.assertFalse(self.calls)
        self.open_source.assert_not_called()

    def test_captions_granted_separately_rearm_with_no_speaker_even_if_restored(self):
        self.state['audio'].update(ready=False, saved=False)
        self.state['speech']['ready'] = False
        d = self.dialog
        previous = dict(q='有什么建议', a='可以稍作休息。')
        d.context = [previous]
        d.open()
        self.assertEqual(d.phase, 'setup')
        self.assertTrue(d.captions.isVisible())
        d.captions.click()
        self.assertEqual(d.phase, 'consent')
        self.assertIn('接续当前对话', d.note.text())
        self.assertIn('不会外放', d.subtitle.text())
        self.assertFalse(self.calls)
        self.open_source.assert_not_called()
        d.action.click()
        self._advance()
        self._arm()
        self._speak()
        self.transcript({'text': '还有呢？'})
        self.assertEqual(self.calls[-1], ('writer', 'ask', {'text': '还有呢？', 'context': [previous]}))
        self.state['audio'].update(ready=True, saved=True)
        self.state['speech']['ready'] = True
        self._answer('也可以喝点水。')
        self.assertEqual(d.phase, 'caption_read')
        self.assertEqual(d.subtitle.text(), '也可以喝点水。')
        self.assertEqual(len(self.calls), 3)
        d.since -= 16
        d._tick()
        self.assertEqual(self.calls[-1], ('speech', 'arm', {}))
        self._arm()
        d.hang.click()
        d.reject()
        self.finished.assert_called_once()
        self.assertEqual(self.calls[4:], [('playback/stop', {})])
        self.source.stop.assert_called_once()

    def test_no_captions_grant_without_recognition_or_call_support(self):
        self.state['audio']['ready'] = False
        for key in ('available', 'call_supported'):
            self.state['speech'][key] = False
            self.dialog.open()
            self.assertFalse(self.dialog.captions.isVisible())
            self.dialog.hang.click()
            self.state['speech'][key] = True
        self.assertFalse(self.calls)
        self.open_source.assert_not_called()

    def test_hang_up_before_grant_and_after_interrupt(self):
        d = self._begin()
        d.hang.click()
        d.reject()
        self.finished.assert_called_once()
        self.grant({'ticket': 'stale'})
        self.open_source.assert_not_called()
        self.assertEqual(self.calls[1:], [('playback/stop', {})])
        self.calls.clear()
        self._begin()
        self._arm()
        self._speak()
        d.action.click()
        self.assertEqual(d.phase, 'pause')
        self.transcript({'text': '迟到的回执'})
        self.assertEqual(self.calls[-1], ('playback/stop', {}))
        self._advance()
        self._arm()
        d.hang.click()
        self.source.stop.assert_called_once()
        self.assertNotIn('writer', [c[0] for c in self.calls])

    def test_silence_eight_second_cap_and_voice_detection(self):
        clip = _Utterance((16000, 1, 'Int16'))
        self.assertFalse(clip.feed(_VOICED[:640] + _QUIET))
        self.assertFalse(clip.pcm())
        self.assertFalse(clip.feed(_VOICED + _QUIET[:-1]))
        self.assertTrue(clip.feed(bytes(1)))
        self.assertGreater(len(clip.pcm()), len(_VOICED))
        clip = _Utterance((16000, 1, 'Int16'))
        self.assertTrue(clip.feed(_VOICED * 21))
        self.assertEqual(len(clip.pcm()), 256000)
        d = self._begin()
        self._arm()
        d.stream.read.return_value = bytes(256000)
        d._read()
        self.source.stop.assert_called_once()
        self.assertEqual(self.calls[1:], [('playback/stop', {})])

    def test_privacy_background_disconnect_timeout_change_release_once(self):
        d = self.dialog
        for reason in ('guest', 'privacy', 'offline', 'background', 'timeout', 'output', 'grant'):
            with self.subTest(reason=reason):
                self.calls.clear()
                self.open_source.reset_mock()
                self.state['speech'].update(guest=False, privacy=False)
                self._begin()
                self._arm()
                raw = d.clip.raw
                raw.extend(_VOICED)
                if reason in ('guest', 'privacy'):
                    self.state['speech'][reason] = True
                    d.refresh(self.state)
                elif reason == 'background':
                    d._application(Qt.ApplicationInactive)
                elif reason == 'timeout':
                    d.started -= 301
                    d._tick()
                elif reason == 'grant':
                    self.state['speech']['active'] = False
                    d.refresh(self.state)
                elif reason == 'output':
                    self.state['device_id'] += '-changed'
                    d.refresh(self.state)
                else:
                    d.refresh({})
                self.assertFalse(raw)
                self.assertFalse(d.isVisible())
                self.assertFalse(d.timer.isActive())
                self.source.stop.assert_called_once()
                self.assertEqual(self.calls[1:], [('playback/stop', {})])

    def test_replaced_generation_never_spoken(self):
        d = self._begin()
        self._arm()
        self._speak()
        self.transcript({'text': '请给我一些建议'})
        self.state['writer']['generation'] += 1
        self._answer('另一轮的回答')
        self.assertFalse(self.exchanges)
        self.assertFalse(d.isVisible())
        self.assertEqual(self.calls[-1], ('playback/stop', {}))

    def test_no_device_revokes_grant(self):
        self.open_source.side_effect = RuntimeError('simulated')
        d = self._begin()
        self.state['speech']['active'] = True
        self.grant({'ticket': 'fake'})
        self.assertFalse(d.isVisible())
        self.assertEqual(self.calls[1:], [('playback/stop', {})])
