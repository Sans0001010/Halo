"""Native, owner-only controls for proactive contact and individual memories."""
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QCheckBox, QDialog, QFrame, QSizePolicy, QWidget

from .theme import button, card, erase, label, layout, line, scroll


_OPTIONS = {
    "enabled": ("主动联系", "关闭后仍可查看待办。"),
    "notifications": ("Windows 通知", "静音显示，不带任务正文。"),
    "voice": ("语音提醒", "仅在白天使用你已试听并保存的音箱。"),
    "context": ("电脑使用状态", "判断应用类别、全屏和空闲时长，不读取屏幕或按键。"),
    "checkins": ("日间问候", "每天最多两次，忙碌时暂缓。"),
    "smart": ("让 GPT 决定何时聊天", "关窗后也可判断。仅使用概括状态、互动统计和允许分享的记忆。"),
    "tools": ("GPT 工具与记忆", "待办和记忆的操作建议需要你确认。"),
    "weather": ("在线天气", "查询时向 Open-Meteo 提供城市或粗略坐标。"),
    "location": ("使用 Windows 定位", "仅在问天气且未指定城市时读取，精度约 10 公里。"),
}


class _Switch(QCheckBox):
    def __init__(self, name):
        super().__init__()
        self.setFixedSize(46, 28)
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor("#202023") if self.hasFocus() else Qt.NoPen)
        painter.setBrush(QColor("#246952" if self.isChecked() else "#a5a6ae")
                         if self.isEnabled() else QColor("#d8d8de"))
        painter.drawRoundedRect(QRectF(2, 2, 42, 24), 12, 12)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(23 if self.isChecked() else 5, 5, 18, 18))


def _text(value="", kind="muted"):
    item = label(value, kind, wrap=True)
    item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return item


def _rule(parent):
    divider = QFrame()
    divider.setFixedHeight(1)
    divider.setStyleSheet("background:#ededf1; border:none")
    parent.addWidget(divider)


class _Review(QDialog):
    """Bind consent to the visible text, version and purpose; no default approval."""
    def __init__(self, owner, row, reply, ticket):
        super().__init__(owner)
        self.row = row.copy()
        self.ticket = ticket
        self.setWindowTitle("核对遗忘范围" if ticket else "核对 GPT 使用范围")
        self.resize(max(315, min(455, owner.width()-16)), 325)
        body = layout(self, pad=20, gap=12)
        body.addWidget(label("忘记这条记忆？" if ticket else "允许 GPT 使用这条记忆？", "title"))
        content = QWidget()
        description = layout(content, gap=10)
        self.content = _text(row["text"], "subtitle")
        description.addWidget(self.content)
        description.addWidget(_text(reply.removesuffix("\n\n"+row["text"])))
        description.addStretch()
        body.addWidget(scroll(content), 1)
        cancel = button("取消", self.reject)
        self.approve = button("确认忘记" if ticket else "同意分享", self.accept,
                              "danger" if ticket else "primary")
        for action in (self.approve, cancel):
            action.setAutoDefault(False)
            action.setDefault(False)
        body.addLayout(line(None, cancel, self.approve))
        cancel.setFocus()
        QTimer.singleShot(60_000, self, self.reject)


class SettingsPage(QWidget):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.options = {}
        self.memories = []
        self.toggles = {}
        self.buttons = {}
        self.review = None
        self.pending = False
        self.epoch = None
        self.demo = False
        self.output_reason = ""
        self.gpt_busy = False
        self.generation = 0
        outer = layout(self, gap=0)
        self.guard = _text("连接主机后可调整设置。")
        self.guard.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.guard)
        self.panel = QWidget()
        outer.addWidget(self.panel)
        column = layout(self.panel, gap=14)
        header = card(column)
        header.setSpacing(9)
        self._option(header, "enabled")
        _rule(header)
        self.situation = _text("", "subtitle")
        self.reason, self.speaker = _text(), _text()
        header.addWidget(self.situation)
        header.addWidget(self.reason)
        header.addWidget(self.speaker)
        self.demo_note = _text("无声演示不读取电脑状态，不启用系统通知、语音提醒、日间问候或记忆分享。")
        header.addWidget(self.demo_note)

        grants = card(column, "联系偏好")
        grants.setSpacing(10)
        for key in tuple(_OPTIONS)[1:]:
            if key=="tools":
                grants=card(column,"数据与服务")
            self._option(grants, key)
        delivery = card(column)
        self.test_notice = button("测试通知", self._test_notice, "inline")
        self.history = button("联系记录",self._history,"inline")
        self.history.setCheckable(True)
        delivery.addLayout(line(self.history,None,self.test_notice))
        self.log = _text()
        self.log.hide()
        delivery.addWidget(self.log)
        memory = card(column, "长期记忆")
        memory.addWidget(_text("在聊天里说「记住……」即可添加，默认仅在本机保存。"))
        self.rows = layout(gap=12)
        memory.addLayout(self.rows)
        column.addStretch()
        self.panel.hide()
        self._controls()

    def _history(self):
        self.log.setVisible(self.history.isChecked())

    def _option(self, parent, key):
        name, detail = _OPTIONS[key]
        toggle = self.toggles[key] = _Switch(name)
        toggle.setAccessibleDescription(detail)
        toggle.clicked.connect(lambda value, k=key:self._toggle(k, value))
        start = layout(gap=3)
        start.addWidget(_text(name, "title" if key == "enabled" else "subtitle"))
        start.addWidget(_text(detail))
        row = layout(h=True, gap=14)
        row.addLayout(start, 1)
        row.addWidget(toggle)
        parent.addLayout(row)

    def hideEvent(self, event):
        self._cancel()
        super().hideEvent(event)

    def _cancel(self):
        self.generation += 1
        self.pending = False
        if self.review:
            self.review.reject()

    def _allowed(self):
        return bool(self.options and self.isVisible() and not self.pending and not self.review)

    def _controls(self):
        active = bool(self.options and not self.pending and not self.review)
        for key, toggle in self.toggles.items():
            selected = self.options.get(key, False)
            toggle.setChecked(selected)
            reason = ""
            if self.demo and key in ("notifications", "context", "voice", "checkins","smart","weather","location"):
                reason = "演示模式下不可用。"
            elif key=="smart" and not selected and not self.options.get("checkins"):
                reason="请先开启日间问候。"
            elif key=="location" and not selected and not self.options.get("weather"):
                reason="请先开启在线天气。"
            elif key in ("voice", "checkins") and not selected:
                if not self.options.get("context"):
                    reason = "请先授权电脑使用状态。"
                elif key == "voice" and self.output_reason:
                    reason = self.output_reason
            toggle.setEnabled(active and not reason)
            toggle.setToolTip(reason or ("关闭" if selected else "开启") + _OPTIONS[key][0])
        testing = active and not self.demo and self.options.get("enabled") and self.options.get("notifications")
        self.test_notice.setEnabled(bool(testing))
        self.test_notice.setToolTip("只发送一次通用静音通知。" if testing else
                                    "请先在个人模式开启主动联系和 Windows 静音通知。")
        for share, forget in self.buttons.values():
            share.setEnabled(active and not self.demo and not self.gpt_busy)
            forget.setEnabled(active and not self.gpt_busy)
            hint = "请等待 GPT 完成本轮回答。" if self.gpt_busy else ""
            share.setToolTip("演示模式不可分享。" if self.demo else hint)
            forget.setToolTip(hint)

    def _send(self, action, data=None, done=None):
        if not self._allowed():
            return
        self.pending = True
        self._controls()
        version = self.generation

        def finished(result):
            if version != self.generation:
                return
            self.pending = False
            self._controls()
            if result is None or not self._allowed():
                return
            if done:
                done(result)
            elif note := result.get("reply") or result.get("message"):
                self.api.notice(note)

        self.api.act("attention", action, data or {}, done=finished)

    def _toggle(self, key, checked):
        control = self.toggles[key]
        control.setChecked(self.options.get(key, False))
        if control.isEnabled() and self._allowed():
            if checked and key=="smart":
                from PySide6.QtWidgets import QMessageBox
                ok=QMessageBox.question(self,"开启 GPT 主动聊天？",
                    "关窗后也可向 OpenAI 发送时段、前台类别、空闲程度、近 14 天互动统计、近期话题类别和已分享的记忆。"
                    "不附带原始聊天、窗口标题、位置或待办。每天最多判断 12 次，每次预留 $0.03，计入月预算。",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
                if ok!=QMessageBox.Yes or not self._allowed():
                    return
            self._send("set", {"key":key, "value":checked})

    def _test_notice(self):
        if self.test_notice.isEnabled():
            self._send("test_notice")

    def _render_memories(self):
        self.buttons.clear()
        erase(self.rows)
        if not self.memories:
            self.rows.addWidget(_text("还没有长期记忆。"))
        for row in self.memories:
            _rule(self.rows)
            self.rows.addWidget(_text(row["text"], "subtitle"))
            share = button("停止分享" if row["shared"] else "允许 GPT 使用",
                           lambda r=row:self._share(r), "inline")
            forget = button("忘记", lambda r=row:self._preview(r), "inline")
            share.setAccessibleName(f"更改第 {row['version']} 版记忆分享范围")
            self.buttons[row["id"]] = share, forget
            state = "已允许 GPT" if row["shared"] else "仅本机"
            self.rows.addLayout(line((_text(f"{state} · 第 {row['version']} 版"), 1), share, forget))

    def _share(self, row):
        if self.demo or self.gpt_busy or not self._allowed() or row not in self.memories:
            return
        if row["shared"]:
            self._send("share", dict(id=row["id"], version=row["version"], enabled=False))
        else:
            self._review(row, "确认后，GPT 文字问答和已开启的主动判断可以把这条内容发送给 OpenAI。"
                         "你可以随时停止分享，已发送的内容无法通过此开关撤回。")

    def _preview(self, row):
        if row not in self.memories:
            return

        def show(result):
            ticket, reply = result.get("ticket"), result.get("reply")
            if not (isinstance(ticket, str) and ticket and isinstance(reply, str) and reply):
                self.api.notice("未能核对遗忘范围，请稍后重试。")
                return
            self._review(row, reply, ticket)

        self._send("preview", dict(id=row["id"], version=row["version"]), show)

    def _review(self, row, explanation, ticket=None):
        if not self._allowed() or row not in self.memories:
            return
        self.review = dialog = _Review(self, row, explanation, ticket)
        self._controls()
        version = self.generation

        def finished(code):
            if self.review is not dialog:
                return
            self.review = None
            dialog.deleteLater()
            self._controls()
            if (code != QDialog.Accepted or version != self.generation or
                    row not in self.memories or not self._allowed()):
                return
            data = dict(id=row["id"], version=row["version"])
            if ticket:
                self._send("forget", dict(data, ticket=ticket, confirmed=True))
            else:
                self._send("share", dict(data, enabled=True))

        dialog.finished.connect(finished)
        dialog.open()

    def refresh(self, state):
        flags = state.get("speech", {})
        info = state.get("attention", {})
        if (state.get("role") != "desktop" or not info or not info.get("options") or
                flags.get("privacy") or flags.get("guest")):
            self._cancel()
            self.panel.hide()
            self.options = {}
            self.output_reason = ""
            self.epoch = None
            self.memories = []
            self.buttons.clear()
            erase(self.rows)
            for item in (self.log, self.situation, self.reason, self.speaker):
                item.clear()
            self.guard.setText("当前无法查看主动联系与记忆。请确认主机已连接，且已退出访客或隐私模式。")
            self.guard.show()
            self._controls()
            return
        demo = bool(state.get("demo") or getattr(self.api, "demo", False))
        self.gpt_busy = bool(state.get("gpt", {}).get("busy"))
        if state.get("epoch") != self.epoch or self.demo != demo:
            self._cancel()
            self.epoch = state.get("epoch")
        elif self.gpt_busy and self.review:
            self.review.reject()
        self.demo = demo
        self.options = info["options"].copy()
        self.output_reason = info.get("speaker", "")
        self.guard.hide()
        self.panel.show()
        self.demo_note.setVisible(self.demo)
        self.situation.setText( (info.get("situation") or "尚未判断"))
        self.reason.setText(info.get("reason") or "暂无情境信息。")
        self.speaker.setVisible(not self.demo and self.options.get("voice",False) and bool(self.output_reason))
        if not self.options.get("context"):
            self.speaker.setText("启用语音提醒和日间问候前，请先授权电脑使用状态。")
        else:
            self.speaker.setText(self.output_reason or "已确认的音箱可用。")
        history = info.get("log", [])
        self.log.setText("\n".join(f"{entry['at']}    {entry['detail']}" for entry in history[:5])
                         or "还没有投递记录。")
        rows = info.get("memories", [])
        if rows != self.memories or not self.rows.count():
            self.memories = [dict(r) for r in rows]
            if self.review and self.review.row not in self.memories:
                self.review.reject()
            self._render_memories()
        self._controls()
