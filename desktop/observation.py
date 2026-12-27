"""Native Qt pages for the isolated morning, context and household exercises."""
from functools import partial
from math import cos, sin, sqrt, pi

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QTime, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QSpinBox, QTimeEdit, QVBoxLayout, QWidget,
)

from senses import HELD, SCENES, SIGNALS
from senses_vision import BOWL, MASK, ROOM, zone

_MORNING = {
    'alarm': '闹钟已停', 'activity': '持续离床 2 分钟', 'awake': '我起了',
    'snooze': '稍后提醒', 'cat': '猫走过', 'back_to_bed': '回到床上',
    'nap': '午睡', 'late_sync': '睡眠数据迟到', 'advance': '快进 11 分钟',
    'midnight': '跨过午夜', 'new_cycle': '新建主睡眠周期',
}
_PROFILES = {'open': '卧室开门', 'closed': '卧室关门', 'desk': '电脑前', 'night': '夜间'}
_OUTCOMES = {
    'completed': '播放端已完成', 'failed': '播放失败', 'stopped': '已停止',
    'text_only': '仅显示文字', 'claimed': '等待回执', 'unknown': '结果待核对，请按需手动重播',
}
_SAMPLES = {'empty': '空碗', 'low': '偏少', 'full': '足量'}
_FAULTS = {
    'covered': '猫挡住', 'move': '机位变化', 'freeze': '冻结',
    'glare': '反光', 'switch': '切换红外', 'offline': '断线',
}


def _label(text='', style=''):
    w = QLabel(text)
    w.setObjectName(style)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(True)
    w.setMinimumWidth(0)
    w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return w


def _button(text, fn, style=''):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setMinimumHeight(36)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda _=False: fn())
    return b


def _combo(choices):
    w = QComboBox()
    for key, name in choices.items():
        w.addItem(name, key)
    w.setMinimumHeight(36)
    return w


def _row(layout, *widgets):
    row = QHBoxLayout()
    for w in widgets:
        row.addWidget(w, 1)
    layout.addLayout(row)


def _buttons(layout, entries, invoke, columns=3):
    grid = QGridLayout()
    buttons = {}
    for index, (key, text) in enumerate(entries.items()):
        button = _button(text, partial(invoke, key))
        span = columns - (index % columns) if index == len(entries)-1 else 1
        grid.addWidget(button, index // columns, index % columns, 1, span)
        buttons[key] = button
    for i in range(columns):
        grid.setColumnStretch(i, 1)
    layout.addLayout(grid)
    return buttons


def _card(layout, title=''):
    box = QFrame()
    box.setObjectName('card')
    panel = QVBoxLayout(box)
    panel.setContentsMargins(20, 18, 20, 18)
    panel.setSpacing(11)
    if title:
        panel.addWidget(_label(title, 'subtitle'))
    layout.addWidget(box)
    return panel


def _fold(layout, title):
    section = QWidget()
    panel = QVBoxLayout(section)
    panel.setContentsMargins(0, 4, 0, 4)
    panel.setSpacing(9)
    section.hide()
    toggle = _button('＋  ' + title, lambda: None)
    toggle.setCheckable(True)
    toggle.toggled.connect(section.setVisible)
    toggle.toggled.connect(lambda show: toggle.setText(('－  ' if show else '＋  ') + title))
    layout.addWidget(toggle)
    layout.addWidget(section)
    return panel


def _column(layout):
    col = QVBoxLayout()
    col.setSpacing(14)
    col.setAlignment(Qt.AlignTop)
    layout.addLayout(col, 1)
    return col


def _when(stamp):
    return stamp[5:19].replace('T', ' ') if stamp else '暂无'


class DemoPage(QWidget):
    """Playback consent is tied to the current output and to a single click."""

    def __init__(self, api):
        super().__init__()
        self.api = api
        self.pending = False
        self.output_key = None
        self.snapshot = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.warning = _label('正在等待主机…', 'muted')
        layout.addWidget(self.warning)
        self.content = QWidget()
        layout.addWidget(self.content)
        body = QVBoxLayout(self.content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        status = _card(body)
        self.time = _label('', 'muted')
        self.status = _label('', 'title')
        self.reason = _label()
        self.report = _label('', 'subtitle')
        self.outcome = _label('', 'muted')
        for item in (self.time, self.status, self.reason, self.report, self.outcome):
            status.addWidget(item)
        self.replay = _button('手动重播', partial(self._simulate, None), 'primary')
        self.stop = _button('停止播放', self._stop, 'danger')
        _row(status, self.replay, self.stop)
        self.delivery = _label('', 'muted')
        self.delivery.setTextInteractionFlags(Qt.TextSelectableByMouse)
        _fold(status, '投递与会话编号').addWidget(self.delivery)
        controls = _card(body, '起床模拟器')
        controls.addWidget(_label('先点「闹钟已停」，再点「持续离床 2 分钟」。每个主睡眠周期只触发一次。这里的日程和起床信号均为虚构。', 'muted'))
        self.speak = QCheckBox('仅允许下一步使用默认晨报档朗读')
        self.hint = _label('', 'muted')
        controls.addWidget(self.speak)
        controls.addWidget(self.hint)
        self.events = _buttons(controls, _MORNING, self._simulate)
        controls.addWidget(_button('核对音箱与默认档', lambda: api.go('listen')))
        layout.addStretch()
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(lambda: self.speak.setChecked(False))
        self.speak.toggled.connect(self._consent)
        self.refresh({})

    def _consent(self, enabled):
        if enabled:
            self.timeout.start(30000)
        else:
            self.timeout.stop()

    def hideEvent(self, event):
        self.speak.setChecked(False)
        super().hideEvent(event)

    def _stop(self):
        self.speak.setChecked(False)
        self.api.send('playback/stop', {})

    def _simulate(self, kind):
        if self.pending or not self.snapshot:
            return
        allow = self.speak.isChecked() and self.speak.isEnabled() and self.isVisible()
        self.speak.setChecked(False)
        self.pending = True
        self.refresh(self.snapshot)
        body = {'speak': allow}
        if kind:
            body['kind'] = kind
        self.api.send('events' if kind else 'morning/replay', body, done=self._finish)

    def _finish(self, _result):
        self.pending = False
        self.refresh(self.snapshot)

    def refresh(self, state):
        m, a = state.get('morning'), state.get('audio')
        guard = state.get('senses') or {}
        blocked = guard.get('guest') or guard.get('privacy')
        visible = bool(m and a and not blocked)
        self.warning.setVisible(not visible)
        self.content.setVisible(visible)
        if not visible:
            self.warning.setText('隐私或访客模式已暂停晨报演练。' if blocked else '主机未连接，晨报演练已暂停。')
            self.snapshot = {}
            self.output_key = None
            self.speak.setChecked(False)
            self.speak.setEnabled(False)
            for widget in (self.time, self.status, self.reason, self.report, self.outcome, self.hint, self.delivery):
                widget.clear()
            return
        self.snapshot = state
        self.time.setText(f"模拟时钟　{_when(m['now'])}　 · 　{m['cycle']}")
        self.status.setText(m['state'])
        self.reason.setText(m['reason'])
        self.report.setText(('本次晨报' if m['delivery_id'] else '晨报预览') + '　' + m['text'])
        result = _OUTCOMES.get(m['outcome'], '尚未投递')
        self.outcome.setText(('模拟音箱，不会出声　·　' if state.get('demo') else '') + result)
        self.delivery.setText(f"投递　{m['delivery_id'] or '无'}\n会话　{m['conversation_id'] or '无'}")
        active = a['playback']['state'] in ('starting', 'queued', 'playing')
        profile = a['default_profile']
        key = (state.get('epoch'), state.get('device_id'), a['voice'], a['volume'], profile,
               a.get('calibrated_at'), m['cycle'], m['now'], m['delivery_id'])
        available = not (self.pending or active or state.get('speech', {}).get('active'))
        can_speak = bool(available and profile and profile == a['profile'] and a['saved'] and a['ready'])
        if not can_speak or self.output_key != key:
            self.speak.setChecked(False)
        self.output_key = key
        self.speak.setEnabled(can_speak)
        if can_speak:
            hint = f"默认档「{_PROFILES[profile]}」 · {a['voice']} · {a['volume']}%。勾选仅在 30 秒内对下一步有效。"
        else:
            hint = '默认只显示文字。请先在「声音与手机」试听、保存并指定默认晨报档，再结束试听或语音。'
        self.hint.setText(hint)
        self.replay.setEnabled(available and m['can_replay'])
        self.stop.setEnabled(active or self.pending)
        for button in self.events.values():
            button.setEnabled(available)


class _ObservationPage(QWidget):
    """All changes go to the owner's authenticated host, including privacy."""

    def __init__(self, api):
        super().__init__()
        self.api = api
        self.view = {}
        self.pending = False
        self.layout_root = QVBoxLayout(self)
        self.layout_root.setContentsMargins(0, 0, 0, 0)
        self.layout_root.setSpacing(14)
        guard = _card(self.layout_root, '隐私与访客')
        self.guard = guard.parentWidget()
        guard.addWidget(_label('影响当前 Halo 会话。开启后停止播放，取消前台语音并撤销手机配对。退出模式不会接入真实设备。', 'muted'))
        self.toggles = {k: _button('', partial(self._toggle, k)) for k in ('privacy', 'guest')}
        _row(guard, *self.toggles.values())
        self.message = _label('正在等待主机…', 'muted')
        self.layout_root.addWidget(self.message)
        self.content = QWidget()
        self.layout_root.addWidget(self.content)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(14)
        self.scopes = _card(self.layout_root)
        access = _fold(self.scopes, '接入前核对范围 · 全部未授权')
        access.addWidget(_label('真实接入前需逐项确认目标、读取范围、授权期限与撤销方式。', 'muted'))
        self.permissions = _label()
        access.addWidget(self.permissions)
        self.layout_root.addStretch()
        self.content.hide()
        self.guard.hide()
        self.scopes.parentWidget().hide()

    def _toggle(self, key):
        if self.view:
            self.act(key, enabled=not self.view[key])

    def act(self, action, **data):
        if not self.view or self.pending:
            return
        self.pending = True

        def complete(result):
            self.pending = False
            if self.view and result is not None and action != 'signal' and result.get('message'):
                self.api.notice(result['message'])
            if result is None and self.view and self.content.isEnabled():
                self.render(self.view)

        self.api.act('senses', action, data, done=complete)

    def refresh(self, state):
        v = state.get('senses') or {}
        available = bool(v.get('cameras'))
        paused = bool(v.get('privacy') or v.get('guest'))
        self.guard.setVisible(available and (paused or isinstance(self, HomePage)))
        self.message.setVisible(not available or paused)
        self.content.setVisible(available and not paused)
        self.content.setEnabled(available and not paused)
        self.scopes.parentWidget().setVisible(available)
        if not available:
            self.view = {}
            self.message.setText('未连接到已解锁的电脑主机。')
            return
        if v == self.view:
            return
        self.view = v
        self.permissions.setText('\n\n'.join(f'{key}　·　{condition}\n{scope}' for key, scope, condition in v['sources']))
        for key, button in self.toggles.items():
            button.setText(('退出' if v[key] else '开启') + ('隐私模式' if key == 'privacy' else '访客模式'))
        if paused:
            self.message.setText('感知已暂停。临时证据已清空。退出已开启的模式后可继续演练。')
        else:
            self.render(v)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'columns'):
            self.columns.setDirection(QBoxLayout.LeftToRight if event.size().width() >= 880 else QBoxLayout.TopToBottom)


class _Clock(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(180, 100)
        self.stamp = ''

    def paintEvent(self, event):
        if not self.stamp:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#99b9ad'), 1))
        p.drawArc(QRectF(9, 9, 162, 162), 0, 180 * 16)
        for tick in range(33):
            angle = tick * pi / 32
            radius = 71 if tick % 4 == 0 else 76
            p.drawLine(QPointF(90 - cos(angle)*81, 90 - sin(angle)*81),
                       QPointF(90 - cos(angle)*radius, 90 - sin(angle)*radius))
        minute = 60 * int(self.stamp[11:13]) + int(self.stamp[14:16])
        angle = minute * pi / 1440
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#eeaa60'))
        p.drawEllipse(QPointF(90 - cos(angle)*81, 90 - sin(angle)*81), 6, 6)
        p.setPen(QColor('#154f43'))
        font = QFont(self.font())
        font.setPixelSize(25)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(0, 40, 180, 34), Qt.AlignCenter, self.stamp[11:16])
        font.setPixelSize(12)
        font.setBold(False)
        p.setFont(font)
        p.drawText(QRectF(0, 75, 180, 20), Qt.AlignCenter, self.stamp[5:10] + ' · 模拟时钟')
        p.end()



class ScenesPage(_ObservationPage):
    """Context signals never request speech, even for a confirmed wake event."""

    def __init__(self, api):
        super().__init__(api)
        header = _card(self.body)
        summary = QHBoxLayout()
        self.clock = _Clock()
        summary.addWidget(self.clock)
        info = _column(summary)
        self.count = _label('', 'muted')
        self.status = _label('', 'title')
        self.detail = _label()
        for item in (self.count, self.status, self.detail):
            info.addWidget(item)
        header.addLayout(summary)
        header.addWidget(_label('只记录模拟信号，不会播放音频或发送通知。', 'muted'))
        self.columns = QBoxLayout(QBoxLayout.LeftToRight)
        self.columns.setSpacing(14)
        self.body.addLayout(self.columns)
        left, right = _column(self.columns), _column(self.columns)
        self.signals = {}
        wake = _card(left, '起床判断')
        wake.addWidget(_label('先点「持续离床」，再点「本人操作电脑」模拟自然醒。也可搭配闹钟停止。', 'muted'))
        self._signals(wake, ['alarm', 'activity', 'interaction', 'awake'])
        self.evidence = _label('', 'muted')
        self.brief = _label()
        wake.addWidget(self.evidence)
        wake.addWidget(self.brief)
        wake.addWidget(_button('新建主睡眠周期', partial(self._signal, 'next')))
        self._signals(_fold(wake, '其他信号与时间演练'), [
            'snooze', 'returned', 'pet', 'unlock', 'nap', 'skip', 'advance', 'night', 'midnight'])
        times = _fold(wake, '晨间窗口与休息日')
        self.times = {}
        self.saved_times = None
        for key, name in (('start', '开始'), ('end', '结束'), ('late', '晚睡时点')):
            entry = QTimeEdit()
            entry.setAccessibleName(name)
            entry.setDisplayFormat('HH:mm')
            entry.setMinimumHeight(34)
            self.times[key] = entry
            _row(times, _label(name), entry)
        self.schedule = _combo({'daily': '每天', 'weekday': '周一至周五'})
        _row(times, _label('开启日期'), self.schedule)
        times.addWidget(_button('保存观察时段', self._save))
        context = _card(right, '打扰判断')
        self.choices = {}
        for key, title, choices in (
            ('home', '所在位置', {'home': '已确认在家', 'away': '在外', 'unknown': '无法确认'}),
            ('scene', '模拟情境', {**SCENES, 'visitor': '模拟访客'}),
        ):
            menu = _combo(choices)
            menu.setAccessibleName(title)
            self.choices[key] = menu
            menu.activated.connect(partial(self._choose, key))
            _row(context, _label(title), menu)
        self.reminder = _label('', 'muted')
        context.addWidget(_button('模拟普通提醒到期', partial(self._signal, 'reminder'), 'primary'))
        context.addWidget(self.reminder)
        recent = _card(right, '最近的判断')
        self.history = _label()
        recent.addWidget(self.history)
        feed = _card(left, '模拟信息源')
        self.facts = _label()
        self.network = _button('', lambda: self._signal('network_loss' if self.view['network'] else 'network_back'))
        feed.addWidget(self.network)
        feed.addWidget(self.facts)
        self.feeds = ['sleep_end', 'health_copy', 'late_sync', 'weather', 'old_weather', 'calendar']
        self._signals(feed, self.feeds)

    def _signals(self, layout, names):
        labels = {**SIGNALS, 'activity': '持续离床 2 分钟', 'awake': '我起了'}
        self.signals.update(_buttons(layout, {k: labels[k] for k in names}, self._signal, 2))

    def _signal(self, kind):
        self.act('signal', kind=kind)

    def _choose(self, key, index):
        if self.pending:
            self.choices[key].setCurrentIndex(self.choices[key].findData(self.view[key]))
        else:
            self.act(key, value=self.choices[key].itemData(index))

    def _save(self):
        data = {k: w.time().toString('HH:mm') for k, w in self.times.items()}
        if data['start'] == data['end']:
            self.api.notice('晨间窗口不能为零，请重新选择结束时间。')
            return
        self.act('window', **data, schedule=self.schedule.currentData())

    def render(self, v):
        held = v['scene'] in HELD
        self.clock.stamp = v['now']
        self.clock.setAccessibleName('模拟时钟 ' + _when(v['now']))
        self.clock.update()
        self.status.setText(v['state'])
        self.detail.setText(v['reason'])
        self.count.setText(f"观察模式　·　周期 {v['cycle']}　·　已记录 {v['observations']} 次")
        for key, menu in self.choices.items():
            menu.setCurrentIndex(menu.findData(v[key]))
        for key, button in self.signals.items():
            button.setEnabled((not held or key in ('advance', 'midnight')) and
                              (v['network'] or key not in self.feeds))
        self.network.setEnabled(not held)
        self.network.setText('模拟断网' if v['network'] else '恢复模拟网络')
        self.evidence.setText('\n'.join(f"{SIGNALS[e['kind']]}　·　有效至 {e['expires_at'][11:16]}"
                                         for e in v['events']))
        self.evidence.setVisible(bool(v['events']))
        note = []
        if delivery := v['delivery']:
            note.extend(['本轮预览　·　' + ' + '.join(delivery['evidence']), delivery['text']])
        if v['late_note']:
            note.append('已记录晚睡观察，本周期不再追问。')
        self.brief.setText('\n'.join(note))
        self.brief.setVisible(bool(note))
        if r := v['reminder']:
            self.reminder.setText(f"提醒去向　·　{v['routes'][r['route']]}　·　有效至 {r['expires'][11:19]}")
        else:
            self.reminder.setText('模拟会议或对局，看看提醒何时会延后。')
        self.history.setText('\n'.join(e['at'][11:19] + '　 ' + e['text'] for e in v['history'][:5])
                             or '演练记录将在这里出现。')
        # Leave an unfinished edit alone when a sibling control changes the snapshot.
        saved = tuple(v[k] for k in (*self.times, 'schedule'))
        if saved != self.saved_times:
            self.saved_times = saved
            for k, entry in self.times.items():
                entry.setTime(QTime.fromString(v[k], 'HH:mm'))
            self.schedule.setCurrentIndex(self.schedule.findData(v['schedule']))
        facts = ['天气　未更新，晨报略去', '日程　无可用日程', '睡眠　未同步']
        if v['weather']:
            w = v['weather']['payload']
            facts[0] = f"天气　{w['place']} · {w['summary']} {w['degrees']} °{w['unit']}"
        if v['calendar']:
            c = v['calendar']['payload']
            facts[1] = f"日程　{c['title']} · {c['start'][11:16]}"
        if sleep := v['sleep_card']:
            expired = ' · 已过期' if sleep['expires_at'] <= v['now'] else ''
            facts[2] = f"睡眠　{sleep['observed_at'][5:10]} · {sleep['payload']['duration_s']//60} 分钟{expired}"
        self.facts.setText('\n'.join(facts))


class _Diagram(QWidget):
    """A labelled illustration of the synthetic bowl and zones, never video."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(142)
        self.camera = {}
        self.zones = {}

    def paintEvent(self, event):
        if not self.camera:
            return
        c, w, h = self.camera, self.width(), self.height()
        night = c['light'] == 'night'
        ink = QColor('#81dcc4' if night else '#15695b')
        background = QColor('#183740' if night else '#e2eee9')
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(background)
        p.drawRoundedRect(QRectF(0, 0, w, h), 12, 12)
        p.setPen(QColor(56, 140, 118, 28))
        for x in range(14, w, 14):
            p.drawLine(x, 0, x, h)
        for y in range(28, h, 28):
            p.drawLine(0, y, w, y)
        p.setPen(QPen(ink, 1))
        center = QPointF(w / 2, h / 2)
        p.setBrush(QColor('#a2c5be' if night else '#f9fdfb'))
        p.drawEllipse(center, 48, 29)
        p.setBrush(background)
        p.drawEllipse(center, 36, 22)
        p.setFont(QFont(self.font().family(), 9))
        if c['result'] == '未知':
            p.drawText(self.rect(), Qt.AlignCenter, '？')
        p.drawText(QRectF(4, h-24, w-16, 18), Qt.AlignRight | Qt.AlignVCenter, '合成示意')
        p.setPen(QColor('#a97743'))
        p.setBrush(QColor('#e6b370'))
        for i in range({'足量': 19, '偏少': 5}.get(c['result'], 0)):
            point = center + QPointF(cos(i*2.39)*sqrt(i)*7, sin(i*2.39)*sqrt(i)*4)
            p.drawEllipse(point, 3.4, 3.4)
        p.setBrush(Qt.NoBrush)
        for key, style in (('area', Qt.DashLine), ('room_area', Qt.DotLine), ('mask', Qt.NoPen)):
            x, y, width, height = self.zones[key]
            rect = QRectF(w*x/100, h*y/100, w*width/100, h*height/100)
            p.setPen(QPen(ink, 2, style))
            if key == 'mask':
                p.setBrush(QColor(72, 88, 89, 188))
            elif key == 'room_area' and rect.width() > 70 and rect.height() >= 18:
                p.drawText(rect, Qt.AlignCenter, '房间活动区')
            p.drawRect(rect)
        p.end()



class _CameraPanel(QFrame):
    def __init__(self, page, slot):
        super().__init__()
        self.setObjectName('card')
        self.page, self.slot = page, slot
        self.saved_zones = None
        self.draft = _label('当前显示区域草稿。保存或撤销草稿后可继续取样。', 'muted')
        self.camera = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 18, 18, 18)
        box.setSpacing(10)
        self.heading = _label('', 'subtitle')
        self.diagram = _Diagram()
        self.summary = _label()
        self.tally = _label('', 'muted')
        self.alert = _label('', 'subtitle')
        for widget in (self.heading, self.diagram, self.summary, self.tally, self.alert):
            box.addWidget(widget)
        box.addWidget(self.draft)
        self.revert = _button('撤销区域草稿', lambda: self._load(self.saved_zones))
        box.addWidget(self.revert)
        self.samples = _buttons(box, _SAMPLES, partial(self._sample, 'sample'))
        self.toggle = _button('', self._channel)
        self.light = _button('', self._light)
        _row(box, self.toggle, self.light)
        self.last = _label('', 'muted')
        box.addWidget(self.last)
        room = _fold(box, '房间活动演练')
        self.activity = _label()
        room.addWidget(self.activity)
        labels = {'person': '区域变化', 'clear': '区域静止'}
        if slot == 'A':
            labels.update(bed_exit='持续离床', returned='回到床上')
        self.room = _buttons(room, labels, partial(self._sample, 'room'), 2)
        if slot == 'A':
            room.addWidget(_label('仅模拟持续离床会提供起床证据。在起床与情境页还需要另一类独立信号。', 'muted'))
            room.addWidget(_button('查看起床判断', lambda: page.api.go('scenes')))
        errors = _fold(box, '中断和异常演练')
        self.faults = _buttons(errors, _FAULTS, partial(self._sample, 'sample'), 2)
        edit = _fold(box, '区域、遮挡与明暗校准')
        edit.addWidget(_label('输入相对画面的百分比。绿色虚线为猫碗，点线为活动区，灰色为遮挡。', 'muted'))
        self.fields = {}
        for key, title in (('area', '猫碗观察框'), ('room_area', '房间活动区'), ('mask', '遮挡区')):
            edit.addWidget(_label(title, 'subtitle'))
            controls = []
            grid = QGridLayout()
            edit.addLayout(grid)
            for i, part in enumerate(('左边距', '上边距', '宽度', '高度')):
                spin = QSpinBox()
                spin.setRange(0 if i < 2 else 1, 100)
                spin.setAccessibleName(f'{slot} 路{title}{part}百分比')
                spin.setMinimumHeight(32)
                spin.valueChanged.connect(self._preview)
                controls.append(spin)
                grid.addWidget(_label(part, 'muted'), 0, i)
                grid.addWidget(spin, 1, i)
                grid.setColumnStretch(i, 1)
            self.fields[key] = controls
        self.form_hint = _label('', 'muted')
        edit.addWidget(self.form_hint)
        self.save = _button('保存区域', self._save, 'primary')
        self.preset = _button('填入示例框', self._preset)
        _row(edit, self.save, self.preset)
        self.calibration = {light: _button('', partial(self._calibrate, light)) for light in ('day', 'night')}
        _row(edit, *self.calibration.values())

    def _sample(self, action, name):
        self.page.act(action, slot=self.slot, sample=name)

    def _channel(self):
        self.page.act('channel', slot=self.slot, enabled=not self.camera['enabled'])

    def _light(self):
        light = 'night' if self.camera['light'] == 'day' else 'day'
        self.page.act('light', slot=self.slot, light=light)

    def _calibrate(self, light):
        self.page.act('calibrate', slot=self.slot, light=light)

    def _zones(self):
        return {key: [entry.value() for entry in fields] for key, fields in self.fields.items()}

    def _load(self, values):
        for key, fields in self.fields.items():
            for field, value in zip(fields, values[key]):
                with QSignalBlocker(field):
                    field.setValue(value)
        self._preview()

    def _preset(self):
        self._load(dict(area=BOWL, mask=MASK, room_area=ROOM))

    def _preview(self):
        zones = self._zones()
        changed = zones != self.saved_zones
        self.draft.setVisible(changed)
        self.revert.setVisible(changed)
        try:
            for values in zones.values():
                zone(values)
            valid = True
        except ValueError:
            valid = False
        if not valid:
            hint = '区域超出画面。左边距加宽度、上边距加高度均不能超过 100%。'
        elif changed:
            hint = '上图预览了草稿。保存后请分别校准白天和夜视。'
        else:
            hint = '校准只使用合成的空碗、偏少和足量样本。'
        self.form_hint.setText(hint)
        self.save.setEnabled(changed and valid)
        self.diagram.zones = zones
        self.diagram.update()
        # No samples should appear to have been evaluated on an uncommitted crop.
        active = self.camera.get('enabled', False) and not changed
        for button in (*self.samples.values(), *self.faults.values(), *self.calibration.values()):
            button.setEnabled(active)
        for button in self.room.values():
            button.setEnabled(active and self.page.view.get('scene') not in HELD | {'visitor'})

    def _save(self):
        self.page.act('zone', slot=self.slot, **self._zones())

    def render(self, cam):
        self.camera = self.diagram.camera = cam
        self.heading.setText(f"{self.slot}　{cam['name']}　·　模拟 {cam['status']}")
        self.diagram.setAccessibleName(f"{cam['name']}合成示意，当前结果{cam['result']}")
        self.summary.setText(f"{cam['result']}　·　{cam['reason']}")
        self.tally.setText(f"连续低量 {cam['streak']} / 3　 · 　提示 {cam['notices']} 次")
        self.alert.setVisible(cam['alert'])
        self.alert.setText(f"请检查猫粮。连续两次足量后解除，已见 {cam['filled']} 次。")
        self.toggle.setText('暂停本路' if cam['enabled'] else '恢复本路演练')
        self.light.setText('切换夜视' if cam['light'] == 'day' else '切换白天')
        self.light.setEnabled(cam['enabled'])
        self.last.setText('最后有效样本　' + _when(cam['valid']))
        self.activity.setText(cam['activity'])
        for key, item in self.calibration.items():
            item.setText(('白天' if key == 'day' else '夜视') +
                         (' · 已校准' if cam['refs'].get(key) else ' · 校准'))
        saved = {key: cam[key] for key in self.fields}
        if self.saved_zones != saved:
            self.saved_zones = saved
            self._load(saved)
        else:
            self._preview()


class HomePage(_ObservationPage):
    def __init__(self, api):
        super().__init__(api)
        info = _card(self.body)
        self.time = _label('', 'subtitle')
        info.addWidget(self.time)
        info.addWidget(_label('两路均为合成画面，未连接真实摄像头。取样推进模拟时钟 30 秒。连续三次清晰且偏少或空碗只提示一次，遮挡或断线会打断计数。', 'muted'))
        self.columns = QBoxLayout(QBoxLayout.LeftToRight)
        self.columns.setSpacing(14)
        self.body.addLayout(self.columns)
        self.cameras = {}
        for slot in ('A', 'B'):
            panel = _CameraPanel(self, slot)
            self.cameras[slot] = panel
            self.columns.addWidget(panel, 1, Qt.AlignTop)

    def render(self, v):
        self.time.setText('双路合成画面　·　模拟时间 ' + _when(v['now']))
        for slot, panel in self.cameras.items():
            panel.render(v['cameras'][slot])
