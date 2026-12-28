"""Native, owner-only controls for proactive contact and individual memories."""
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QCheckBox, QDialog, QFrame, QSizePolicy, QWidget

from .theme import button, card, erase, label, layout, line, scroll


_OPTIONS = {
    "enabled": ("主动联系", "总开关控制主动提醒和问候。关闭后仍可手动查看待办。"),
    "notifications": ("Windows 静音通知", "只显示通用提示。点击通知回到 Halo 查看，系统勿扰设置可能阻止显示。"),
    "context": ("电脑使用状态", "在本机读取前台应用名称、全屏状态和距上次输入的时间。不读取屏幕或按键内容。"),
    "voice": ("语音提醒", "仅 08:00 至 23:00、判断你在电脑前且已确认音箱时播放通用短句。不会修改系统音量或解除静音。"),
    "checkins": ("日间问候", "需先允许判断电脑状态。在本机结合当前状态和目标发起话题，每天最多 2 次。"),
    "tools": ("GPT 文字工具", "仅在你发送 GPT 文字时附上可用工具名。写入前另行确认，不会在后台自动调用云端。"),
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

        grants = card(column, "授权范围")
        grants.setSpacing(10)
        for key in tuple(_OPTIONS)[1:]:
            self._option(grants, key)
        delivery = card(column)
        self.test_notice = button("测试静音通知", self._test_notice, "inline")
        delivery.addLayout(line(label("最近投递", "title"), None, self.test_notice))
        self.log = _text()
        delivery.addWidget(self.log)
        memory = card(column, "长期记忆")
        memory.addWidget(_text("在对话中说「记住我喜欢……」即可添加。每条默认仅保存在本机，分享前会单独向你确认。"))
        self.rows = layout(gap=12)
        memory.addLayout(self.rows)
        column.addStretch()
        self.panel.hide()
        self._controls()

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
            if self.demo and key in ("notifications", "context", "voice", "checkins"):
                reason = "演示模式下不可用。"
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
            self._review(row, "确认后，今后的 GPT 问答可将这条内容发送给 OpenAI 辅助回答。"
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
        self.situation.setText("当前情境    " + (info.get("situation") or "尚未判断"))
        self.reason.setText(info.get("reason") or "暂无情境信息。")
        self.speaker.setVisible(not self.demo)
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
