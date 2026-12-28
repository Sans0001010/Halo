"""Offscreen GPT calls. All tickets, jobs, audio, accounting and output are synthetic."""
import unittest

if __package__:
    from .test_qt_call import VoiceCallHarness, _VOICED, _QUIET
else:
    from test_qt_call import VoiceCallHarness, _VOICED, _QUIET


class GPTCallTests(VoiceCallHarness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.state['speech'].update(available=False, ready=False)
        self.state['writer'].update(available=False)
        self.gpt = self.state['gpt'] = dict(enabled=True, ready=True, voice_ready=True,
                                             reason='', job=dict(id='old', busy=False))
        self.dialog.context = [dict(q='本地私人问题', a='本地私人回答')]
        self.submissions = []

    def realtime(self, pcm, ticket, done):
        self.submissions.append((pcm, ticket, done))

    def _start(self, captions=False):
        d = self.dialog
        if captions:
            self.state['audio'].update(ready=False, saved=False)
        d.open()
        if captions:
            self.assertEqual(d.phase, 'setup')
            d.captions.click()
            self.assertIn('不会外放', d.subtitle.text())
        self.assertEqual(d.phase, 'consent')
        self.assertIn('OpenAI', d.subtitle.text())
        self.assertIn('API 费用', d.subtitle.text())
        self.assertEqual('开始通话', d.action.text())
        self.assertFalse(self.calls)
        self.assertFalse(d.context)
        self.open_source.assert_not_called()
        d.action.click()
        self._advance()
        self.assertEqual(self.calls, [('speech', 'arm', dict(realtime=True, captions=captions, previous=''))])
        self.open_source.assert_not_called()
        self._arm()
        return d

    def _say(self):
        d = self.dialog
        d.stream.read.return_value = _VOICED + _QUIET
        d._read()
        self.assertIsNone(d.clip)
        self.source.stop.assert_called_once()
        self.assertEqual(d.phase, 'gpt_sending')
        self.assertEqual(self.submissions[-1][:2], (_VOICED + _QUIET, 'simulated'))

    def _accepted(self, job_id='new'):
        self.state['speech']['active'] = False
        self.gpt.update(ready=False, voice_ready=False, job=dict(id=job_id, busy=True, text='', error='', play_id=''))
        self.dialog.refresh(self.state)  # state signal precedes the submission callback
        self.submissions[-1][2]({'id': job_id})
        self.assertEqual(self.dialog.phase, 'gpt_wait')

    def _complete(self, play_id='audio', ready=True):
        self.gpt.update(ready=ready, voice_ready=ready)
        self.gpt['job'].update(busy=False, text='本轮的回答。', play_id=play_id)
        self.state['audio']['playback'] = dict(id=play_id, state='playing' if play_id else 'idle')
        self.dialog.refresh(self.state)

    def test_no_balance_or_voice_permission_blocks_both_modes(self):
        for flag in ('ready', 'voice_ready'):
            self.gpt[flag] = False
            self.gpt['reason'] = '余额未确认'
            self.state['audio']['saved'] = (flag == 'ready')
            self.dialog.open()
            self.assertEqual(self.dialog.phase, 'gpt_setup')
            self.assertFalse(self.dialog.captions.isVisible())
            self.assertIn('余额未确认', self.dialog.subtitle.text())
            self.dialog.action.click()
            self.go.assert_called_with('gpt')
            self.gpt[flag] = True
        self.assertFalse(self.calls or self.submissions)
        self.open_source.assert_not_called()

    def test_only_pcm_and_ticket_then_wait_for_host_playback(self):
        d = self._start()
        self._say()
        self._accepted()
        self.gpt['job']['text'] = '本轮'
        d.refresh(self.state)
        self.assertEqual(d.subtitle.text(), '本轮')
        self.assertFalse(self.exchanges)
        self._complete()
        self.assertEqual(self.exchanges, [('语音提问', '本轮的回答。')])
        self.assertEqual(d.phase, 'speaking')
        self._advance()
        self.assertEqual(len(self.calls), 1)
        self.state['audio']['playback']['state'] = 'completed'
        d.refresh(self.state)
        self._advance()
        self.assertEqual(self.calls[1:], [('speech', 'arm', dict(realtime=True, captions=False, previous='new'))])
        self.assertFalse(d.context)
        self.assertEqual(len(self.submissions), 1)
        d.hang.click()

    def test_captions_only_remains_silent_even_when_speakers_return(self):
        d = self._start(captions=True)
        self._say()
        self._accepted()
        self.state['audio'].update(ready=True, saved=True)
        self._complete('')
        self.assertEqual(d.phase, 'caption_read')
        self.assertEqual(d.subtitle.text(), '本轮的回答。')
        d.action.click()
        self._advance()
        self.assertEqual(self.calls[1:], [('speech', 'arm', dict(realtime=True, captions=True, previous='new'))])

    def test_budget_exhaustion_preserves_last_answer_without_rearming(self):
        d = self._start(captions=True)
        self._say()
        self._accepted()
        self._complete('', ready=False)
        self.assertEqual(len(self.exchanges), 1)
        d.action.click()
        self._advance()
        self.assertEqual(d.phase, 'closed')
        self.assertEqual(self.calls[1:], [('playback/stop', {})])

    def test_budget_change_or_revoked_ticket_before_submission_discards_buffer(self):
        for flag in ('ready', 'active', 'epoch', 'output'):
            with self.subTest(flag=flag):
                self.gpt.update(ready=True)
                self.calls.clear()
                self.open_source.reset_mock()
                d = self._start()
                if flag == 'ready':
                    self.gpt['ready'] = False
                elif flag == 'active':
                    self.state['speech']['active'] = False
                elif flag == 'epoch':
                    self.state['epoch'] += 1
                else:
                    self.state['audio']['ready'] = False
                d.stream.read.return_value = _VOICED + _QUIET
                d._read()
                self.assertEqual(d.phase, 'closed')
                self.assertIsNone(d.clip)
                self.assertFalse(self.submissions)
                self.source.stop.assert_called_once()

    def test_interruption_late_acknowledgement_and_hangup(self):
        d = self._start()
        self._say()
        d.action.click()
        self.assertEqual(d.phase, 'pause')
        self.submissions[0][2]({'id': 'too-late'})
        self.assertEqual(d.phase, 'pause')
        self._advance()
        self.assertEqual(self.calls[1:], [('playback/stop', {}),
                                         ('speech', 'arm', dict(realtime=True, captions=False, previous=''))])
        self._arm()
        self._say()
        self._accepted()
        d.hang.click()
        self._complete()
        self.assertEqual(d.phase, 'closed')
        self.assertFalse(self.exchanges)
        self.finished.assert_called_once()

    def test_lost_ack_has_no_automatic_retry_or_local_fallback(self):
        d = self._start()
        self._say()
        self.submissions[0][2](None)
        d._tick()
        self.assertEqual(d.phase, 'closed')
        self.assertEqual(self.calls[1:], [('playback/stop', {})])
        self.assertEqual(len(self.submissions), 1)

    def test_short_noise_is_not_a_billable_turn(self):
        d = self._start()
        d.stream.read.return_value = _VOICED[:640 * 4] + _QUIET
        d._read()
        self.assertEqual(d.phase, 'closed')
        self.assertFalse(self.submissions)
        self.assertEqual(self.calls[1:], [('playback/stop', {})])

    def test_background_cancels_pending_job_without_showing_late_answer(self):
        d = self._start()
        self._say()
        self._accepted()
        d._foreground.return_value = False
        self._complete()
        self.assertEqual(d.phase, 'closed')
        self.assertFalse(self.exchanges)
        self.assertEqual(self.calls[1:], [('playback/stop', {})])

    def test_wrong_job_id_or_playback_id_and_service_failure_abort(self):
        for reason in ('job', 'playback', 'error', 'disabled', 'timeout', 'caption_play'):
            with self.subTest(reason=reason):
                self.calls.clear()
                self.open_source.reset_mock()
                self.gpt.update(enabled=True, ready=True, voice_ready=True, job={})
                d = self._start(captions=reason == 'caption_play')
                self._say()
                self._accepted()
                if reason == 'timeout':
                    d.since -= 51
                    d._tick()
                else:
                    job = self.gpt['job']
                    job.update(busy=False, text='不应收到这条。', play_id='voice')
                    self.state['audio']['playback'] = dict(id='voice', state='playing')
                    if reason == 'job':
                        job['id'] = 'another'
                    elif reason == 'playback':
                        job['play_id'] = 'another'
                    elif reason == 'error':
                        job['error'] = '模拟失败'
                    elif reason == 'disabled':
                        self.gpt['enabled'] = False
                    d.refresh(self.state)
                self.assertEqual(d.phase, 'closed')
                self.assertEqual(self.calls[1:], [('playback/stop', {})])
                self.assertFalse(self.exchanges)

    def test_demo_never_uses_gpt_even_when_enabled(self):
        self.state['demo'] = True
        self.state['writer']['available'] = True
        self.dialog.open()
        self.assertFalse(self.dialog.gpt)
        self._advance()
        self._advance()
        self.assertEqual(self.calls[0][:2], ('writer', 'ask'))
        self.assertFalse(self.submissions)
        self.open_source.assert_not_called()
