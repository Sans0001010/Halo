"""Native Windows life, memory and platform pages. Only regular desktop authorizations apply."""
import json
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout

from .organizer_base import ModulePage, Tiles, button, card, choose, clear, entry, label, row
from .organizer_platform import PlatformPage

__all__ = ["LifePage", "MemoryPage", "PlatformPage"]


def record_card(layout, names, item, owner=None):
    group = card(layout)
    tag = item["tag"] if item["text"] != item["tag"] else ""
    tags = [names[item["module"]], tag, "演练" if item["sample"] else "", item["at"][:16].replace("T", " ")]
    group.addWidget(label("   ·   ".join(t for t in tags if t)))
    group.addWidget(label(item["text"], "subtitle"))
    if item.get("detail"):
        group.addWidget(label(item["detail"], ""))
    source = label(item["source"] + ("  ·  已更正" if item.get("corrected_at") else ""))
    if owner is None:
        group.addWidget(source)
    else:
        controls = row((source, 1))
        if not item["tag"] and "task_id" not in item:
            controls.addWidget(button("更正", lambda: owner.correct(item)))
        controls.addWidget(button("遗忘范围", lambda: owner.preview(item)))
        group.addLayout(controls)


class LifePage(ModulePage):
    def __init__(self, api):
        super().__init__(api)
        self.active = "sleep"
        self.drafts = {}
        self.hits = []
        self.buttons = {}
        nav = card(self.body)
        self.counter = label()
        self.counter.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        nav.addLayout(row((label("生活模块", "subtitle"), 2), (self.counter, 3)))
        self.menu = QVBoxLayout()
        nav.addLayout(self.menu)
        self.main = card(self.body)
        self.recent = QVBoxLayout()
        self.body.addLayout(self.recent)
        self.form = None
        self.mode = None
        self.signature = None

    def reset(self):
        self.drafts.clear()
        self.hits = []
        self.mode = self.signature = self.form = None
        self.active = "sleep"
        self.counter.setText("")
        self.buttons = {}
        self.names = {}
        self.note = self.source = self.query = self.desk = self.summary = None
        for layout in (self.menu, self.main, self.recent):
            clear(layout)

    def select(self, key):
        if not self.view:
            return
        if self.form and self.active != key:
            self.drafts[self.active] = self.note.text(), self.source.text(), self.query.text()
            self.hits = []
        self.active = key
        self.paint_state(False)

    def paint_state(self, initial):
        modules = self.view["modules"]
        if not modules:
            self.reset()
            return
        self.names = {m["id"]: m["name"] for m in modules}
        if self.active not in self.names:
            self.active = modules[0]["id"]
        if initial or list(self.buttons) != list(self.names):
            clear(self.menu)
            self.buttons = {
                key: button(text, lambda key=key: self.select(key))
                for key, text in self.names.items()
            }
            for control in self.buttons.values():
                control.setCheckable(True)
            self.menu.addWidget(Tiles(list(self.buttons.values()), 111, 7))
        paused = 0
        for m in modules:
            key = m["id"]
            btn = self.buttons[key]
            btn.setText(m["name"] + (" · 暂停" if m["paused"] else ""))
            if m["paused"]:
                paused += 1
                self.drafts.pop(key, None)
            btn.setChecked(key == self.active)
            kind = "primary" if key == self.active else ""
            if btn.objectName() != kind:
                btn.setObjectName(kind)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        self.counter.setText(f"{len(modules)-paused} 项启用 · {paused} 项暂停")
        module = next(m for m in modules if m["id"] == self.active)
        key = (self.active, module["paused"])
        if key != self.mode:
            self.mode = key
            self.form = self.signature = None
            self.hits = []
            clear(self.main)
            clear(self.recent)
            self.build_form(module)
        if module["paused"]:
            return
        self.summary.setText(module["summary"])
        items = [item for item in self.view["records"] if item["module"] == self.active]
        revision = (items, self.view["virtual"], self.hits)
        if self.signature == revision:
            return
        self.signature = revision
        if self.active == "work" and self.api.demo:
            self.build_desk(self.view["virtual"])
        clear(self.recent)
        matched = self.active == "info" and bool(self.hits)
        title = "本地资料匹配" if matched else "最近记录"
        self.recent.addLayout(row((label(title, "subtitle"), 1),
                                  button("查看时间线", lambda: self.api.go("memory"))))
        if matched:
            by_id = {item["id"]: item for item in items}
            items = [by_id[key] for key in self.hits if key in by_id]
        if not items:
            self.recent.addWidget(label("还没有符合条件的记录。"))
        for item in items[:5 if matched else 4]:
            record_card(self.recent, self.names, item)

    def build_form(self, module):
        key, paused = module["id"], module["paused"]
        toggle = button("恢复此模块" if paused else "暂停此模块",
                        lambda: self.send("pause", {"module": key, "paused": not paused}))
        self.main.addLayout(row((label(module["name"], "subtitle"), 1), toggle))
        if paused:
            self.main.addWidget(label("已暂停并隐藏相关记录，不会再发出该模块的提醒。"))
            return
        if self.api.demo:
            self.main.addWidget(label(module["intro"] + "   ·   " + module["status"]))
        self.form = object()
        self.note = entry("输入资料摘记" if key == "info" else module["example"], 100 if key == "agenda" else 240)
        self.source = entry(module["example"], 120)
        self.query = entry("搜索近 30 天的本地摘记和来源", 60)
        if key in self.drafts:
            for control, value in zip((self.note, self.source, self.query), self.drafts[key]):
                control.setText(value)
        if key == "info":
            self.main.addWidget(label("资料来源"))
            self.main.addWidget(self.source)
        self.main.addWidget(self.note)
        tags = [button(t, lambda t=t: self.record(t)) for t in module["tags"]]
        if key not in ("agenda", "growth"):
            tags.append(button("保存记录", self.record, "primary"))
            self.note.returnPressed.connect(self.record)
        else:
            self.main.addWidget(label("先填记录，再选下方的类型。"))
        self.main.addWidget(Tiles(tags, 154, 5))
        self.summary = label()
        self.main.addWidget(self.summary)
        self.desk = QVBoxLayout()
        self.main.addLayout(self.desk)
        if key == "info":
            self.query.returnPressed.connect(self.research)
            self.query.textEdited.connect(self.reset_hits)
            self.main.addLayout(row((self.query, 1), button("查找资料", self.research)))

    def reset_hits(self):
        if self.hits and self.view:
            self.hits = []
            self.paint_state(False)

    def record(self, tag=""):
        if not self.view or not self.form:
            return
        key, form, note, src = self.active, self.form, self.note.text(), self.source.text()
        if not note.strip() and (not tag or key in ("agenda", "growth")):
            self.note.setFocus()
            self.api.notice("请先填写记录内容。")
            return
        if key == "info" and not src.strip():
            self.source.setFocus()
            self.api.notice("请补充资料来源。")
            return

        def saved(reply):
            if self.form is form and note == self.note.text() and src == self.source.text():
                self.note.clear()
                self.source.clear()
                self.reset_hits()
            elif self.drafts.get(key, ())[:2] == (note, src):
                self.drafts.pop(key)
            self.api.notice(reply.get("reply", "已保存。"))

        self.send("record", {"module": key, "text": note.strip(), "source": src.strip(), "tag": tag}, saved)

    def research(self):
        form, text = self.form, self.query.text().strip()

        def show(reply):
            if self.form is form and self.query.text().strip() == text:
                self.hits = reply["matches"] or [None]
                self.paint_state(False)

        if text:
            self.send("research", {"query": text}, show)
        else:
            self.reset_hits()

    def build_desk(self, desk):
        clear(self.desk)
        if not desk:
            return
        version = desk["version"]
        self.desk.addLayout(row((label("演练  ·  " + desk["window"], "subtitle"), 1),
                                button("退出演练", lambda: self.send("desk", {"op": "close", "version": version}))))
        controls = []
        for i, text in enumerate(["已确认保存进度", "已记录遗留问题", "已安排下次第一步"]):
            checked = i in desk["checked"]
            control = button(("✓ " if checked else "") + text,
                             lambda i=i: self.send("desk", {"op": "check", "version": version, "step": i}))
            control.setDisabled(checked)
            controls.append(control)
        self.desk.addWidget(Tiles(controls, 180, 3))
        self.desk.addWidget(label("仅操作虚拟清单，不会访问或保存真实项目。"))


class MemoryPage(ModulePage):
    def __init__(self, api):
        super().__init__(api)
        heading = card(self.body)
        self.count = label()
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        heading.addLayout(row((label("私人时间线", "subtitle"), 2), (self.count, 1)))
        heading.addWidget(label("只在电脑上检索本地手记。已暂停的模块不会出现在搜索结果里。"))
        self.search = entry("查找记录、标签或来源", 120)
        self.module = choose("筛选模块", {"": "所有模块"})
        self.day = entry("YYYY-MM-DD", 10)
        self.day.setAccessibleName("按日期筛选")
        heading.addWidget(self.search)
        heading.addLayout(row((self.module, 1), (self.day, 1), button("重置", self.reset_filters)))
        self.export_button = button("导出所选范围", self.export)
        if api.demo:
            heading.addWidget(Tiles([button("新增遗忘演练样本", self.sample), self.export_button], 170, 2))
        else:
            heading.addWidget(self.export_button)
        self.results = QVBoxLayout()
        self.body.addLayout(self.results)
        self.names = {}
        self.matches = []
        self.limit = 30
        self.module.currentIndexChanged.connect(self.refilter)
        self.search.textChanged.connect(self.refilter)
        self.day.textChanged.connect(self.refilter)

    def reset(self):
        self.names = {}
        self.reset_filters()
        self.matches = []
        self.count.clear()
        clear(self.results)

    def reset_filters(self):
        self.module.setCurrentIndex(0)
        self.day.clear()
        self.search.clear()
        self.refilter()

    def refilter(self):
        self.limit = 30
        self.filter_results()

    def more(self):
        self.limit += 30
        self.filter_results(force=True)

    def sample(self):
        self.send("sample", done=lambda _: self.reset_filters())

    def paint_state(self, initial):
        names = {m["id"]: m["name"] for m in self.view["modules"]}
        if self.names != names:
            self.names = names
            self.module.blockSignals(True)
            self.module.clear()
            self.module.addItem("所有模块", "")
            for key, text in names.items():
                self.module.addItem(text, key)
            self.module.blockSignals(False)
        self.filter_results(force=initial)

    def filter_results(self, force=False):
        if self.view is None:
            return
        text, day, key = self.search.text().strip().casefold(), self.day.text().strip(), self.module.currentData()
        records = [r for r in self.view["records"]
                   if (not key or key == r["module"]) and (not day or r["at"].startswith(day))
                   and text in " ".join((r["text"], r["tag"], r["source"])).casefold()]
        if not force and self.matches == records and self.count.text():
            return
        self.close_dialogs()
        self.matches = records
        self.count.setText(f"{len(records)} 条记录")
        self.export_button.setEnabled(bool(records))
        clear(self.results)
        if not records:
            self.results.addWidget(label("没有符合条件的手记。可先在生活模块记下一件事。"))
        for item in records[:self.limit]:
            record_card(self.results, self.names, item, self)
        if len(records) > self.limit:
            self.results.addWidget(button("再看 30 条", self.more))

    def review(self, title, explanation, confirm, action=None, value=None, preview=None):
        """Require explicit, fresh confirmation. Never commit by pressing Return."""
        self.close_dialogs()
        dialog = QDialog(self)
        dialog.setWindowTitle("Halo · " + title)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setMinimumWidth(365)
        dialog.resize(490, 290)
        body = QVBoxLayout(dialog)
        body.setContentsMargins(22, 22, 22, 22)
        body.setSpacing(12)
        body.addWidget(label(title, "subtitle"))
        description = QPlainTextEdit()
        description.setReadOnly(True)
        description.setPlainText(explanation if preview is None else explanation + "\n\n" + preview)
        body.addWidget(description)
        field = None
        if value is not None:
            field = entry("输入确认文字" if not value else "填写更正内容", 240)
            field.setText(value)
            body.addWidget(field)
        deadline, epoch = monotonic() + 60, self.epoch
        timer = QTimer(dialog)
        timer.setSingleShot(True)
        timer.timeout.connect(dialog.reject)
        timer.start(60_000)

        def submit():
            text = field.text().strip() if field else ""
            dialog.accept()
            if not action:
                return
            if self.view is None or self.epoch != epoch or monotonic() >= deadline:
                self.api.notice("核对已失效，请重新确认。")
                return
            action(text)

        body.addLayout(row(button("取消", dialog.reject), None, button(confirm, submit, "primary")))
        dialog.open()

    @staticmethod
    def scope(record):
        return {"id": record["id"], "version": record["version"]}

    def correct(self, record):
        self.review("更正手记", "本次仅更正下方手记，相关搜索及汇总会重新计算。\n\n" + record["text"],
                    "确认更正", lambda text: self.send("correct", {
                        **self.scope(record), "confirmed": True, "text": text}), value=record["text"])

    def preview(self, record):
        scope = self.scope(record)
        epoch = self.epoch

        def reviewed(reply):
            if record not in self.matches or self.epoch != epoch or not self.isVisible():
                return
            detail = record["text"] + "\n\n" + reply["reply"]
            if not reply.get("ticket"):
                self.review("遗忘范围", detail, "知道了")
                return
            self.review("再次核对演练范围", detail + "\n\n请在 60 秒内输入「遗忘演练样本」", "确认遗忘",
                        lambda text: self.send("forget", {
                            **scope, "confirmation": text, "ticket": reply["ticket"]}), value="")

        self.send("preview", scope, reviewed)

    def export(self):
        # Never derive file names or paths from any note, URL or model response.
        if not self.view or not self.matches:
            return
        base = Path(os.environ["LOCALAPPDATA"]) / "Halo"
        target = base / "exports" / ("Halo-" + uuid4().hex + ".json")
        records = self.matches.copy()
        encoded = json.dumps(records, ensure_ascii=False, indent=2)

        def write(_):
            from storage import unlocked
            if not self.isVisible() or not unlocked() or self.matches != records:
                self.api.notice("会话或记录已变化，请重新核对。")
                return
            try:
                for directory in (base, target.parent):
                    if directory.is_junction() or directory.is_symlink():
                        raise OSError("unexpected link")
                    directory.mkdir(exist_ok=True)
                with target.open("x", encoding="utf-8") as stream:
                    stream.write(encoded)
            except OSError:
                self.api.notice("无法在指定位置新建文件，未覆盖原文件。")
                return
            self.api.notice(f"已保存至 {target}")

        self.review("导出本地手记", f"将新建一个明文 JSON 文件，内含当前筛选的 {len(records)} 条记录。"
                    f"请核对下方路径和内容，妥善保管。不会联网，已有文件不会被覆盖。\n\n{target}",
                    "确认导出", write, preview=encoded)
