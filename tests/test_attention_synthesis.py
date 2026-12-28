"""Non-demo scheduler and real local Mandarin synthesis, exclusively into memory."""
from array import array
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
import wave

from attention import PROMPTS, VOICE
from host import Host
from playback import DemoAudio
from speech_zh import Mandarin, ROOT, SUMS
from voice import Voice


class MemorySink(DemoAudio):
    """One simulated endpoint. No audio backend, disk file, or device handle."""
    def __init__(self):
        self.clips = []
        self.muted = False

    def devices(self):
        return [dict(super().devices()[0], muted=self.muted)]

    def play(self, device_id, wav, reference, gain, cancel, started):
        if cancel.is_set():
            return 'stopped'
        started()
        self.clips.append((device_id, reference, gain(), wav, monotonic()))
        return 'completed'


class AttentionSynthesisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all((ROOT / name).is_file() for name in SUMS if name.startswith('melo/')):
            raise unittest.SkipTest('本机未安装离线中文合成模型。测试不会下载文件。')
        for target in ('host.WindowsAudio', 'audio_adapter.WindowsAudio.devices',
                       'audio_adapter.WindowsAudio.play', 'host.Voice', 'playback.DemoAudio.play',
                       'attention_windows._context_api', 'attention_windows._notice_api',
                       'socket.socket', 'socket.getaddrinfo', 'socket.create_connection'):
            guard = cls.enterClassContext(patch(target, side_effect=AssertionError(target)))
            cls.addClassCleanup(guard.assert_not_called)
        # Bypass Voice.__init__ so the Windows SAPI fallback cannot run. Use real
        # CPU-only Melo weights, real Voice.reply and real WAV wrapping throughout.
        voice = Voice.__new__(Voice)
        voice.mandarin = Mandarin()
        voice.name, voice.phrase, voice.soft = '离线中文样本', '这是本机的无声合成测试。', False
        voice.clips = {'preview': voice.reply(voice.phrase)}
        cls.voice = voice
        cls.addClassCleanup(delattr, cls, 'voice')

    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory(prefix='halo-attention-synthesis-'))
        self.enterContext(patch('hub.LocalInput', return_value=SimpleNamespace(available=False)))
        self.enterContext(patch('hub.LocalWriter')).return_value.view.return_value = dict(busy=False)
        self.context = self.enterContext(patch('attention_windows.sample_context',
                                               return_value=dict(kind='normal', idle=10)))
        self.sink = MemorySink()
        self.h = Host(Path(tmp) / 'profile-temporary', 'http://127.0.0.1:1', demo=False,
                      active=lambda: True, voice=self.voice, adapter=self.sink)
        self.addCleanup(self.shutdown)
        self.now = datetime(2027, 3, 1, 9, 0).timestamp()
        self.h.life.clock = lambda: self.now
        self.h.cloud.budget._clock = lambda: datetime.fromtimestamp(self.now)
        self.h.attention.started = self.h.attention.last_input = self.now
        # Exercise ordinary select, preview and save checks on the simulated endpoint.
        self.post('audio/select', dict(device_id='sim-speaker', alias='内存接收器', profile='desk'))
        self.post('voice/preview', dict(delay=0))
        self.join_worker()
        self.assertEqual(self.sink.clips[0][3], self.voice.clips['preview'])
        saved = self.post('audio/profiles/desk', {}, method='PUT')
        self.assertTrue(saved['audio']['ready'] and saved['audio']['saved'])
        self.sink.clips.clear()
        self.real_reply = self.voice.reply
        self.reply = self.enterContext(patch.object(self.voice, 'reply', wraps=self.real_reply))
        self.setting('context')
        self.setting('voice')
        self.step(0)

    def shutdown(self):
        self.h.revoke()
        if self.h.sound.worker:
            self.join_worker()

    def post(self, path, data, method='POST'):
        h = self.h
        return h.handle(True, method, '/v1/' + path, h.desktop, data, uuid4().hex, h.epoch)

    def setting(self, key):
        self.post('work/attention', dict(action='set', data=dict(key=key, value=True)))

    def step(self, seconds, kind='normal'):
        self.now += seconds
        self.context.return_value = dict(kind=kind, idle=10)
        self.h.last_tick = 0  # Drive one scheduler pass without a wall-clock sleep.
        state = self.h.handle(True, 'GET', '/v1/state', self.h.desktop)
        self.assertFalse(state['attention']['options']['notifications'])
        self.assertFalse(self.h.attention.pending_notice)
        return state

    def join_worker(self):
        worker = self.h.sound.worker
        self.assertIsNotNone(worker)
        worker.join(timeout=30)
        self.assertFalse(worker.is_alive(), '合成任务未结束')

    def scheduled(self):
        result = self.post('work/attention', dict(action='say', data=dict(text='十秒后提醒我核对样本清单')))
        self.assertFalse(self.step(9)['attention']['inbox'])
        self.assertFalse(self.sink.clips)
        return result['result']['id']

    def check_wav(self, sentence, start):
        self.join_worker()
        self.reply.assert_called_once_with(sentence)
        self.assertEqual(self.h.sound.state, 'completed')
        self.assertEqual(len(self.sink.clips), 1)
        device, reference, gain, wav, received = self.sink.clips[0]
        self.assertEqual((device, reference, gain), ('sim-speaker', 55, 3))
        with wave.open(BytesIO(wav), 'rb') as source:
            self.assertEqual((source.getnchannels(), source.getsampwidth(), source.getframerate()),
                             (1, 2, 22050))
            pcm = array('h', source.readframes(source.getnframes()))
            self.assertEqual(len(pcm), source.getnframes())
        seconds = len(pcm) / 22050
        self.assertTrue(1 < seconds <= 24)
        self.assertGreater(sum(abs(v) > 100 for v in pcm), 2205, '合成结果缺少有效波形')
        self.assertNotEqual(wav, self.voice.clips['preview'])
        state = self.step(1)
        self.assertIn('语音已播放', state['attention']['log'][0]['detail'])
        self.assertIsNone(self.h.attention.playing)
        self.step(1)
        self.assertEqual(len(self.sink.clips), 1)
        print(f'「{sentence}」到达内存接收器耗时 {received-start:.2f} 秒，音频时长 {seconds:.2f} 秒。')
        return state

    def test_scheduled_reminder_uses_generic_voice_and_records_delivery_once(self):
        uid = self.scheduled()
        start = monotonic()
        inbox = self.step(1)['attention']['inbox']
        self.assertEqual([(r['kind'], r['task']) for r in inbox], [('task', uid)])
        self.assertIn('核对样本清单', inbox[0]['text'])
        self.assertNotIn('核对样本清单', VOICE)
        state = self.check_wav(VOICE, start)
        self.assertEqual(state['life']['tasks'][0]['attempts'], 1)
        self.post('work/attention', dict(action='seen', data=dict(id=inbox[0]['id'])))
        self.assertEqual(self.step(1)['life']['tasks'][0]['attempts'], 1)

    def test_switch_after_completed_speech_preserves_delivery_receipt(self):
        self.scheduled()
        self.step(1)
        self.join_worker()
        self.assertEqual(self.h.sound.state, "completed")
        self.h.sound.select("sim-speaker", "合成音箱", "desk")
        self.assertIsNone(self.h.sound.run_id)
        state = self.step(1)
        self.assertEqual(state["life"]["tasks"][0]["attempts"], 1)
        self.assertIsNone(self.h.sound.assistant_result)
        self.assertIn("语音已播放", state["attention"]["log"][0]["detail"])

    def test_proactive_checkin_speaks_only_after_simulated_return_to_idle(self):
        self.setting('checkins')
        self.step(181, kind='work')
        self.step(1, kind='normal')
        self.assertFalse(self.step(44)['attention']['inbox'])
        self.assertFalse(self.sink.clips)
        start = monotonic()
        inbox = self.step(1)['attention']['inbox']
        self.assertEqual([(r['kind'], r['text']) for r in inbox], [('chat', PROMPTS[0][0])])
        self.check_wav(PROMPTS[0][1], start)
        self.assertFalse(self.h.attention.pending_notice)

    def test_muting_virtual_output_during_real_synthesis_prevents_handoff(self):
        self.scheduled()

        def mute_after_synthesis(text):
            wav = self.real_reply(text)
            self.sink.muted = True
            return wav

        self.reply.side_effect = mute_after_synthesis
        self.step(1)
        self.join_worker()
        self.reply.assert_called_once_with(VOICE)
        self.assertTrue(self.sink.muted)
        self.assertFalse(self.sink.clips)
        self.assertEqual(self.h.sound.state, 'failed')
        state = self.step(1)
        self.assertEqual(state['life']['tasks'][0]['attempts'], 0)
        self.assertEqual(len(state['attention']['inbox']), 1)
