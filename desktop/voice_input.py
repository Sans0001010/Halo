"""A single foreground recording grant. Audio backends are imported only after consent."""
from PySide6.QtCore import QEvent, QTimer, Qt, QElapsedTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout


def _pcm16(raw, rate, channels, kind):
    """Fold supported Windows input streams down to 16 kHz mono in RAM."""
    if kind == 'Int16' and rate == 16000 and channels == 1:
        return bytes(raw)
    import numpy as np
    dtype, bias, scale = {'Int16': ('<i2', 0, 1), 'Int32': ('<i4', 0, 1/65536),
                          'Float': ('<f4', 0, 32767), 'UInt8': ('u1', 128, 256)}[kind]
    count = len(raw) // (channels * np.dtype(dtype).itemsize)
    if not count:
        return b''
    stream = np.frombuffer(raw, dtype=dtype, count=count*channels).reshape(count, channels)
    mono = (stream.mean(axis=1, dtype=np.float64) - bias) * scale
    if not np.isfinite(mono).all():
        raise ValueError('无效音频')
    if rate != 16000:
        # Average the original samples in each output interval.
        limits = np.arange(len(mono)*16000//rate+1, dtype=np.int64)*rate//16000
        cumulative = np.concatenate(([0.], np.cumsum(mono)))
        mono = np.diff(cumulative[limits])/np.diff(limits)
    return np.clip(mono, -32768, 32767).astype('<i2').tobytes()


class VoiceInput(QDialog):
    confirmed=Signal(str,str)
    def __init__(self, api, parent=None):
        super().__init__(parent)
        self.api = api
        self.setWindowTitle('说给 Halo 听')
        self.setMinimumWidth(390)
        self.resize(460, 245)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 22)
        layout.setSpacing(15)
        self.title = QLabel('本次语音输入')
        self.title.setObjectName('subtitle')
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.PlainText)
        self.entry = QLineEdit()
        self.entry.setMaxLength(240)
        self.entry.setPlaceholderText('输入或核对这句话')
        self.entry.setAccessibleName('核对识别文字')
        self.entry.setMinimumHeight(40)
        self.entry.hide()
        self.action = QPushButton('允许本次并开始')
        self.action.setObjectName('primary')
        cancel = QPushButton('取消')
        for button in (self.action, cancel):
            button.setAutoDefault(False)
            button.setDefault(False)
            button.setMinimumHeight(38)
        self.action.clicked.connect(self._next)
        cancel.clicked.connect(self.reject)
        for widget in (self.title, self.hint, self.entry):
            layout.addWidget(widget)
        row = QHBoxLayout()
        row.addWidget(cancel)
        row.addWidget(self.action, 1)
        layout.addStretch()
        layout.addLayout(row)
        self.phase = 'closed'
        self.version = 0
        self.epoch = None
        self.source = self.stream = self.ticket = None
        self.raw = bytearray()
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        QApplication.instance().applicationStateChanged.connect(self._application_changed)

    @staticmethod
    def _allowed(state):
        speech = (state or {}).get('speech', {})
        return bool(speech and not speech.get('privacy') and not speech.get('guest')
                    and state.get('role', 'desktop') == 'desktop')

    def open(self):
        if self.phase != 'closed':
            return
        state = self.api.state
        if not self._allowed(state):
            self.api.notice('请先在已解锁的电脑上退出隐私或访客模式。')
            return
        self.phase = 'consent'
        self.epoch = state.get('epoch')
        self.title.setText('本次语音输入')
        self.entry.clear()
        self.entry.hide()
        self.action.setEnabled(True)
        self.action.setText('允许本次并开始')
        if state.get('demo'):
            self._review('无声演示使用示例文字，麦克风保持关闭。确认后交给演示会话。', '今天第一件事是什么')
        elif not state['speech'].get('available'):
            self._review('本地语音识别不可用。可直接输入文字，确认后交给本地会话。')
        else:
            self.hint.setText('确认后先停止 Halo 外放，再使用系统默认麦克风，最长 8 秒。'
                              '切到后台会取消。原音仅交给本机在内存中识别，不保存录音，不上传云端。'
                              '核对并提交文字后才会交给本地指令处理。')
        super().open()

    def refresh(self, state):
        if self.phase == 'closed':
            return
        if (not self._allowed(state) or
                (self.phase not in ('arming', 'resetting', 'submitting') and self.epoch != state.get('epoch')) or
                (self.phase == 'listening' and not state['speech'].get('active'))):
            self._clear(notify=False)
            self.reject()

    def _application_changed(self, state):
        if state != Qt.ApplicationActive and self.phase != 'closed':
            self.reject()

    def event(self, event):
        if event.type() == QEvent.WindowDeactivate and getattr(self, 'phase', 'closed') in (
                'arming', 'listening', 'recognizing'):
            self.reject()
        return super().event(event)

    def hideEvent(self, event):
        self._clear()
        super().hideEvent(event)

    def _clear(self, notify=True):
        if self.phase == 'closed':
            return
        cancel = notify and self.phase in ('arming', 'listening', 'recognizing')
        self.phase = 'closed'
        self.version += 1
        self._release()
        self.entry.clear()
        self.ticket = None
        if cancel:
            self.api.send('playback/stop', {})

    def _release(self):
        self.timer.stop()
        source, self.source = self.source, None
        self.stream = None
        if source is not None:
            source.stop()
            source.deleteLater()
        self.raw.clear()

    def _review(self, hint, text=''):
        self.phase = 'review'
        self.title.setText('请核对这句话')
        self.hint.setText(hint)
        self.entry.setText(text)
        self.entry.show()
        self.action.setEnabled(True)
        self.action.setText('确认并提交文字')

    def _next(self):
        self.refresh(self.api.state)
        version = self.version
        if self.phase == 'consent':
            self.phase = 'arming'
            self.action.setEnabled(False)
            self.hint.setText('正在停止外放，等待电脑确认本次授权…')
            self.api.act('speech', 'arm', {}, done=lambda result: self._armed(version, result))
        elif self.phase == 'listening':
            self._finish()
        elif self.phase == 'review' and self.entry.text().strip():
            self.phase = 'submitting'
            self.action.setEnabled(False)
            self.api.act('life', 'voice', {'text': self.entry.text().strip()},
                         done=lambda result: self._submitted(version, result))

    def _submitted(self, version, result):
        if version != self.version:
            return
        if result and result.get('reply'):
            self.confirmed.emit(self.entry.text().strip(), result['reply'])
        if result and result.get('meal'):
            self.api.notice('餐食意图已识别，请在生活页核对后手动保存。')
        self.accept()

    def _armed(self, version, result):
        if version != self.version or self.phase != 'arming':
            return
        state = self.api.state
        if not result or not result.get('ticket'):
            self._review('未能取得录音授权。麦克风保持关闭，可直接输入文字。')
            return
        if (not self._allowed(state) or state.get('demo') or not state['speech'].get('active')
                or not self.isActiveWindow() or QApplication.applicationState() != Qt.ApplicationActive):
            self.reject()
            return
        self.ticket = result['ticket']
        self.epoch = state.get('epoch')
        try:
            self._open_source()
        except Exception:
            self._fallback('没有可用麦克风，或输入格式和权限不受支持。')

    def _open_source(self):
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
        if self.phase != 'arming' or not self.isActiveWindow():
            self.reject()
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
        self.format = (fmt.sampleRate(), fmt.channelCount(), fmt.sampleFormat().name)
        rate, channels, kind = self.format
        if not (16000 <= rate <= 192000 and 1 <= channels <= 2 and
                kind in ('Int16', 'Float', 'Int32', 'UInt8') and fmt.bytesPerFrame() > 0):
            raise ValueError()
        self.limit = rate * fmt.bytesPerFrame() * 8
        source = QAudioSource(device, fmt, self)
        if (self.phase != 'arming' or not self.isActiveWindow() or
                not self._allowed(self.api.state) or not self.api.state['speech'].get('active')):
            source.deleteLater()
            self.reject()
            return
        self.source = source
        self.elapsed.start()
        stream = source.start()
        if self.phase != 'arming' or self.source is not source:
            source.stop()
            return
        if stream is None or not stream.isReadable():
            raise ValueError()
        self.stream = stream
        self.phase = 'listening'
        stream.readyRead.connect(self._read)
        self.timer.start()
        self.action.setEnabled(True)
        self.action.setText('结束并识别')
        self._tick()

    def _tick(self):
        if self.phase != 'listening':
            return
        remaining = 8000 - self.elapsed.elapsed()
        if not self.isActiveWindow():
            self.reject()
        elif self.source.state().name == 'StoppedState':
            self._fallback('麦克风已断开，未提交录音。')
        elif remaining <= 0:
            self._finish()
        else:
            self.hint.setText(f'正在听 · 剩余 {(remaining + 999)//1000} 秒。切到后台将取消。')

    def _read(self):
        if self.phase == 'listening' and self.stream is not None:
            try:
                block = bytes(self.stream.read(self.limit-len(self.raw)))
            except (RuntimeError, OSError, TypeError):
                self._fallback('麦克风输入中断。')
                return
            if self.phase != 'listening':
                return
            self.raw.extend(block)
            if len(self.raw) >= self.limit:
                self._finish()

    def _fallback(self, message):
        if self.phase == 'closed':
            return
        self.phase = 'resetting'
        self._release()
        self.ticket = None
        self.action.setEnabled(False)
        version = self.version

        def reset(_):
            if version == self.version and self.phase == 'resetting':
                self.epoch = self.api.state.get('epoch')
                self._review(message + ' 本次录音已结束，请取消或改用文字。')

        self.api.send('playback/stop', {}, done=reset)

    def _finish(self):
        if self.phase != 'listening':
            return
        self.phase = 'recognizing'
        raw, self.raw = self.raw, bytearray()
        self._release()
        self.action.setEnabled(False)
        self.hint.setText('已释放麦克风，正在本机识别…')
        try:
            pcm = _pcm16(bytes(raw), *self.format)
        except Exception:
            self._fallback('无法处理当前音频。')
            return
        finally:
            raw.clear()
        if len(pcm) < 6400:
            self._fallback('录音过短。')
            return
        version = self.version
        ticket, self.ticket = self.ticket, None
        self.api.recognize(pcm, ticket, lambda result: self._transcribed(version, result))

    def _transcribed(self, version, result):
        if version != self.version or self.phase != 'recognizing':
            return
        if not result or not result.get('text'):
            self._review('未能听清，可直接输入文字。')
        else:
            self._review('请检查识别结果，可以修改或取消。提交后文字会进入本地会话。', result['text'])
