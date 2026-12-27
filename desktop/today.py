from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QLineEdit,QPlainTextEdit,QComboBox,QCheckBox,
                               QDialog,QSizePolicy)
from .theme import layout,button,label,card,line,Valley,erase,scroll


class TodayPage(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.view={}
        self.dialog=None
        self.signature=None
        top=layout(self,gap=18)
        hero=Valley()
        h=layout(hero,pad=25,gap=6)
        self.status=label()
        self.greet=label()
        self.summary=label()
        for w,size in ((self.status,13),(self.greet,32),(self.summary,15)):
            w.setStyleSheet(f"font-size:{size}px;color:#f2fffa;font-weight:{650 if w==self.greet else 450}")
            h.addWidget(w)
        h.addSpacing(5)
        self.speak=button("说句话",self.voice)
        self.read=button("朗读回复",self.speak_reply)
        self.ask=button("本地问答   ›",lambda:api.go("writer"))
        self.speak.setStyleSheet("QPushButton{border-radius:18px;padding:7px 20px;background:#e3faed;color:#075b48} QPushButton:hover{background:white}")
        for b in (self.ask,self.read):
            b.setStyleSheet("QPushButton{border-radius:18px;padding:7px 18px;background:rgba(250,255,250,23);color:white;border:1px solid #91aea7} QPushButton:disabled{color:#a2beb5;border:1px solid #5d7c77} QPushButton:hover{background:#2f756d}")
        h.addLayout(line(self.speak,self.read,self.ask,None))
        top.addWidget(hero)
        self.columns=layout(h=True,gap=16)
        top.addLayout(self.columns,1)
        chat=card(self.columns,stretch=11)
        chat.addLayout(line(label("对话","title"),None,label("本地指令","muted")))
        self.history=QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setPlaceholderText("从一件小事开始。\n\n试着说「添加任务 晚饭后散步」，也可以跟我说「今天别催」。")
        self.history.setStyleSheet("border:none;font-size:15px;background:#f6f9f7;padding:12px;")
        self.history.setMinimumHeight(135)
        chat.addWidget(self.history,1)
        chat.addLayout(line(*[button(k,lambda x=v:self.chat(x)) for k,v in [
            ("第一件事？","今天第一件事是什么"),("10 分钟后","十分钟后再叫我"),("今天别催","今天别催")]],None))
        self.input=QLineEdit()
        self.input.setMaxLength(240)
        self.input.setPlaceholderText("告诉 Halo 你想做什么…")
        self.input.returnPressed.connect(self.chat)
        chat.addLayout(line((self.input,1),button("发送",self.chat,"primary")))
        self.private=QCheckBox("本次不记，仅查询")
        chat.addWidget(self.private)

        todo=card(self.columns,stretch=10)
        self.count=label("","context")
        todo.addLayout(line(label("我的待办","title"),None,self.count))
        self.task=QLineEdit()
        self.task.setMaxLength(100)
        self.task.setPlaceholderText("添加一件事")
        self.task.returnPressed.connect(self.create_task)
        self.task.setMinimumWidth(85)
        self.remind=QComboBox()
        for minute in (0,5,10,15,30,60):
            self.remind.addItem(f"{minute} 分钟后" if minute else "不提醒",minute)
        todo.addLayout(line((self.task,1),self.remind,button("添加",self.create_task,"primary")))
        bucket=QWidget()
        self.entries=layout(bucket,gap=11)
        box=scroll(bucket)
        box.setMinimumHeight(178)
        todo.addWidget(box,1)
        self.quiet=button("今天别催",lambda:api.act("life","quiet",{"enabled":not self.view.get("day_quiet")}))
        self.past=QCheckBox("显示已处理")
        self.past.toggled.connect(self.rebuild)
        todo.addLayout(line(self.past,None,self.quiet))
        self.guard=label("访客模式已隐藏私人内容。请从「权限与隐私」退出访客模式。","muted",wrap=True)
        top.addWidget(self.guard)
        self.guard.hide()

    def resizeEvent(self,event):
        from PySide6.QtWidgets import QBoxLayout
        self.columns.setDirection(QBoxLayout.Direction.TopToBottom if self.width()<795
                                  else QBoxLayout.Direction.LeftToRight)
        super().resizeEvent(event)

    def voice(self):
        from .voice_input import VoiceInput
        if self.dialog and self.dialog.isVisible(): return
        self.dialog=VoiceInput(self.api,self)
        self.dialog.finished.connect(self.finished)
        self.dialog.open()

    def finished(self,*args):
        if self.dialog is not None:
            self.dialog.deleteLater()
            self.dialog=None

    def speak_reply(self):
        if "revision" in self.view:
            self.api.act("speech","reply",{"revision":self.view["revision"]})

    def chat(self,text=None):
        raw=self.input.text().strip() if text is None else text
        if not raw:return
        data=dict(text=raw,private=self.private.isChecked())
        tasks=self.view.get('tasks',[])
        active=next((t for t in tasks if t["id"]==self.view.get("target")),
                    next((t for t in tasks if t["active"]),None))
        if active:data.update(target=active["id"],version=active["version"])
        def received(result):
            if result is None:return
            if text is None and self.input.text().strip()==raw:self.input.clear()
            if result.get("reply") and (data["private"] or result.get("stop")):
                self.api.notice(result["reply"])
        self.api.act("life","chat",data,received)

    def create_task(self):
        title=self.task.text().strip()
        if not title:return
        def added(result):
            if result is not None and title==self.task.text().strip():
                self.task.clear()
                self.remind.setCurrentIndex(0)
        self.api.act("life","add",dict(title=title,minutes=self.remind.currentData()),added)

    def rebuild(self,*args):
        erase(self.entries)
        tasks=self.view.get("tasks",[])
        items=[t for t in tasks if t["active"] or self.past.isChecked()]
        if not items: self.entries.addWidget(label("暂时没有待办，可以在上方添加。","muted",wrap=True))
        for item in items:
            box=QWidget()
            l=layout(box,gap=5)
            l.addWidget(label(item["title"],"subtitle",wrap=True))
            l.addWidget(label("  ·  ".join(str(x) for x in [
                "演示" if item.get("sample") else "",item["label"],item.get("due"),item.get("reminder")] if x),
                "muted",wrap=True))
            if item["active"]:
                actions=[]
                for key,name in (("doing","开始"),("later","稍后 10 分钟"),("done","完成"),("cancel","取消")):
                    if key=="doing" and item["state"]=="doing":continue
                    scope=dict(id=item["id"],version=item["version"],state=key)
                    b=button(name,lambda data=scope:self.api.act("life","task",data))
                    b.setStyleSheet("padding:5px 9px;font-size:13px")
                    actions.append(b)
                l.addLayout(line(*actions,None,gap=5))
            self.entries.addWidget(box)
        self.entries.addStretch()

    def refresh(self,state):
        if self.dialog:self.dialog.refresh(state)
        v=self.view=state.get("life",{})
        hidden=not state or v.get("guest",False)
        if hidden:
            self.input.clear()
            self.task.clear()
            self.private.setChecked(False)
            self.past.setChecked(False)
        self.guard.setVisible(hidden)
        for i in range(self.columns.count()):self.columns.itemAt(i).widget().setVisible(not hidden)
        speech=state.get("speech",{})
        locked=hidden or speech.get("privacy")
        self.speak.setEnabled(not locked and (state.get("demo",False) or speech.get("available",False)))
        self.ask.setEnabled(not locked)
        self.read.setEnabled(bool(not locked and v.get("reply") and (state.get("demo") or speech.get("ready"))))
        self.status.setText("●   "+("访客模式" if hidden else "隐私模式" if locked else
                            "今天不追问" if v.get("day_quiet") else "专注中" if v.get("focus") else "个人空间"))
        h=datetime.now().hour
        self.greet.setText("夜深了，早点休息。" if h<5 else "早上好。" if h<11 else "中午好。" if h<14 else "下午好。" if h<18 else "晚上好。")
        n=sum(1 for t in v.get("tasks",[]) if t["active"])
        self.summary.setText("私人内容已隐藏。" if hidden else f"今天还有 {n} 件事。想先从哪一件开始？" if n else "今天想先做些什么？")
        self.count.setText(f"{n} 项待办")
        self.quiet.setText("恢复提醒" if v.get("day_quiet") else "今天别催")
        messages="\n\n".join("你    "+m["q"]+"\n\nHalo    "+m["a"] for m in v.get("messages",[]))
        if messages!=self.history.toPlainText():
            self.history.setPlainText(messages)
            self.history.verticalScrollBar().setValue(self.history.verticalScrollBar().maximum())
        if self.signature!=v.get("tasks"):
            self.signature=v.get("tasks")
            self.rebuild()


class WriterPage(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.busy=False
        self.outer=layout(self)
        content=card(self.outer,stretch=1)
        content.addLayout(line(label("一起想一想。","title"),None,label("Qwen3  ·  0.6B   /   本机 CPU","context")))
        content.addWidget(label("每次只读你在这里输入的短问题。不会查阅手记、添加待办或操作设备。生成内容请自行核实。","muted",wrap=True))
        self.box=QPlainTextEdit()
        self.box.setMaximumHeight(132)
        self.box.setPlaceholderText("输入最多 160 个字的问题…")
        content.addWidget(self.box)
        self.run=button("开始生成",self.start,"primary")
        self.info=label("","muted",wrap=True)
        content.addLayout(line((self.info,1),button("清空",self.clear),self.run))
        self.answer=QPlainTextEdit()
        self.answer.setMinimumHeight(160)
        self.answer.setReadOnly(True)
        self.answer.setPlaceholderText("你可以问「帮我把十五分钟的英语练习分成三步」。")
        content.addWidget(self.answer,1)

    def clear(self):
        self.box.clear()
        self.answer.clear()
        self.api.act("writer","clear")

    def start(self):
        if self.busy:self.api.act("writer","cancel")
        elif 0<len(self.box.toPlainText().strip())<=160:
            self.api.act("writer","ask",{"text":self.box.toPlainText().strip()})
        else:self.api.notice("请输入 1 至 160 个字。")

    def refresh(self,state):
        w=state.get("writer",{})
        if not w:self.box.clear()
        self.busy=w.get("busy",False)
        self.box.setReadOnly(self.busy or not w.get("available"))
        self.run.setEnabled(bool(w.get("available")))
        self.run.setText("停止生成" if self.busy else "开始生成")
        self.info.setText("隐私或访客模式已暂停问答" if not w else "本地模型不可用" if not w.get("available")
                          else "正在生成，可随时停止…" if self.busy else "仅保留本次结果，不写入时间线")
        out=w.get("error") or w.get("answer","")
        if self.answer.toPlainText()!=out:self.answer.setPlainText(out)
