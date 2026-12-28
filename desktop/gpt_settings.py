"""Private desktop settings. Never fetch account details or open a link during refresh."""
from base64 import b64encode
import re

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QBoxLayout, QCheckBox, QLineEdit, QProgressBar, QSizePolicy, QWidget

from storage import protect
from .theme import button, card, label, layout, line


BILLING = "https://platform.openai.com/settings/organization/billing/credit-grants"


def _micros(text):
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", text):
        return None
    whole, _, fraction = text.partition(".")
    value = int(whole)*1_000_000 + int(fraction.ljust(6, "0"))
    return value if value < 2**53 else None


def _usd(value):
    if type(value) is not int or value < 0:
        return "未核对"
    whole, fraction = divmod(value, 1_000_000)
    digits = f"{fraction:06d}".rstrip("0").ljust(2, "0")
    return f"${whole:,}.{digits}"


class GPTPage(QWidget):
    def __init__(self, api):
        super().__init__()
        self.api = api
        self.view = {}
        self.serial = 0
        self.pending = False
        self.active = False
        outer = layout(self, gap=0)
        self.guard = label("连接主机后可查看设置。", "muted", wrap=True)
        self.guard.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.guard)
        self.panel = QWidget()
        outer.addWidget(self.panel)
        body = layout(self.panel, gap=14)

        budget = card(body)
        budget.setSpacing(9)
        self.status = label("", "title", wrap=True)
        self.local = button("切回本地", self._local)
        budget.addLayout(line((self.status, 1), self.local))
        self.detail = label("", "muted", wrap=True)
        self.ceiling = label("", "subtitle", wrap=True)
        self.usage = QProgressBar()
        self.usage.setRange(0, 1000)
        self.usage.setTextVisible(False)
        self.usage.setFixedHeight(7)
        self.usage.setAccessibleName("月度用量和预留占比")
        self.usage.setStyleSheet("""
            QProgressBar {background:#f0f0f3; border:none; border-radius:3px}
            QProgressBar::chunk {background:#34343a; border-radius:3px}
            QProgressBar[warning="true"]::chunk {background:#ba641d}
        """)
        self.breakdown = label("", "muted", wrap=True)
        self.balance_line = label("", wrap=True)
        for item in (self.detail, self.ceiling, self.usage, self.breakdown, self.balance_line):
            budget.addWidget(item)

        form = card(body)
        form.setSpacing(10)
        self.key_state = label("", "muted")
        form.addLayout(line(label("项目密钥", "subtitle"), None, self.key_state))
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setInputMethodHints(Qt.ImhSensitiveData | Qt.ImhHiddenText | Qt.ImhNoPredictiveText)
        self.key.setAccessibleName("OpenAI 项目 API 密钥")
        self.key.setDragEnabled(False)
        self.save = button("保存密钥", self._save)
        form.addLayout(line((self.key, 1), self.save))
        self.replace = QCheckBox("确认替换这台电脑上已保存的密钥")
        form.addWidget(self.replace)
        self.billing = button("官方账单 ↗", self._billing, "inline")
        self.billing.setToolTip(BILLING)
        self.provider=button("启用 GPT",self._provider,"primary")
        form.addLayout(line(self.billing,None,self.provider))
        self.policy=label("使用项目密钥和本机月预算，不自动充值。", "muted",wrap=True)
        form.addWidget(self.policy)
        self.details=button("用量与数据范围",self._details,"inline")
        self.details.setCheckable(True)
        budget.addLayout(line(self.details,None))
        self.terms=label("2026 年 12 月 $75，之后每月 $150。每轮文字和主动判断预留 $0.03，语音预留 $0.05。"
                         "缺少回执时保留该笔预留并暂停。文字问答附上最近最多 3 轮 GPT 对话，语音可附上上一轮回复。", "muted",wrap=True)
        budget.addWidget(self.terms)
        self.advanced=QWidget()
        advanced=layout(self.advanced,gap=8)
        body.addWidget(self.advanced)
        advanced.addLayout(line(label("手动核对余额", "subtitle"), None))
        self.amount = QLineEdit()
        self.amount.setAccessibleName("官方账户可用余额，美元")
        self.amount.setPlaceholderText("填入官方显示的可用余额")
        self.amount.setInputMethodHints(Qt.ImhFormattedNumbersOnly | Qt.ImhSensitiveData)
        advanced.addLayout(line((self.amount, 1), label("USD", "subtitle")))
        self.invalid = label("请输入非负美元金额，最多 6 位小数。", "muted", wrap=True)
        advanced.addWidget(self.invalid)
        advanced.addWidget(label("仅本次生效 10 分钟，过期后暂停。", "muted", wrap=True))
        self.confirmed = QCheckBox("已核对同一组织余额并关闭自动充值，\n确认 10 分钟内无到期或其他消费。")
        self.confirmed.setAccessibleName("已核对同一组织余额并关闭自动充值，确认 10 分钟内无到期或其他消费")
        self.confirmed.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.enable = button("启用 GPT", self._confirm, "primary")
        self.approval = line((self.confirmed, 1), self.enable)
        advanced.addLayout(self.approval)
        self._details()
        body.addStretch()

        self.key.textChanged.connect(self._key_changed)
        self.amount.textChanged.connect(self._amount_changed)
        self.confirmed.toggled.connect(self._controls)
        self.replace.toggled.connect(self._controls)
        self.panel.hide()
        self._controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        direction = QBoxLayout.TopToBottom if self.width() < 465 else QBoxLayout.LeftToRight
        self.approval.setDirection(direction)

    def hideEvent(self, event):
        self._reset()
        super().hideEvent(event)

    def _reset(self):
        self.serial += 1
        self.pending = False
        self._erase_inputs()

    def _erase_inputs(self):
        # setText clears QLineEdit's undo buffer as well as the visible contents.
        self.key.setText("")
        self.amount.setText("")
        self.replace.setChecked(False)
        self.confirmed.setChecked(False)

    def _key_changed(self):
        self.replace.setChecked(False)
        self.amount.setText("")
        self.confirmed.setChecked(False)
        self._controls()

    def _amount_changed(self):
        self.confirmed.setChecked(False)
        self._controls()

    def _controls(self):
        stored = self.view.get("has_key", False)
        editing = bool(self.key.text())
        allowed = bool(self.view) and not (self.pending or self.active or self.view.get("busy"))
        amount = _micros(self.amount.text())
        self.replace.setVisible(stored and editing)
        self.replace.setEnabled(allowed)
        self.key.setEnabled(allowed)
        self.save.setEnabled(allowed and editing and (not stored or self.replace.isChecked()))
        self.local.setEnabled(allowed and self.view.get("enabled", False))
        self.billing.setEnabled(allowed)
        self.provider.setEnabled(allowed and stored and not editing)
        self.provider.setVisible(not self.view.get("provider") or not self.view.get("ready"))
        self.provider.setText("恢复 GPT" if self.view.get("suspended") else "启用 GPT")
        self.details.setEnabled(allowed)
        self.amount.setEnabled(allowed and stored and not editing)
        self.invalid.setVisible(bool(self.amount.text()) and amount is None)
        can_confirm = allowed and stored and not editing and amount is not None
        self.confirmed.setEnabled(can_confirm)
        self.enable.setEnabled(can_confirm and self.confirmed.isChecked())

    def _provider(self):
        if self.isVisible() and self.provider.isEnabled():
            self._request("use_provider",{"confirmed":True})

    def _details(self):
        opened=self.details.isChecked()
        self.terms.setVisible(opened)
        self.breakdown.setVisible(opened)
        self.advanced.setVisible(opened)
        if not opened:
            self.amount.clear()
            self.confirmed.setChecked(False)

    def _billing(self):
        if self.isVisible() and self.billing.isEnabled():
            if not QDesktopServices.openUrl(QUrl(BILLING)):
                self.api.notice("无法打开官方账单，请在浏览器中核对后再继续。")

    def _save(self):
        if not self.isVisible() or not self.save.isEnabled():
            return
        key = self.key.text()
        self._erase_inputs()
        if not re.fullmatch(r"sk-[A-Za-z0-9_-]{1,4093}", key):
            self.api.notice("请核对项目密钥格式，不能含空白或控制字符。")
            return
        try:
            sealed = b64encode(protect(key.encode("ascii"))).decode("ascii")
        except (ValueError, OSError):
            self.api.notice("Windows 未能加密密钥，本次没有保存。")
            return
        self._request("save_key", {"sealed": sealed})

    def _confirm(self):
        if not self.isVisible() or not self.enable.isEnabled():
            return
        value = _micros(self.amount.text())
        if value is not None and self.confirmed.isChecked():
            self._request("confirm", {"balance": value, "confirmed": True})

    def _local(self):
        if self.isVisible() and self.local.isEnabled():
            self._request("close", {})

    def _request(self, action, data):
        self.pending = True
        self._erase_inputs()
        self._controls()
        version = self.serial

        def done(result):
            if version != self.serial:
                return
            self.pending = False
            self._controls()
            if result is None or not self.view or not self.isVisible():
                return
            if action == "save_key":
                self.api.notice("密钥已保存。")
                self.provider.setFocus()
            elif action == "confirm" and not self.view.get("ready"):
                self.api.notice(self.view.get("reason") or "GPT 已暂停，请核对余额和本月额度。")
            else:
                self.api.go("chat")

        self.api.act("gpt", action, data, done=done)

    def refresh(self, state):
        flags = state.get("speech", {})
        data = state.get("gpt", {})
        blocked = ""
        if not state:
            blocked = "主机未连接，已清空输入。"
        elif state.get("demo") or getattr(self.api, "demo", False):
            blocked = "无声演示仅使用本地模型，不读取密钥或付费账户。"
        elif state.get("role") != "desktop" or not flags or flags.get("guest") or flags.get("privacy"):
            blocked = "请在已解锁的电脑上退出隐私或访客模式后查看设置。"
        elif not data:
            blocked = "当前主机不支持 GPT 设置，请更新后重启主机。"
        elif data.get("limit") is None:
            blocked = data.get("reason") or "本机额度暂时无法核实。"
        if blocked:
            self.view = {}
            self._reset()
            self.panel.hide()
            self.guard.setText(blocked)
            self.guard.show()
            for field in (self.status, self.detail, self.ceiling, self.breakdown, self.balance_line, self.key_state):
                field.clear()
            self.usage.reset()
            self._controls()
            return
        self.guard.hide()
        self.panel.show()
        self.active = bool(flags.get("active") or state.get("writer", {}).get("busy"))
        # Never retain chat transcripts or speech jobs in the settings page.
        self.view = {k:data.get(k, False) for k in ("has_key", "busy", "enabled", "ready", "reason","provider","suspended")}
        busy = self.active or data.get("busy")
        enabled = data["enabled"]
        self.local.setVisible(enabled)
        self.status.setText("本地模式" if not enabled else "GPT 使用中" if data.get("busy")
                            else "GPT 已启用" if data["ready"] else "GPT 已暂停")
        detail = data.get("reason")
        if busy:
            detail = "请先结束当前通话或问答，再调整设置。"
        elif not enabled:
            detail = "切回本地会保留项目密钥。"
        elif data["ready"] and data.get("voice_ready"):
            detail = "GPT-5.4 mini  ·  Realtime"
        self.detail.setText(detail or "请核对账户状态。")
        limit = data["limit"]
        used = data["spent"] + data["reserved"]
        self.ceiling.setText(f"{data['month']}   ·   预算剩余 {_usd(data['remaining']//10000*10000 if data.get('remaining') is not None else None)} / {_usd(limit)}")
        if self.usage.property("warning") != data.get("warning", False):
            self.usage.setProperty("warning", data.get("warning", False))
            self.usage.style().unpolish(self.usage)
            self.usage.style().polish(self.usage)
        self.usage.setValue(min(1000, 1000*used//limit) if limit else 0)
        parts = data.get("by_kind", {})
        costs = (f"回执估算 {_usd(data['spent'])}（文字 {_usd(parts.get('text'))}    语音 {_usd(parts.get('voice'))}）"
                 f"   ·   预留 {_usd(data['reserved'])}")
        if data.get("uncertain"):
            costs += f"（含待核实 {_usd(data['uncertain'])}）"
        if data.get("warning"):
            costs += "    ·    用量与预留已达 80%"
        self.breakdown.setText(costs)
        balance = data["balance"]
        minutes, seconds = divmod(data["expires_in"], 60)
        self.balance_line.setText("账户可用余额未核对" if balance is None else
                                  f"手动核对后的可用上限 {_usd(balance)}    ·    {minutes:02}:{seconds:02} 后失效")
        self.balance_line.setVisible(not data.get("provider") and bool(enabled))
        self.policy.setVisible(not data.get("provider") or not enabled)
        stored = data["has_key"]
        self.key_state.setText("本机已保存" if stored else "尚未保存")
        self.key.setPlaceholderText("输入新密钥以替换" if stored else "粘贴 OpenAI API Key")
        self.save.setText("替换密钥" if stored else "保存密钥")
        self.enable.setText("手动启用")
        self._controls()
