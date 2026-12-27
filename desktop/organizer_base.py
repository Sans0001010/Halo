"""Plain Qt controls for local modules. Model strings never enter rich text."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)


def label(value="", kind="muted"):
    control = QLabel()
    control.setObjectName(kind)
    control.setTextFormat(Qt.TextFormat.PlainText)
    control.setWordWrap(True)
    control.setText(str(value))
    control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return control


def button(text, handler, kind=""):
    control = QPushButton(text)
    control.setObjectName(kind)
    control.setAutoDefault(False)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    control.setMinimumHeight(36)
    control.clicked.connect(lambda checked=False: handler())
    return control


def entry(hint, limit):
    line = QLineEdit()
    line.setMaxLength(limit)
    line.setPlaceholderText(hint)
    line.setAccessibleName(hint)
    line.setMinimumWidth(0)
    line.setMinimumHeight(36)
    line.setClearButtonEnabled(True)
    return line


def choose(name, values, current=None):
    control = QComboBox()
    control.setAccessibleName(name)
    control.setMinimumHeight(36)
    control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    control.setMinimumContentsLength(5)
    for key, value in values.items():
        control.addItem(value, key)
    if current in values:
        control.setCurrentIndex(list(values).index(current))
    return control


def row(*parts):
    result = QHBoxLayout()
    result.setSpacing(8)
    for part in parts:
        if part is None:
            result.addStretch(1)
        elif isinstance(part, tuple):
            result.addWidget(*part)
        else:
            result.addWidget(part)
    return result


def card(layout, title=None):
    box = QFrame()
    box.setObjectName("card")
    body = QVBoxLayout(box)
    body.setSpacing(12)
    body.setContentsMargins(20, 17, 20, 18)
    if title:
        body.addWidget(label(title, "subtitle"))
    layout.addWidget(box)
    return body


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if widget := item.widget():
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif child := item.layout():
            clear(child)


class Tiles(QWidget):
    """Flow short controls into equally sized columns without losing focus on resize."""
    def __init__(self, controls, cell=130, columns=5):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.cell = cell
        self.controls = controls
        self.columns = columns
        self.count = 0
        self.arrange(320)

    def arrange(self, width):
        n = min(max(1, width // self.cell), self.columns, len(self.controls))
        if n == self.count:
            return
        for i in range(self.count):
            self.grid.setColumnStretch(i, 0)
        for control in self.controls:
            self.grid.removeWidget(control)
        for i, control in enumerate(self.controls):
            self.grid.addWidget(control, i // n, i % n)
        for i in range(n):
            self.grid.setColumnStretch(i, 1)
        self.count = n
        self.grid.invalidate()
        self.setMinimumHeight(self.grid.minimumSize().height())
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange(event.size().width())


def field(title, editor):
    group = QWidget()
    layout = QVBoxLayout(group)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(5)
    caption = label(title)
    caption.setBuddy(editor)
    layout.addWidget(caption)
    layout.addWidget(editor)
    return group


class ModulePage(QWidget):
    area = "life"

    def __init__(self, api):
        super().__init__()
        self.api = api
        self.view = None
        self.epoch = None
        self.busy = False
        self.generation = 0
        self.stack = QVBoxLayout(self)
        self.stack.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.stack.setSpacing(14)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.hidden_note = label("当前会话无法显示私人内容。")
        self.stack.addWidget(self.hidden_note)
        self.container = QWidget()
        self.body = QVBoxLayout(self.container)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(14)
        self.stack.addWidget(self.container)
        self.container.hide()

    def refresh(self, state):
        data = (state or {}).get(self.area)
        usable = (state.get("role") == "desktop" and not state.get("speech", {}).get("guest")
                  and bool(data) and not data.get("guest")) if state else False
        if usable:
            usable = "catalog" in data if self.area == "platform" else "modules" in data
        if not usable:
            if self.view is not None:
                self.generation += 1
                self.busy = False
                self.close_dialogs()
                self.view = None
                self.epoch = None
                self.container.hide()
                self.hidden_note.show()
                self.reset()
            return
        initial = self.view is None
        if state.get("epoch") != self.epoch:
            self.close_dialogs()
        self.epoch = state.get("epoch")
        if initial or data != self.view:
            self.view = data
            self.paint_state(initial)
        if initial:
            self.hidden_note.hide()
            self.container.show()

    def close_dialogs(self):
        for dialog in self.findChildren(QDialog):
            dialog.reject()

    def hideEvent(self, event):
        self.close_dialogs()
        super().hideEvent(event)

    def send(self, action, values=None, done=None):
        if self.view is None:
            return
        if self.busy:
            self.api.notice("正在处理上一项，请稍候。")
            return
        self.busy = True
        generation = self.generation

        def result(reply):
            if self.view is None or generation != self.generation:
                return
            self.busy = False
            if reply is None:
                return
            if done:
                done(reply)
            elif message := (reply.get("message") or reply.get("reply")):
                self.api.notice(message)

        self.api.act(self.area, action, values or {}, done=result)
