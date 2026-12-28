"""Conversation UI. Model turns live only in this window and never enter Life history."""
import re
import halo_core
from datetime import datetime
from dataclasses import dataclass, field

from PySide6.QtCore import Qt, QTimer, Signal, QPoint, QSize
from PySide6.QtGui import QColor, QPalette, QTextOption, QFontMetrics
from PySide6.QtWidgets import (QWidget, QPlainTextEdit, QFrame, QMenu, QStackedWidget,
                               QGraphicsDropShadowEffect, QApplication, QSizePolicy)
from life import chat_command, QUIET, STOP, _normalized
from reminder_rules import assistant_command
from .motion import appear, PendingLabel
from .theme import label, layout, line, scroll, erase, button
from .chat_style import HaloMark, tool, icon


@dataclass
class Turn:
    q: str
    mode: str
    a: str = ""
    error: bool = False
    action: dict = field(default_factory=dict)


@dataclass
class Thread:
    turns: list = field(default_factory=list)
    draft: str = ""
    question: str = ""
    stamp: str = ""
    weather_city: str = ""
    weather_day: int = 0
    weather_waiting: bool = False
    weather_follow: bool = False

    def context(self,cloud=False):
        return [dict(q=t.q,a=t.a) for t in self.turns
                if t.mode in (("gpt",) if cloud else ("model","call")) and t.a and not t.error][-3:]


class Entry(QPlainTextEdit):
    submitted=Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("entry")
        self.setAccessibleName("给 Halo 发消息")
        self.setPlaceholderText("给 Halo 发消息")
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.composing=False
        self.textChanged.connect(self.fit)
        pal=self.palette()
        pal.setColor(QPalette.PlaceholderText,QColor("#81818b"))
        self.setPalette(pal)
        self.fit()

    def fit(self):
        lines=max(1, min(self.document().lineCount(),5))
        self.setFixedHeight(self.fontMetrics().lineSpacing()*lines+5)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if lines==5 else Qt.ScrollBarAlwaysOff)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit()

    def inputMethodEvent(self,event):
        self.composing=bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter) and not self.composing:
            if event.modifiers() & Qt.ShiftModifier:
                self.insertPlainText("\n")
            elif not event.isAutoRepeat():
                self.submitted.emit()
            return
        super().keyPressEvent(event)

    def focusInEvent(self,event):
        super().focusInEvent(event)
        self.outline(True)

    def focusOutEvent(self,event):
        self.composing=False
        super().focusOutEvent(event)
        self.outline(False)

    def outline(self,value):
        frame=self.parentWidget()
        if frame:
            frame.setProperty("focus",value)
            frame.style().unpolish(frame)
            frame.style().polish(frame)


class Message(QWidget):
    def __init__(self, turn, owner):
        super().__init__()
        self.turn=turn
        rows=layout(self,gap=0)
        if turn.mode=="prompt":
            self.question=None
            meta=turn.action
            when=datetime.fromtimestamp(meta["at"]).strftime("%H:%M")
            rows.addWidget(label("Halo    ·    "+when,"quiet"))
            rows.addSpacing(6)
            self.reply=label(turn.a,"botMessage",wrap=True)
            self.reply.setTextInteractionFlags(Qt.TextSelectableByMouse)
            rows.addWidget(self.reply)
            if not meta.get("closed"):
                rows.addSpacing(10)
                actions=layout(h=True,gap=7)
                pairs=(("完成","done"),("稍后 10 分钟","later"),("今天别催","quiet")) if meta["task"] else (
                    ("聊一会儿","talk"),("先不了","dismiss"),("今天别催","quiet"))
                for title,action in pairs:
                    b=button(title,lambda k=action:owner.respond(turn,k),"inline")
                    b.setAccessibleName(title)
                    actions.addWidget(b)
                actions.addStretch()
                rows.addLayout(actions)
            return
        self.question=label(turn.q,"userMessage",wrap=True)
        self.question.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.question.setAccessibleName("我")
        q=line(None,self.question)
        rows.addLayout(q)
        rows.addSpacing(23)
        if turn.a:
            self.reply=label(turn.a,"botMessage",wrap=True)
            if turn.mode in ("gpt","weather","model") and not turn.error:
                try:
                    fmt=halo_core.call("render",text=turn.a)
                    if fmt["rich"]:
                        self.reply.setTextFormat(Qt.RichText)
                        self.reply.setText(fmt["text"])
                except halo_core.CoreError:
                    pass
        else:
            self.reply=PendingLabel("正在查天气" if turn.mode=="weather" else "正在思考")
        self.reply.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.reply.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.reply.setAccessibleName("Halo")
        self.reply.setMinimumHeight(24)
        rows.addWidget(self.reply)
        if turn.mode=="proposal" and turn.action:
            rows.addSpacing(9)
            rows.addLayout(line(button("确认",lambda:owner.review(turn,True),"primary"),
                                button("不执行",lambda:owner.review(turn,False)),None))
        elif turn.a:
            operations=layout(h=True,gap=3)
            if not turn.error:
                self.copy=tool("copy","复制回复",self.copy_text,kind="mini",size=30,glyph=16,ink="#6a6a72")
                operations.addWidget(self.copy)
            if turn.mode in ("model","gpt"):
                operations.addWidget(tool("retry","重新生成",lambda:owner.retry(turn),
                                          kind="mini",size=30,glyph=17,ink="#6a6a72"))
            if turn.mode=="task" and not turn.error and turn.a==owner.view.get("reply"):
                operations.addWidget(tool("sound","朗读这条管家回复",lambda:owner.speak_reply(turn),
                                          kind="mini",size=30,glyph=16,ink="#6a6a72"))
            operations.addStretch()
            rows.addSpacing(5)
            rows.addLayout(operations)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not self.question: return
        metrics=QFontMetrics(self.question.font())
        limit=max(120, int(self.width()*.82))
        longest=max((metrics.horizontalAdvance(s) for s in self.turn.q.splitlines()),default=0)
        width=min(limit,longest+36)
        self.question.setFixedWidth(width)
        one_line="\n" not in self.turn.q and longest+36<=limit
        self.question.setFixedHeight(metrics.height()+20 if one_line else max(42,self.question.heightForWidth(width)))

    def copy_text(self):
        QApplication.clipboard().setText(self.turn.a)
        self.copy.setIcon(icon("check"))
        QTimer.singleShot(1400,self.copy,lambda:self.copy.setIcon(icon("copy","#6a6a72")))


class ChatPage(QWidget):
    historyChanged=Signal()

    def __init__(self,api):
        super().__init__()
        self.api=api
        self.view={}
        self.writer={}
        self.cloud={}
        self.using_gpt=False
        self.cloud_request=False
        self.inbox=[]
        self.acknowledging=set()
        self.attention_ready=False
        self.shared=set()
        self.thread=Thread()
        self.threads=[]
        self.dialog=None
        self.pending=None
        self.request_id=None
        self.locked=True
        self.temporary=False
        self.accepted=False
        self.waiting=False
        self.serial=0
        outer=layout(self,gap=0)
        self.wrap=QWidget()
        self.wrap.setMaximumWidth(782)
        self.wrap.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        center=layout(h=True,gap=0)
        center.addStretch(1)
        center.addWidget(self.wrap,1000)
        center.addStretch(1)
        outer.addLayout(center,1)
        column=self.column=layout(self.wrap,gap=0)
        self.stack=QStackedWidget()
        column.addWidget(self.stack,1)
        self.empty=QWidget()
        welcome=layout(self.empty,gap=0)
        welcome.addStretch(10)
        welcome.addWidget(HaloMark(59),0,Qt.AlignHCenter)
        welcome.addSpacing(17)
        self.heading=label("想聊点什么？","question")
        welcome.addWidget(self.heading,0,Qt.AlignHCenter)
        welcome.addSpacing(12)
        self.stack.addWidget(self.empty)
        self.feed=QWidget()
        self.rows=layout(self.feed,gap=22)
        self.rows.setContentsMargins(32,16,32,20)
        self.history=scroll(self.feed)
        self.history.setAccessibleName("当前对话")
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack.addWidget(self.history)
        self.blocked=QWidget()
        guard=layout(self.blocked,gap=14)
        guard.addStretch()
        self.hint=label("对话已暂停","title")
        guard.addWidget(self.hint,0,Qt.AlignCenter)
        guard.addWidget(button("查看权限与隐私",lambda:api.go("controls")),0,Qt.AlignCenter)
        guard.addStretch()
        self.stack.addWidget(self.blocked)

        self.bottom=QWidget()
        dock=layout(self.bottom,gap=9)
        dock.setContentsMargins(22,14,22,29)
        column.addWidget(self.bottom)
        column.addStretch(1)
        self.info=label("","quiet",wrap=True)
        self.info.setAlignment(Qt.AlignCenter)
        self.info.hide()
        self.temporary_result=label("","botMessage",wrap=True)
        self.temporary_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.temporary_result.hide()
        dock.addWidget(self.temporary_result)
        dock.addWidget(self.info)
        self.frame=QFrame()
        self.frame.setObjectName("composer")
        box=layout(self.frame,gap=10)
        box.setContentsMargins(14,14,12,11)
        shadow=QGraphicsDropShadowEffect()
        shadow.setBlurRadius(26)
        shadow.setOffset(0,5)
        shadow.setColor(QColor(20,20,36,21))
        self.frame.setGraphicsEffect(shadow)
        self.plus=tool("plus","对话工具",self.actions,size=34,glyph=21)
        self.input=Entry()
        self.input.submitted.connect(self.send)
        self.input.textChanged.connect(self.controls)
        self.engine=button("本地",lambda:self.api.go("gpt"),"mini")
        self.engine.setFixedHeight(31)
        self.engine.setIcon(icon("down","#686970"))
        self.engine.setIconSize(QSize(15,15))
        self.engine.setLayoutDirection(Qt.RightToLeft)
        self.engine.setMinimumWidth(62)
        self.engine.setAccessibleName("GPT 与语音设置")
        self.engine.setVisible(not api.demo)
        self.speak=tool("mic","语音输入，需先确认",self.voice,size=36,glyph=22)
        self.submit=tool("up","发送",self.submit_or_stop,size=36,glyph=22,kind="send",ink="white")
        self.call=button("",self.start_call,"call")
        self.call.setFixedWidth(36)
        self.call.setToolTip("语音通话")
        self.call.setIcon(icon("wave","#ffffff"))
        self.call.setAccessibleName("语音通话")
        self.call.setFixedHeight(36)
        edit=layout(h=True,gap=0)
        edit.setContentsMargins(7,2,6,0)
        edit.addWidget(self.input,1)
        box.addLayout(edit)
        box.addLayout(line(self.plus,self.engine,None,self.speak,self.call,self.submit,gap=6))
        dock.addWidget(self.frame)
        self.menu=QMenu(self)
        self.submit_mode=None
        self.controls()

    def start_call(self):
        if self.dialog or self.locked or self.pending:
            return
        from .voice_call import VoiceCall
        self.dialog=VoiceCall(self.api,self)
        if not self.api.demo and not self.using_gpt:
            self.dialog.context=self.thread.context()
        self.dialog.exchanged.connect(self.call_result)
        self.dialog.finished.connect(self.close_voice)
        self.dialog.open()

    def call_result(self,question,answer):
        if not self.locked:
            self.append(Turn(question,"demo" if self.api.demo else "gpt_voice" if self.using_gpt else "call",answer))

    def actions(self):
        menu=self.menu
        menu.clear()
        menu.addAction(icon("clock"),"主动提醒与记忆",lambda:self.api.go("attention"))
        menu.addAction(icon("tasks"),"待办",lambda:self.api.go("today"))
        menu.addAction(icon("sound"),"声音与手机",lambda:self.api.go("listen"))
        menu.addSeparator()
        a=menu.addAction("临时查询")
        a.setCheckable(True)
        a.setChecked(self.temporary)
        a.triggered.connect(self.set_temporary)
        at=self.plus.mapToGlobal(QPoint(0,-menu.sizeHint().height()-8))
        menu.popup(at)

    def set_temporary(self,value):
        if self.pending or self.locked:
            return
        self.temporary=value
        self.refresh(self.api.state)
        self.forget_temporary()
        self.controls()
        self.input.setFocus()

    def controls(self):
        text=self.input.toPlainText().strip()
        cloud=self.using_gpt and not self.temporary
        limit=240 if chat_command(text,cloud=cloud) or self.thread.question else 2048 if cloud else 160
        paused=cloud and not self.cloud.get("text_ready") and not self.cloud.get("busy")
        self.engine.setText("GPT 已暂停" if paused else "GPT" if cloud else "本地")
        self.engine.setToolTip("GPT 与语音设置" if not paused else self.cloud.get("reason","核对余额"))
        self.engine.setEnabled(not self.locked and not self.pending)
        self.speak.setVisible(not cloud)
        self.input.setPlaceholderText("给 Halo 发消息")
        invalid=len(text)>limit
        generating=bool(self.writer.get("busy") or (self.pending and self.pending.mode in ("model","gpt")))
        current=(generating, bool(text and not invalid))
        if current!=self.submit_mode:
            self.submit_mode=current
            self.submit.setIcon(icon("stop" if generating else "up","#ffffff"))
            name="停止生成" if generating else "发送"
            self.submit.setAccessibleName(name)
            self.submit.setToolTip(name)
        self.call.setVisible(not text and not generating)
        self.call.setEnabled(not self.locked and not self.pending and not self.temporary)
        self.submit.setVisible(bool(text or generating))
        self.submit.setEnabled(not self.locked and (generating or bool(text and not invalid and not self.pending)))
        self.speak.setEnabled(not (self.pending or self.locked or self.temporary or generating))
        self.plus.setEnabled(not (self.pending or self.locked or generating))
        hint=""
        if invalid:
            hint=f"这条消息有 {len(text)} 个字，请缩短到 {limit} 字以内。"
        elif self.temporary:
            hint="临时查询 · 仅在本机处理，不修改待办，不加入对话记录"
        elif paused and text and not chat_command(text,cloud=True):
            hint=self.cloud.get("reason") or "GPT 已暂停。"
        elif cloud and self.cloud.get("warning"):
            hint="本月预算已使用或预留 80% 以上。"
        elif cloud:
            hint=""
        elif not self.writer.get("available") and not self.locked:
            hint="本地模型未就绪，仍可查询待办或添加任务。"
        self.info.setText(hint)
        self.info.setVisible(bool(hint))

    def voice(self):
        if self.dialog or self.locked or self.pending:
            return
        from .voice_input import VoiceInput
        self.dialog=VoiceInput(self.api,self)
        self.dialog.confirmed.connect(self.voice_result)
        self.dialog.finished.connect(self.close_voice)
        self.dialog.open()

    def voice_result(self,question,answer):
        if self.locked or not answer:
            return
        self.append(Turn(question,"task",answer))

    def close_voice(self):
        if self.dialog is not None and self.sender() is self.dialog:
            old,self.dialog=self.dialog,None
            old.deleteLater()

    def speak_reply(self,t):
        if self.view.get("reply")==t.a and self.view.get("messages",[])[-1:]:
            if self.view["messages"][-1]["q"]==t.q:
                self.api.act("speech","reply",{"revision":self.view["revision"]})
                return
        self.api.notice("最近一条管家回复已改变，请先核对。")

    def append(self,turn):
        if not any(t is self.thread for t in self.threads) and turn.mode!="private":
            self.threads.insert(0,self.thread)
        self.thread.stamp=datetime.now().strftime("%H:%M")
        self.thread.turns.append(turn)
        self.historyChanged.emit()
        self.render()

    def begin(self,thread=None):
        if self.pending or self.locked:
            self.api.notice("请先结束本次回答或解除隐私保护。")
            return
        if self.temporary and self.input.toPlainText().strip():
            self.api.notice("请先提交临时查询，或在加号菜单中关闭临时查询。")
            return
        self.forget_temporary()
        self.thread.draft=self.input.toPlainText()
        if (not self.thread.turns and self.thread.draft.strip() and not self.temporary
                and not any(t is self.thread for t in self.threads)):
            self.threads.insert(0,self.thread)
        self.temporary=False
        self.thread=thread if thread is not None else Thread()
        self.input.setPlainText(self.thread.draft)
        self.controls()
        self.historyChanged.emit()
        self.render()
        self.input.setFocus()

    def render(self):
        erase(self.rows)
        self.column.setStretch(2,0 if self.locked or self.thread.turns else 1)
        if self.locked:
            self.stack.setCurrentWidget(self.blocked)
            return
        if not self.thread.turns:
            self.stack.setCurrentWidget(self.empty)
            return
        self.stack.setCurrentWidget(self.history)
        for t in self.thread.turns:
            self.last_message=Message(t,self)
            self.rows.addWidget(self.last_message)
        if self.pending or self.thread.turns[-1].mode=="prompt":
            appear(self.last_message)
        self.rows.addStretch()
        QTimer.singleShot(0,self,self.tail)

    def tail(self):
        bar=self.history.verticalScrollBar()
        bar.setValue(bar.maximum())

    def show_inbox(self):
        if self.locked or not self.inbox:
            if not self.locked:
                self.api.go("today")
            return
        if self.pending: return
        wanted=self.inbox[-1]["id"]
        for thread in self.threads:
            if any(t.mode=="prompt" and t.action["id"]==wanted for t in thread.turns):
                if self.thread is not thread:
                    self.begin(thread)
                self.tail()
                return

    def sync_inbox(self,state):
        self.inbox=state.get("attention",{}).get("inbox",[])
        if self.pending or self.temporary or self.dialog:
            return
        active={r["id"]:r for r in self.inbox}
        posted=set()
        stale=False
        for t in self.threads:
            for turn in t.turns:
                if turn.mode=="prompt":
                    uid=turn.action["id"]
                    posted.add(uid)
                    if uid not in active and not turn.action.get("closed"):
                        turn.action["closed"]=True
                        stale=stale or t is self.thread
        if stale:
            self.render()
        for row in self.inbox:
            if row["id"] not in posted:
                self.append(Turn("","prompt",row["text"],action=row.copy()))
        if not self.isVisible() or not self.window().isActiveWindow() or self.window().isMinimized():
            return
        for i,turn in enumerate(self.thread.turns):
            if turn.mode!="prompt": continue
            uid=turn.action["id"]
            if uid not in active or active[uid]["seen"] or uid in self.acknowledging: continue
            item=self.rows.itemAt(i)
            if not item or not item.widget() or item.widget().visibleRegion().isEmpty():
                continue
            self.acknowledging.add(uid)
            QTimer.singleShot(100,self,lambda key=uid:self.ack(key))
            break

    def ack(self,uid):
        if (not self.locked and self.isVisible() and self.window().isActiveWindow()
                and not self.window().isMinimized() and not self.api.writing and not self.dialog
                and any(r["id"]==uid and not r["seen"] for r in self.inbox)):
            for i,t in enumerate(self.thread.turns):
                if t.mode!="prompt" or t.action["id"]!=uid:
                    continue
                item=self.rows.itemAt(i)
                if item and item.widget() and not item.widget().visibleRegion().isEmpty():
                    self.api.act("attention","seen",dict(id=uid),lambda _:self.acknowledging.discard(uid))
                    return
        self.acknowledging.discard(uid)

    def respond(self,turn,action):
        if self.locked or self.pending or turn.action.get("closed"): return
        row=turn.action
        def done(result):
            if result is not None and not self.locked:
                if action=="talk":
                    self.input.setFocus()
                elif result.get("reply"):
                    self.api.notice(result["reply"])
        if action=="quiet":
            self.api.act("life","quiet",dict(enabled=True),done)
        elif action in ("done","later"):
            self.api.act("life","task",dict(id=row["task"],version=row["version"],state=action),done)
        else:
            self.api.act("attention","respond" if action=="talk" else "dismiss",dict(id=row["id"]),done)

    def review(self,turn,allow):
        if self.locked or self.pending or not turn.action: return
        def done(result):
            if self.locked: return
            turn.action={}
            turn.mode="tool"
            turn.a=(result or {}).get("reply","提议已失效，请先核对状态。")
            self.render()
        self.api.act("attention","resolve",dict(id=turn.action["id"],allow=allow),done)

    def submit_or_stop(self):
        if self.writer.get("busy") or (self.pending and self.pending.mode=="weather"):
            self.api.act("gpt" if self.using_gpt or self.cloud_request else "writer","cancel")
        elif not self.pending:
            self.send()

    def retry(self,turn):
        if self.pending or self.locked or self.writer.get("busy"):
            return
        if turn is not self.thread.turns[-1] or (turn.mode=="gpt")!=self.using_gpt:
            self.input.setPlainText(turn.q)
            self.input.setFocus()
            return
        self.send(turn.q,retry=turn)

    def send(self,text=None,*,retry=None):
        q=self.input.toPlainText().strip() if text is None else text
        if not q or self.locked or self.pending or self.writer.get("busy"):
            return
        cloud=self.using_gpt and not self.temporary
        if re.search(r"(?i)sk-[a-z0-9_-]{8,}|\bauthorization\s*[:：]|\bbearer\s+\S+",q):
            self.api.notice("这条消息可能含密钥，已阻止发送。请在 GPT 与语音设置里填写。")
            return
        if _normalized(q) in STOP | QUIET:
            self.thread.question=""
        missing_item=(re.fullmatch(r"[1-9]\d{0,2}分钟后提醒我[。！!？?]?", q)
                      and not any(t["active"] for t in self.view.get("tasks",[])))
        local_action=(self.attention_ready and not self.temporary and
                      (assistant_command(q) or bool(self.thread.question) or missing_item))
        command=bool(local_action or chat_command(q,cloud=cloud))
        weather_args=dict(text=q,last=self.thread.weather_city,day=self.thread.weather_day,
                          waiting=self.thread.weather_waiting,follow=self.thread.weather_follow)
        try:
            route=halo_core.call("route",**weather_args,command=command,cloud=cloud,
                        direct=bool(local_action),private=self.temporary,demo=self.api.demo,
                        available=bool(self.cloud.get("text_ready")))
        except halo_core.CoreError as e:
            if not self.api.demo and not self.temporary:
                self.api.notice(str(e))
                return
            route={"mode":"task" if command else "model"}
        route_mode=route["mode"]
        if route_mode=="protected":
            self.api.notice("这条消息可能含私人凭据，请先移除。")
            return
        weather=route_mode=="weather"
        if weather and not self.api.state.get("attention",{}).get("options",{}).get("weather"):
            self.api.go("attention")
            self.api.notice("请先开启「在线天气」。")
            return
        command=route_mode in ("task","direct")
        if len(q)>(240 if command else 2048 if cloud else 160):
            self.controls()
            return
        if route_mode=="paused":
            self.api.go("gpt")
            return
        if not cloud and not weather and not command and not self.writer.get("available"):
            self.api.notice("本地模型尚未就绪。可先试试「今天有什么安排？」。")
            return
        self.forget_temporary()
        if self.temporary:
            # Render the response outside the transcript; neither context nor history is used.
            mode="private"
        else:
            mode="task" if command else route_mode
        if retry:
            self.thread.turns.pop()
        context=self.thread.context(cloud)
        self.cloud_request=mode in ("gpt","weather")
        turn=Turn(q,mode)
        if mode=="gpt" and self.shared:
            turn.action["shared"]=set(self.shared)
        self.pending=turn
        self.accepted=False
        self.waiting=not command
        self.serial+=1
        token=self.serial
        if mode!="private":
            self.append(turn)
        if text is None:
            self.input.clear()
        self.controls()
        self.input.setFocus()

        def received(result):
            if self.serial!=token or self.pending is not turn or self.locked:
                return
            if result is None:
                if not self.input.toPlainText() and text is None:
                    self.input.setPlainText(q)
                self.finish("未收到回执，请核对状态。",True)
            elif command:
                if local_action:
                    self.thread.question=result.get("question","")
                self.finish(result.get("reply") or "已处理。")
            else:
                self.request_id=result.get("id") if self.cloud_request else self.writer.get("generation")
                self.accepted=True
                self.collect()

        self.thread.weather_waiting=False
        self.thread.weather_follow=False
        if weather:
            plan=route["plan"]
            self.thread.weather_day=plan.get("day",0)
            self.thread.weather_city=plan.get("city","")
            if "error" in plan:
                self.thread.weather_waiting=plan.get("waiting",False)
                self.finish(plan["error"])
            else:
                self.api.act("gpt","weather",weather_args,received)
        elif local_action:
            data=dict(text=q)
            if self.thread.question and not assistant_command(q):
                data["question"]=self.thread.question
            self.api.act("attention","say",data,received)
        elif command:
            data=dict(text=q,private=mode=="private")
            tasks=[t for t in self.view.get("tasks",[]) if t["active"]]
            task=next((t for t in tasks if t["id"]==self.view.get("target")),next(iter(tasks),None))
            if task:
                data.update(target=task["id"],version=task["version"])
            self.api.act("life","chat",data,received)
        else:
            data=dict(text=q)
            if (cloud or self.writer.get("supports_context")) and mode!="private" and context:
                data["context"]=context
            if cloud:
                for t in reversed(self.thread.turns[:-1]):
                    if t.mode=="prompt" and t.action.get("smart"):
                        data["opener"]=t.action["id"]
                        break
                    if t.mode in ("model","gpt","call","gpt_voice","task","weather"):break
            self.api.act("gpt" if cloud else "writer","ask",data,received)

    def collect(self):
        if self.pending and self.waiting and self.accepted and self.cloud_request:
            job=self.cloud.get("chat") or {}
            if not self.request_id or job.get("id")!=self.request_id:
                self.finish("本次 GPT 回答已停止。",True)
            elif not job.get("busy"):
                answer=job.get("text")
                if self.pending.mode=="weather":
                    self.pending.action["forecast"]=job.get("forecast","")
                    self.pending.action["card"]=job.get("card")
                    self.thread.weather_follow=bool(job.get("forecast"))
                    self.thread.weather_waiting=bool(job.get("waiting_city"))
                if job.get("review"):
                    self.pending.mode="proposal"
                    self.pending.action=job["review"].copy()
                elif job.get("local_only"):
                    self.pending.mode="tool"
                self.finish(answer or job.get("error") or "没有收到 GPT 回答。",not answer)
            elif job.get("text") and self.last_message.reply.text()!=job["text"]:
                bar=self.history.verticalScrollBar()
                follow=bar.maximum()-bar.value()<=40
                self.last_message.reply.setText(job["text"])
                if follow:
                    QTimer.singleShot(0,self,self.tail)
            return
        if self.pending and self.waiting and self.accepted and not self.writer.get("busy"):
            answer=self.writer.get("answer")
            if self.writer.get("generation")!=self.request_id:
                self.finish("本次生成已停止。",True)
            else:
                self.finish(answer or self.writer.get("error") or "生成已结束。",not answer)

    def finish(self,text,error=False):
        turn=self.pending
        self.pending=None
        self.accepted=self.waiting=False
        turn.a=text
        turn.error=error
        if turn.mode=="private":
            self.temporary=False
            if self.using_gpt:
                self.writer=dict(available=self.cloud.get("text_ready"),busy=self.cloud.get("busy") and not self.cloud.get("assessing"))
            if self.isVisible():
                self.temporary_result.setText(text)
                self.temporary_result.show()
        self.controls()
        self.render()

    def forget_temporary(self):
        self.temporary_result.clear()
        self.temporary_result.hide()

    def hideEvent(self,event):
        if hasattr(self,"temporary_result"):
            self.forget_temporary()
        super().hideEvent(event)

    def refresh(self,state):
        if self.dialog:
            self.dialog.refresh(state)
        flags=state.get("speech",{})
        locked=not state or bool(flags.get("guest") or flags.get("privacy"))
        changed=self.locked!=locked
        self.locked=locked
        if locked:
            self.hint.setText("访客模式已隐藏对话" if flags.get("guest") else "隐私模式已暂停对话")
            self.menu.hide()
            self.forget_temporary()
            self.serial+=1
            self.pending=None
            self.temporary=self.accepted=self.waiting=False
            self.thread=Thread()
            self.threads.clear()
            self.input.clear()
            self.view=self.writer=self.cloud={}
            self.using_gpt=False
            self.attention_ready=False
            self.shared=set()
            self.inbox=[]
            self.acknowledging.clear()
            if changed:
                self.historyChanged.emit()
        else:
            self.view=state.get("life",{})
            settings=state.get("attention",{})
            self.attention_ready=bool(settings.get("supports"))
            shared={m["id"] for m in settings.get("memories",[]) if m.get("shared")} if settings.get("options",{}).get("tools") else set()
            if self.shared-shared:
                for thread in self.threads:
                    for turn in thread.turns:
                        if turn.mode=="gpt" and turn.action.get("shared",set())-shared:
                            turn.mode="tool"  # Never replay a reply derived from a revoked memory.
            self.shared=shared
            self.cloud=state.get("gpt") or {}
            self.using_gpt=not self.api.demo and self.cloud.get("enabled") is True
            self.writer=state.get("writer",{})
            if self.using_gpt and not self.temporary:
                self.writer=dict(available=self.cloud.get("text_ready"),busy=self.cloud.get("busy") and not self.cloud.get("assessing"))
            if self.pending and self.pending.mode=="weather":
                self.writer=dict(self.writer,busy=self.cloud.get("busy") and not self.cloud.get("assessing"))
            self.collect()
        self.bottom.setVisible(not locked)
        if changed or locked:
            self.render()
        if not locked and self.attention_ready:
            self.sync_inbox(state)
        self.controls()
