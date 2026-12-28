"""Qt task manager opened from the conversation sidebar."""
from datetime import datetime
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QLineEdit, QWidget

from .theme import button, erase, label, layout, line, scroll


class _ReminderMenu(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        # A borderless drop-down loses its native indicator in some Qt styles.
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#686868' if self.isEnabled() else '#b0b0b0'), 1.5))
        x, y = self.width() - 16, self.height() // 2
        p.drawLine(x - 4, y - 2, x, y + 2)
        p.drawLine(x, y + 2, x + 4, y - 2)
        p.end()


def _task_note(task):
    pieces = ['演示'] if task.get('sample') else []
    pieces.append(task['label'])
    repeat=task.get("repeat")
    if repeat in ("weekdays","daily"):
        pieces.append("每天" if repeat=="daily" else "周一至周五")
    elif repeat=="interval":
        pieces.append(f"每 {task['interval']//60} 分钟")
    condition=task.get("condition")
    if condition in ("idle","game_end") and not task.get("attempts") and not task.get("reminder"):
        pieces.append("等游戏离开前台" if condition=="game_end" else "等到空闲")
    elif task.get('due'):
        due = datetime.fromisoformat(task['due'])
        pieces.append(due.strftime('%m 月 %d 日 %H:%M') + ' 提醒')
    if task.get('reminder'):
        pieces.append(task['reminder'])
    return '   ·   '.join(pieces)


class TodayPage(QWidget):
    """Only the task-specific slice of the owner snapshot belongs on this page."""

    def __init__(self, api):
        super().__init__()
        self.api = api
        self.view = {}
        self._generation = 0
        self._adding = False
        self.setObjectName('taskSheet')
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet("""
            QWidget#taskSheet { background:white; }
            QLabel#taskCount { font-size:18px; font-weight:600; color:#1f1f1f; }
            QLabel#taskTitle { font-size:15px; font-weight:500; color:#202020; }
            QLabel#muted { color:#6b6b6b; }
            QFrame#taskDivider { background:#ededed; border:0; }
            QLineEdit,QComboBox { background:white; border:1px solid #dedede; color:#202020;
                border-radius:11px; padding:8px 10px; selection-background-color:#292929; }
            QLineEdit:focus,QComboBox:focus { border:1px solid #777; }
            QComboBox::drop-down { border:none; width:22px; }
            QCheckBox { color:#515151; }
            QPushButton { background:#f4f4f4; color:#2a2a2a; padding:7px 13px; border-radius:10px; }
            QPushButton#action { background:transparent; font-size:13px; padding:5px 8px; }
            QPushButton#finish { background:#f4f4f4; font-size:13px; padding:5px 12px; }
            QPushButton:hover,QPushButton#action:hover,QPushButton#finish:hover { background:#eaeaea; }
            QPushButton#primary { background:#202020; color:white; padding:9px 19px; }
            QPushButton#primary:hover { background:#393939; }
            QPushButton:focus { border:1px solid #888; }
            QPushButton:disabled,QPushButton#primary:disabled { background:#f5f5f5; color:#909090; }
        """)
        outer = layout(self, h=True, pad=14, gap=0)
        self.guard = label('', 'muted', wrap=True)
        self.guard.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.guard, 1)
        self.panel = QWidget()
        self.panel.setMaximumWidth(840)
        outer.addWidget(self.panel, 1)
        top = layout(self.panel, gap=15)
        self.count = label('', 'taskCount')
        self.past = QCheckBox('显示已处理')
        self.past.toggled.connect(self.rebuild)
        self.quiet = button('今天别催', self._toggle_quiet)
        top.addLayout(line(self.count, None, self.past, self.quiet, gap=16))

        self.task = QLineEdit()
        self.task.setAccessibleName('新待办')
        self.task.setPlaceholderText('添加一件待办…')
        self.task.setMaxLength(100)
        self.task.setClearButtonEnabled(True)
        self.task.returnPressed.connect(self.create_task)
        self.remind = _ReminderMenu()
        self.remind.setMinimumWidth(124)
        self.remind.setAccessibleName('新待办的提醒时间')
        for minute in (0, 5, 10, 15, 30, 60):
            self.remind.addItem(f'{minute} 分钟后' if minute else '不提醒', minute)
        self.add = button('添加', self.create_task, 'primary')
        self.task.textChanged.connect(self._update_add)
        top.addLayout(line((self.task, 1), self.remind, self.add, gap=10))
        self.info = label('', 'muted', wrap=True)
        top.addWidget(self.info)

        self.rows = QWidget()
        self.entries = layout(self.rows, gap=0)
        box = scroll(self.rows)
        box.setMinimumHeight(175)
        top.addWidget(box, 1)
        self.refresh({})

    def _update_add(self):
        self.add.setEnabled(not self._adding and self.task.isEnabled() and bool(self.task.text().strip()))

    def _toggle_quiet(self):
        if self.view:
            self.api.act('life', 'quiet', {'enabled': not self.view['day_quiet']})

    def create_task(self):
        title = self.task.text().strip()
        if not title or not self.view or not self.task.isEnabled() or self._adding:
            return
        generation = self._generation
        minutes = self.remind.currentData()
        self._adding = True
        self._update_add()

        def added(result):
            if generation != self._generation:
                return
            self._adding = False
            if result is not None and self.task.text().strip() == title and self.remind.currentData() == minutes:
                self.task.clear()
                self.remind.setCurrentIndex(0)
                self.task.setFocus()
            self._update_add()

        self.api.act('life', 'add', {'title': title, 'minutes': minutes}, done=added)

    def _transition(self, task_id, version, state):
        if any(t['active'] and t['id'] == task_id and t['version'] == version
               for t in self.view.get('tasks', ())):
            self.api.act('life', 'task', dict(id=task_id, version=version, state=state))

    def _row(self, item):
        divider = QFrame()
        divider.setObjectName('taskDivider')
        divider.setFixedHeight(1)
        self.entries.addWidget(divider)
        box = QWidget()
        row = layout(box, h=True, gap=12)
        row.setContentsMargins(1, 15, 4, 15)
        details = layout(gap=4)
        # Allow long unbroken identifiers to wrap without changing the stored title.
        text = re.sub(r'([!-~]{10})(?=[!-~])', r'\1' + '\u200b', item['title'])
        title = label(text, 'taskTitle' if item['active'] else 'muted', wrap=True)
        details.addWidget(title)
        details.addWidget(label(_task_note(item), 'muted', wrap=True))
        row.addLayout(details, 1)
        if item['active']:
            for key, name in (('doing', '开始'), ('later', '稍后 10 分钟'), ('cancel', '取消'), ('done', '完成')):
                if key == 'doing' and item['state'] == 'doing':
                    continue
                action = button(name, lambda k=key, i=item['id'], v=item['version']: self._transition(i, v, k),
                                'finish' if key == 'done' else 'action')
                action.setAccessibleName(name + '待办 ' + item['title'])
                row.addWidget(action)
        self.entries.addWidget(box)

    def rebuild(self):
        erase(self.entries)
        if not self.view:
            return
        tasks = self.view['tasks']
        todo = [item for item in tasks if item['active']]
        past = [item for item in tasks if not item['active']]
        for task in todo:
            self._row(task)
        if not todo:
            self.entries.addSpacing(18)
            self.entries.addWidget(label('暂无待办。', 'muted'))
        if past and self.past.isChecked():
            self.entries.addSpacing(20)
            self.entries.addWidget(label(f'已处理  ·  {len(past)} 项', 'muted'))
            self.entries.addSpacing(9)
            for task in reversed(past):
                self._row(task)
        self.entries.addStretch()

    def refresh(self, state):
        life = state.get('life') or {}
        guest = life.get('guest') or state.get('speech', {}).get('guest')
        hidden = bool(not life or guest)
        self.guard.setVisible(hidden)
        self.panel.setVisible(not hidden)
        self.panel.setEnabled(not hidden)
        if hidden:
            self._generation += 1
            self._adding = False
            self.view = {}
            self.task.clear()
            self.remind.setCurrentIndex(0)
            self.past.setChecked(False)
            self.guard.setText('访客模式已隐藏待办。' if guest else '等待连接到已解锁的电脑。')
            self.count.clear()
            self.info.clear()
            self.rebuild()
            return

        tasks = life.get('tasks', [])
        changed = self.view.get('tasks') != tasks
        self.view = {'tasks': tasks, 'day_quiet': bool(life.get('day_quiet'))}
        paused = any(m['id'] == 'agenda' and m['paused'] for m in life.get('modules', []))
        self.task.setEnabled(not paused)
        self.remind.setEnabled(not paused)
        self._update_add()
        self.count.setText(f"待处理  ·  {sum(1 for item in tasks if item['active'])} 项")
        self.quiet.setText('恢复提醒' if self.view['day_quiet'] else '今天别催')
        self.quiet.setToolTip('今日已过期的提醒不会补发。' if self.view['day_quiet']
                              else '暂停今天的追问，今天到期的提醒将不再补发。')
        hint = ('日程管理已暂停，到「生活与成长」恢复后即可添加待办。' if paused else
                '今天已暂停追问，明天恢复。' if self.view['day_quiet'] else
                '当前处于安静状态，普通提醒将延后。' if life.get('quiet') else '')
        self.info.setText(hint)
        self.info.setVisible(bool(hint))
        if changed:
            self.rebuild()
