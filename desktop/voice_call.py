"""Foreground, half-duplex voice. Only the host can send an authorized GPT turn."""
from array import array
from math import sqrt
import re
from time import monotonic

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QDialog

from .chat_style import HaloMark
from .theme import button, label, layout, line
from .voice_input import _pcm16


_SAMPLES = ('你好，请用一句话给我一个放松的建议。', '能再给我一个更简单的吗？')
_STOP = frozenset(('停', '停下', '停一下', '停止', '别说了', '别说话', '暂停', '打住', '停止播放',
                   '挂断', '挂断电话', '挂断通话', '结束', '结束通话', '停止通话', '结束对话',
                   '停止说话', '结束聊天', '退出通话', '挂了', '再见', 'stop'))
_ACTIVE = frozenset(('queued', 'starting', 'playing'))
_LIMIT = 300


def _caption(text):
    return text if len(text) <= 128 else text[:126] + '…'


class _Utterance:
    """20 ms frames, short onset debounce, then 760 ms of quiet to finish."""
    def __init__(self, fmt):
        rate, channels, kind = self.format = fmt
        frame = channels * {'Int16': 2, 'Int32': 4, 'UInt8': 1, 'Float': 4}[kind]
        self.chunk = rate // 50 * frame
        self.limit = rate * frame * 8
        self.raw = bytearray()
        self.processed = 0
        self.loud = self.quiet = self.voiced = 0
        self.start = None

    def feed(self, data):
        self.raw.extend(data[:self.limit-len(self.raw)])
        while self.processed + self.chunk <= len(self.raw):
            block = self.raw[self.processed:self.processed+self.chunk]
            self.processed += self.chunk
            values = array('h', _pcm16(bytes(block), *self.format))
            mean = sum(values)/len(values)
            rms = sqrt(sum((v - mean)**2 for v in values)/len(values))
            if rms > 330:
                self.voiced += 1
            if self.start is None:
                self.loud = self.loud + 1 if rms > 330 else 0
                if self.loud >= 3:
                    self.start = max(0, self.processed - 15*self.chunk)
            else:
                self.quiet = self.quiet + 1 if rms < 200 else 0
                if self.quiet >= 38:
                    return True
        return len(self.raw) >= self.limit

    def pcm(self):
        if self.start is None:
            return b''
        return _pcm16(bytes(self.raw[self.start:self.processed]), *self.format)[:256000]


class VoiceCall(QDialog):
    """Single foreground grant and fresh host audio ticket per turn."""
    exchanged = Signal(str, str)

    def __init__(self, api, parent=None):
        super().__init__(parent)
        self.api = api
        self.phase = 'closed'
        self.ending = False
        self.serial = 0
        self.started = None
        self.source = self.stream = self.clip = self.ticket = None
        self.context = []
        self.demo = False
        self.gpt = False
        self.job_id = self.previous = ''
        self.captions_only = False
        self.epoch = self.output = self.generation = self.play_id = None
        self.question = ''
        self.turn = 0
        self.setWindowTitle('Halo · 语音通话')
        self.setMinimumWidth(395)
        self.resize(478, 550)
        self.setStyleSheet("""
            QDialog { background:#fff; }
            QLabel { background:transparent; color:#212125; font-size:15px; }
            QLabel#callStatus { font-size:21px; font-weight:600; }
            QLabel#callNote { color:#707078; font-size:13px; }
            QPushButton { border:1px solid transparent; border-radius:20px; background:#1e1e21;
                color:white; min-height:42px; padding:0; font-weight:550; }
            QPushButton:hover { background:#37373b; }
            QPushButton:disabled { color:#888890; background:#f3f3f5; }
            QPushButton#captions { color:#232327; background:#f2f2f4; }
            QPushButton#captions:hover { background:#e8e8ec; }
            QPushButton#hang { color:#b43132; background:#fff0f0; }
            QPushButton#hang:hover { background:#ffdfdf; }
            QPushButton:focus { border:1px solid #9999a0; }
        """)
        panel = layout(self, pad=30, gap=14)
        self.timer_label = label('', 'callNote')
        self.mark = HaloMark(162)
        self.status = label('', 'callStatus', wrap=True)
        self.subtitle = label('', wrap=True)
        self.note = label('', 'callNote', wrap=True)
        for text in (self.timer_label, self.status, self.subtitle, self.note):
            text.setAlignment(Qt.AlignCenter)
            text.setTextFormat(Qt.PlainText)
        panel.addWidget(self.timer_label)
        panel.addStretch()
        panel.addWidget(self.mark, 0, Qt.AlignCenter)
        panel.addWidget(self.status)
        panel.addWidget(self.subtitle)
        panel.addStretch()
        panel.addWidget(self.note)
        self.action = button('开始通话', self._action)
        self.captions = button('只看字幕', self._choose_captions, 'captions')
        self.hang = button('挂断', self.reject, 'hang')
        for b in (self.action, self.captions, self.hang):
            b.setFixedHeight(46)
            b.setAutoDefault(False)
            b.setDefault(False)
        panel.addLayout(line((self.action, 1), (self.captions, 1), (self.hang, 1), gap=12))
        self.timer = QTimer(self)
        self.timer.setInterval(80)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        QApplication.instance().applicationStateChanged.connect(self._application)
        self.cutoff = QTimer(self)
        self.cutoff.setTimerType(Qt.PreciseTimer)
        self.cutoff.setSingleShot(True)
        self.cutoff.timeout.connect(self._finish_input)

    @staticmethod
    def _allowed(state):
        flags = (state or {}).get('speech') or {}
        return (bool(flags) and state.get('role') == 'desktop'
                and not flags.get('privacy') and not flags.get('guest'))

    @staticmethod
    def _uses_gpt(state):
        return not state.get('demo') and (state.get('gpt') or {}).get('enabled') is True

    def _occupied(self, state):
        work = state['gpt'].get('job', {}) if self.gpt else state.get('writer', {})
        return state['speech'].get('active') or work.get('busy')

    @staticmethod
    def _gpt_issue(state):
        gpt = state.get('gpt', {})
        if gpt.get('ready') is True and gpt.get('voice_ready') is True:
            return ''
        return gpt.get('reason') or '请先核对 GPT 语音权限和 API 可用余额。'

    @staticmethod
    def _output_key(state):
        audio = state.get('audio', {})
        if not (audio.get('ready') and audio.get('saved') and audio.get('volume', 0) > 0
                and state.get('device_id')):
            return None
        return (state['device_id'], audio.get('profile'), audio.get('voice'),
                audio.get('volume'), audio.get('calibrated_at'))

    def open(self):
        if self.phase != 'closed':
            return
        state = self.api.state
        self.demo = bool(state.get('demo'))
        self.gpt = self._uses_gpt(state)
        self.job_id = self.previous = ''
        if self.demo or self.gpt:
            self.context = []
        self.captions_only = False
        self.captions.hide()
        self.epoch = state.get('epoch')
        self.output = self._output_key(state)
        self.turn = 0
        self.hang.setText('关闭')
        self.action.setEnabled(True)
        self.timer_label.setText('Halo　·　无声演示' if self.demo else 'Halo　·　本机语音')
        if self.gpt:
            self.timer_label.setText('GPT 语音　·　OpenAI Realtime')
        self.status.setText('暂时不能通话')
        self.note.clear()
        flags, writer = state.get('speech', {}), state.get('writer', {})
        self.phase = 'blocked'
        self.action.hide()
        if not self._allowed(state):
            self.subtitle.setText('请确认电脑已解锁，主机在线，并退出访客与隐私模式。')
        elif self.gpt and (issue := self._gpt_issue(state)):
            self.phase = 'gpt_setup'
            self.status.setText('GPT 语音暂不可用')
            self.subtitle.setText(issue)
            self.note.setText('未启动麦克风。可在设置中核对余额或切回本机。')
            self.action.setText('去 GPT 设置')
            self.action.show()
        elif self._occupied(state):
            self.subtitle.setText('请先结束当前问答或语音输入，再发起通话。')
        elif not self.gpt and not writer.get('available'):
            self.subtitle.setText('本地问答模型不可用。请核对模型文件后再试。')
        elif self.demo:
            self.action.show()
            self._start()
        elif not self.gpt and not flags.get('call_supported'):
            self.subtitle.setText('当前主机还不支持语音通话。请更新并重新启动 Halo 主机。')
        elif not self.output:
            self.phase = 'setup'
            reason = state.get('audio', {}).get('reason', '')
            self.subtitle.setText(reason + '请在「声音与手机」核对电脑音箱，试听并保存当前音量档，再回来通话。')
            self.action.setText('去确认音箱')
            self.action.show()
            if self.gpt or flags.get('available'):
                self.status.setText('音箱暂时不可用')
                self.note.setText('只看字幕时，语音仍会发至 OpenAI 并计费。' if self.gpt
                                  else '也可以用麦克风提问，只看文字回答。')
                self.captions.show()
        elif not self.gpt and not (flags.get('available') and flags.get('ready')):
            self.subtitle.setText('本地语音识别或中文朗读不可用。请先核对语音模型。')
        else:
            self._consent()
        super().open()

    def _choose_captions(self):
        if self.phase != 'setup' or self.demo:
            return
        self.captions_only = True
        self._consent()
        self.refresh(self.api.state)

    def _consent(self):
        self.phase = 'consent'
        self.captions.hide()
        self.action.show()
        self.hang.setText('取消')
        if self.gpt:
            self.status.setText('GPT 语音 · 只看字幕' if self.captions_only else '与 GPT 语音通话')
            output = '只显示字幕，不会外放。' if self.captions_only else '回答从已保存的音箱档播放。'
            self.subtitle.setText('每轮语音自动发送至 OpenAI，产生 API 费用。\n'
                                  '前台最长 5 分钟，默认麦克风每轮最多 8 秒。\n' + output)
            self.note.setText('只做问答，不发送本机历史记录，不执行指令。\n切到后台或挂断即停止后续发送。')
            self.action.setText('同意计费并开始')
            return
        self.status.setText('语音提问，只看字幕' if self.captions_only else '和 Halo 聊一会儿')
        reply = '回答只显示文字，不会外放。' if self.captions_only else '回答从已保存的音箱档朗读。'
        self.subtitle.setText('仅在本次前台通话使用默认麦克风，最长 5 分钟。每轮先停外放，'
                              '听你说最多 8 秒。' + reply + '静默或切到后台会结束。')
        self.note.setText('接续当前对话，仅做本地问答，不执行指令。\n不保存原音，文字显示在当前聊天。')
        self.action.setText('同意并开始')

    def _stage(self, phase, headline, caption='', *, action='打断', enabled=True):
        self.phase = phase
        self.since = monotonic()
        self.status.setText(headline)
        self.subtitle.setText(caption)
        self.action.setText(action)
        self.action.setEnabled(enabled)

    def _start(self):
        self.started = monotonic()
        self.hang.setText('挂断')
        if self.demo:
            self.note.setText('无声演示 · 合成文字输入，不使用麦克风或音箱')
        else:
            self.note.setText('GPT 语音 · 按量计费' if self.gpt else '本机问答 · 切到后台自动结束')
        self.timer.start()
        self._stage('pause', '准备通话…', enabled=False)

    def _application(self, state):
        if self.started is not None and state != Qt.ApplicationActive:
            self.reject()

    def event(self, event):
        if event.type() == QEvent.WindowDeactivate and getattr(self, 'started', None) is not None:
            self.reject()
        return super().event(event)

    def _foreground(self):
        return self.isActiveWindow() and QApplication.applicationState() == Qt.ApplicationActive

    def _stop(self, message=''):
        if self.phase == 'closed' or self.ending:
            return
        self.reject()
        if message:
            self.api.notice(message)

    def done(self, result):
        # Qt may dispatch WindowDeactivate while done() is still hiding the window.
        # A second reject there must not emit finished twice or stop the next turn.
        if self.phase == 'closed' or self.ending:
            return
        self.ending = True
        try:
            super().done(result)
        finally:
            self.ending = False

    def hideEvent(self, event):
        running = self.started is not None
        self.started = None
        self.phase = 'closed'
        self.serial += 1
        self.timer.stop()
        self._release()
        self.ticket = self.generation = self.play_id = None
        self.job_id = self.previous = ''
        self.question = ''
        self.context.clear()
        self.subtitle.clear()
        if running:
            self.api.send('playback/stop', {})
        super().hideEvent(event)

    def _release(self):
        self.cutoff.stop()
        source, self.source = self.source, None
        self.stream = None
        if self.clip is not None:
            self.clip.raw.clear()
            self.clip = None
        if source is not None:
            try:
                source.stop()
                source.deleteLater()
            except RuntimeError:
                pass

    def _callback(self, phase, callback):
        """Bridge callbacks may arrive after interrupt, close or a later turn."""
        serial = self.serial

        def received(result):
            if self.serial != serial or self.phase != phase:
                return
            if result is None:
                self._stop('未确认本轮 GPT 语音，已结束通话，未重试。' if self.gpt
                           else '没有收到本轮回执，通话已结束。')
            elif self._live():
                try:
                    callback(result)
                except Exception:
                    self._stop('本轮回执异常，通话已结束。')

        return received

    def _live(self):
        if self.started is None or self.ending:
            return False
        if monotonic() - self.started >= _LIMIT:
            self._stop('本次通话已到 5 分钟，麦克风已关闭。')
            return False
        state = self.api.state
        if (not self._foreground() or not self._allowed(state)
                or self.demo != bool(state.get('demo')) or self.gpt != self._uses_gpt(state)):
            self._stop()
            return False
        if self.gpt and self.phase in ('arming', 'listening') and (issue := self._gpt_issue(state)):
            self._stop(issue)
            return False
        return True

    def _action(self):
        if self.phase in ('setup', 'gpt_setup'):
            target = 'gpt' if self.phase == 'gpt_setup' else 'listen'
            self.reject()
            self.api.go(target)
        elif self.phase == 'consent':
            self.refresh(self.api.state)
            if self.phase != 'consent':
                return
            if self._foreground():
                self._start()
            else:
                self.reject()
        elif self.phase == 'listening':
            self._finish_input()
        elif self.phase == 'caption_read':
            self._stage('pause', '轮到你了', enabled=False)
        elif self.phase in ('recognizing', 'asking', 'thinking', 'reading', 'speaking', 'demo_read',
                            'gpt_sending', 'gpt_wait'):
            self.serial += 1
            self._release()
            self.ticket = self.generation = self.play_id = None
            self.job_id = ''
            self._stage('interrupting', '正在打断…', enabled=False)
            self.api.send('playback/stop', {}, done=self._callback('interrupting', self._interrupted))

    def _interrupted(self, _result):
        self.epoch = self.api.state['epoch']
        self._stage('pause', '已打断', enabled=False)

    def _tick(self):
        if not self._live():
            return
        try:
            seconds = int(monotonic()-self.started)
            mode = '只看字幕' if self.captions_only else '前台通话'
            if self.demo:
                mode = f'无声演示  {max(self.turn, 1)}/2'
            elif self.gpt:
                mode = 'GPT · API 计费' + (' · 只看字幕' if self.captions_only else '')
            self.timer_label.setText(f'{mode}　·　{seconds//60:02d}:{seconds%60:02d}')
            age = monotonic() - self.since
            if self.phase == 'pause' and age > .4:
                self._next()
            elif self.phase == 'demo_input' and age > .7:
                self._ask(self.question)
            elif self.phase == 'demo_read' and age > 2.0:
                self._next()
            elif self.phase == 'caption_read':
                remaining = self.read_seconds - int(age)
                if remaining <= 0:
                    self._next()
                else:
                    self.note.setText(f'麦克风已关闭 · {remaining} 秒后自动听下一句')
            elif self.phase == 'listening':
                if self.source.state().name == 'StoppedState':
                    self._stop('麦克风已断开，未提交这段语音。')
                elif age >= 8:
                    self._finish_input()
                else:
                    self.note.setText(f'麦克风已开启 · 本轮剩余 {8-int(age)} 秒')
            elif age > {'thinking': 100, 'speaking': 36, 'gpt_wait': 50}.get(self.phase, 18):
                self._stop('等待响应超时，通话已结束，未重试。')
        except Exception:
            self._stop('本轮出现异常，通话已结束。')

    def _next(self):
        if not self._live():
            return
        if self.demo and self.turn == len(_SAMPLES):
            self._stop('两轮无声演示已结束。')
            return
        if self.gpt and (issue := self._gpt_issue(self.api.state)):
            self._stop(issue)
            return
        self.serial += 1
        self.turn += 1
        self.generation = self.play_id = None
        self.job_id = ''
        if self.demo:
            self.question = _SAMPLES[self.turn - 1]
            self._stage('demo_input', '模拟提问', self.question, enabled=False)
        else:
            self.note.setText('仅本次前台问答')
            self._stage('arming', '准备听你说…', '正在停止外放并申请本轮语音授权。', enabled=False)
            params = {}
            if self.gpt:
                params = {'realtime': True, 'captions': self.captions_only, 'previous': self.previous}
            self.api.act('speech', 'arm', params, done=self._callback('arming', self._armed))

    def _armed(self, result):
        state = self.api.state
        self.ticket = result.get('ticket')
        if (not isinstance(self.ticket, str) or not self.ticket or not state['speech'].get('active')
                or state.get('demo')
                or (not self.captions_only and (not self.output or self.output != self._output_key(state)))):
            self._stop('本轮没有取得语音权限，或当前音箱档已变化。')
            return
        self.epoch = state['epoch']
        try:
            self._open_source()
        except Exception:
            self._stop('没有可用的麦克风，或系统拒绝了音频输入。')

    def _open_source(self):
        # No Qt audio backend is loaded in demo or before both consent and the host grant.
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
        if self.phase != 'arming' or not self._live():
            return
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            raise ValueError()
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()
        rate, channels, kind = fmt.sampleRate(), fmt.channelCount(), fmt.sampleFormat().name
        if not (16000 <= rate <= 192000 and channels in (1, 2) and fmt.bytesPerFrame() > 0):
            raise ValueError()
        source = QAudioSource(device, fmt, self)
        if self.phase != 'arming' or not self._live():
            source.deleteLater()
            return
        self.source = source
        self.clip = _Utterance((rate, channels, kind))
        self.cutoff.start(8000)
        stream = source.start()
        if self.phase != 'arming' or self.source is not source:
            source.stop()
            return
        if stream is None or not stream.isReadable():
            raise ValueError()
        self.stream = stream
        prompt = '说完停顿片刻，会自动发送至 OpenAI。' if self.gpt else '说完后停顿片刻，会自动识别。'
        self._stage('listening', '正在听', prompt, action='说完了', enabled=False)
        stream.readyRead.connect(self._read)

    def _read(self):
        if self.phase != 'listening' or self.stream is None or not self._live():
            return
        try:
            block = bytes(self.stream.read(self.clip.limit-len(self.clip.raw)))
            if self.phase != 'listening':
                return
            if self.clip.feed(block):
                self._finish_input()
            elif self.clip.start is not None:
                self.action.setEnabled(True)
        except Exception:
            self._stop('音频输入中断，通话已结束。')

    def _finish_input(self):
        if self.phase == 'arming':
            self._stop('启动麦克风超时，通话已结束。')
            return
        if self.phase != 'listening' or not self._live():
            return
        if self.gpt:
            self._stage('gpt_sending', '正在发送本轮语音…')
            self.note.setText('麦克风已关闭 · OpenAI Realtime')
        else:
            self._stage('recognizing', '正在识别…')
            self.note.setText('麦克风已关闭 · 仅本机识别')
        try:
            # Do not count the trailing silence of a brief click as a paid utterance.
            pcm = b'' if self.gpt and self.clip.voiced < 8 else self.clip.pcm()
        except Exception:
            self._stop('本次录音格式无效，通话已结束。')
            return
        finally:
            self._release()
        if self.phase not in ('recognizing', 'gpt_sending') or not self._live():
            return
        if len(pcm) < 6400:
            self._stop('没有听到完整语音，通话已结束。')
            return
        ticket, self.ticket = self.ticket, None
        state = self.api.state
        if (not ticket or not state['speech'].get('active') or self.epoch != state.get('epoch')
                or (not self.captions_only and self.output != self._output_key(state))):
            self._stop('本轮授权或音箱已变化，未发送录音。')
            return
        if self.gpt:
            if issue := self._gpt_issue(state):
                self._stop(issue)
                return
            try:
                self.api.realtime(pcm, ticket, self._callback('gpt_sending', self._submitted))
            except Exception:
                self._stop('未确认本轮 GPT 语音，已结束通话，未重试。')
        else:
            self.api.recognize(pcm, ticket, self._callback('recognizing', self._transcribed))

    def _submitted(self, result):
        # The Bridge installs the host snapshot before acknowledging the submission.
        # Only a matching completed job can become the previous turn for this call.
        job_id = result.get('id')
        if not isinstance(job_id, str) or not job_id or job_id == self.previous:
            self._stop('未能核对 GPT 语音编号，未重试。')
            return
        self.job_id = job_id
        self._stage('gpt_wait', 'GPT 正在回答…')
        self.refresh(self.api.state)

    def _gpt_progress(self, state):
        job = state['gpt'].get('job') or {}
        if job.get('id') != self.job_id:
            self._stop('本轮 GPT 语音已失效。')
            return
        if job.get('error'):
            self._stop(job['error'])
            return
        text = job.get('text', '')
        if job.get('busy') is True:
            if isinstance(text, str):
                self.subtitle.setText(_caption(text))
            return
        if job.get('busy') is not False or not isinstance(text, str) or not text.strip():
            self._stop('未收到完整的 GPT 回答，通话已结束。')
            return
        play_id = job.get('play_id')
        caption = _caption(text)
        if self.captions_only:
            if play_id != '':
                self._stop('字幕模式收到异常播放状态，通话已结束。')
                return
            self._show_captions(caption)
        else:
            playback = state.get('audio', {}).get('playback', {})
            if (not play_id or play_id != playback.get('id')
                    or playback.get('state') not in _ACTIVE | {'completed'}):
                self._stop('未能核对 GPT 回答的播放状态。')
                return
            self.play_id = play_id
            self._stage('speaking', 'GPT 正在说', caption)
        self.previous = self.job_id
        self.exchanged.emit('语音提问', text)

    def _transcribed(self, result):
        text = (result.get('text') or '').strip()
        if not text or len(text) > 160:
            self._stop('未听清或内容过长，通话已结束。')
        elif re.sub(r'[\s。？！、，.!?,]', '', text).lower().removeprefix('halo').removeprefix('请') in _STOP:
            self._stop('已结束通话。')
        else:
            self._ask(text)

    def _ask(self, text):
        self.question = text
        self._stage('asking', '正在思考…', text)
        if not self.demo:
            self.note.setText('本机问答 · 麦克风已关闭')
        params = {'text': text}
        if self.context and self.api.state['writer'].get('supports_context'):
            params['context'] = self.context[-3:]
        self.api.act('writer', 'ask', params, done=self._callback('asking', self._accepted))

    def _accepted(self, _result):
        self.generation = self.api.state.get('writer', {}).get('generation')
        if not self.demo and type(self.generation) is not int:
            self._stop('无法核对回答编号，未请求朗读。')
            return
        self.phase = 'thinking'
        self.refresh(self.api.state)

    def _answer(self, writer):
        text = writer.get('answer')
        if writer.get('error') or not text:
            self._stop(writer.get('error') or '没有生成有效的回答。')
            return
        self.context.append(dict(q=self.question, a=text))
        self.context = self.context[-3:]
        caption = _caption(text)
        if self.demo:
            self._stage('demo_read', '模拟朗读 · 无声', caption)
        elif self.captions_only:
            self._show_captions(caption)
        else:
            self.note.setText('麦克风已关闭 · 长回复只朗读首句' if len(text) > 95 else '麦克风已关闭')
            self._stage('reading', '准备朗读…', caption)
        self.exchanged.emit(self.question, text)
        if not self.captions_only and self.phase == 'reading' and self._live():
            self.api.act('speech', 'answer', {'generation': self.generation},
                         done=self._callback('reading', self._playing))

    def _show_captions(self, caption):
        self.read_seconds = max(4, min(15, len(caption) // 7 + 1))
        self._stage('caption_read', 'GPT 的回答' if self.gpt else 'Halo 的回答', caption, action='继续说')

    def _playing(self, _result):
        self.play_id = self.api.state.get('audio', {}).get('playback', {}).get('id')
        if not self.play_id:
            self._stop('未能确认本次播放，通话已结束。')
            return
        self.phase = 'speaking'
        self.status.setText('Halo 正在说')
        self.refresh(self.api.state)

    def refresh(self, state):
        if self.phase == 'closed' or self.ending:
            return
        if (not self._allowed(state) or bool(state.get('demo')) != self.demo
                or self.gpt != self._uses_gpt(state)):
            self._stop()
            return
        if self.phase in ('blocked', 'setup', 'gpt_setup'):
            return
        flags = state['speech']
        if self.gpt and self.phase in ('consent', 'arming', 'listening') and (issue := self._gpt_issue(state)):
            self._stop(issue)
            return
        if not (self.demo or self.gpt) and not (flags.get('available') and flags.get('call_supported')
                                               and (self.captions_only or flags.get('ready'))):
            self._stop('本机语音暂时不可用，通话已结束。')
            return
        if self.phase not in ('arming', 'interrupting') and state.get('epoch') != self.epoch:
            self._stop()
            return
        if not (self.demo or self.captions_only) and (not self.output or self._output_key(state) != self.output):
            self._stop('音箱或保存的档位已变化，请重新核对。')
            return
        if self.phase == 'consent':
            if self._occupied(state):
                self._stop('当前有其他语音或问答任务。')
            return
        if self.phase == 'listening' and not state['speech'].get('active'):
            self._stop()
            return
        writer = state.get('writer') or {}
        if not self.gpt and self.phase in ('thinking', 'reading', 'speaking', 'demo_read', 'caption_read'):
            if writer.get('generation') != self.generation:
                self._stop('本轮回答已失效。')
                return
        if self.phase == 'gpt_wait' and self._live():
            self._gpt_progress(state)
        elif self.phase == 'thinking' and not writer.get('busy') and self._live():
            self._answer(writer)
            return
        if self.phase == 'speaking':
            playback = state.get('audio', {}).get('playback', {})
            if playback.get('id') != self.play_id:
                self._stop('播放已切换，通话已结束。')
            elif playback.get('state') == 'completed':
                self._stage('pause', '轮到你了', enabled=False)
            elif playback.get('state') not in _ACTIVE:
                self._stop('播放未完成，通话已结束。')
