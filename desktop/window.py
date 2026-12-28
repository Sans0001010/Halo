import halo_core
from .motion import enabled,appear
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QMenu,QLineEdit,QSizePolicy
from .chat import ChatPage
from .gpt_settings import GPTPage
from .attention_settings import SettingsPage
from .chat_style import tool,icon,HaloMark
from PySide6.QtCore import Qt,QSize,QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMainWindow,QWidget,QStackedWidget,QFrame,QApplication
from .theme import ASSET,button,label,scroll,line,layout,card,erase
from .today import TodayPage
from .sound import ListenPage,BUSY
from .observation import DemoPage,ScenesPage,HomePage
from .organizer import LifePage,MemoryPage,PlatformPage


class GuardPage(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        outer=layout(self,gap=14)
        p=card(outer,"随时暂停")
        p.addWidget(label("两种模式都会停止播放、撤销手机配对、关闭前台语音，并清空本地问答。访客模式还会隐藏个人记录。退出后不会自动开始采集。","muted",wrap=True))
        self.privacy=button("开启隐私模式",lambda:self.toggle("privacy"),"primary")
        self.guest=button("开启访客模式",lambda:self.toggle("guest"))
        p.addLayout(line(self.privacy,self.guest,None))
        p=card(outer,"连接与设备")
        self.status=label("","muted",wrap=True)
        p.addWidget(self.status)
        self.cut=button("撤销配对并停止",lambda:api.send("pair/revoke"),"danger")
        p.addLayout(line(button("音箱和手机",lambda:api.go("listen")),button("提醒与记忆",lambda:api.go("attention")),self.cut,None))
        p=card(outer,"数据与操作")
        for t in ("通话只在前台采集声音。关窗会清空聊天，待办和长期记忆保留在本机。",
                  "主动聊天和天气权限在「主动提醒与记忆」中管理。"):
            p.addWidget(label(t,"muted",wrap=True))
        outer.addStretch()

    def toggle(self,key):
        self.api.act("senses",key,{"enabled":not self.api.state["speech"][key]})

    def refresh(self,state):
        if not state:
            self.status.clear()
            return
        s=state["speech"]
        p=state["pairing"]
        self.privacy.setText("退出隐私模式" if s["privacy"] else "开启隐私模式")
        self.guest.setText("退出访客模式" if s["guest"] else "开启访客模式")
        self.cut.setEnabled(bool(p["code"] or p["connected"] or p["check"]))
        scope="已授权普通待办与本地指令" if p["companion"] else "仅试听控制" if p["connected"] else "尚未配对"
        self.status.setText("手机  "+scope+"\n"+("局域网 HTTPS 已开放" if p["url"].startswith("https://") else "仅本机")+"    ·    "+
            ("前台语音授权中" if s["active"] else "无后台采集"))

PAGES={
 "chat":("对话",ChatPage,"chat"),
 "attention":("主动提醒与记忆",SettingsPage,"M5 11V9a7 7 0 0 1 14 0v2l2 6H3l2-6M9 20a3 3 0 0 0 6 0"),
 "gpt":("GPT 与语音",GPTPage,"M3 5h18v12H9l-5 4v-4H3zM7 11h2M12 9v4M16 10v2"),
 "today":("待办", TodayPage, "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 7v5l3 2"),
 "life":("生活与成长",LifePage,"M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z"),
 "memory":("私人时间线",MemoryPage,"M7 4h13v16H7zM3 7h5M3 12h5M3 17h5M11 8h5M11 12h3"),
 "listen":("声音与手机",ListenPage,"M3 10v4M7 6v12M12 3v18M17 7v10M21 10v4"),
 "demo":("晨报演练",DemoPage,"M2 18h20M6 21h12M6 18a6 6 0 0 1 12 0M12 3v4M4 7l2 2M18 9l2-2M2 13h2M20 13h2"),
 "scenes":("起床与情境",ScenesPage,"M5 19V5M12 19V5M19 19V5M2 9h6M9 15h6M16 10h6"),
 "home":("家与设备",HomePage,"M3 10 12 3l9 7v10h-6v-7H9v7H3z"),
 "platform":("开放平台",PlatformPage,"M12 3 3 8l9 5 9-5-9-5ZM3 12l9 5 9-5M3 16l9 5 9-5"),
 "controls":("权限与隐私",GuardPage,"M12 2 4 5v6q0 6 8 11 8-5 8-11V5Z M8 12l3 3 5-6")
}


def item(title, glyph, fn):
    b=button("  "+title, fn, "nav")
    b.setIcon(icon(glyph))
    b.setIconSize(QSize(19,19))
    return b


class MainWindow(QMainWindow):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.setWindowIcon(QIcon(str(ASSET/"halo.png")))
        self.setMinimumSize(410,470)
        self.resize(1120,780)
        self.active="chat"
        self.last=None
        self.online_state=False
        self.pages={}
        self.boxes={}
        self.nav={}
        self.wide=True
        self.pinned=True
        self.compact_open=False
        root=QWidget()
        root.setObjectName("desk")
        self.setCentralWidget(root)
        horizontal=layout(root,h=True,gap=0)
        self.side=QWidget()
        self.side.setObjectName("side")
        self.side.setFixedWidth(236)
        horizontal.addWidget(self.side)
        nav=layout(self.side,pad=12,gap=2)
        self.close_panel=tool("panel","收起侧栏",self.toggle_side,size=34,glyph=19)
        head=line(HaloMark(28),label("Halo","brand"),None,self.close_panel)
        head.setContentsMargins(9,1,1,0)
        nav.addLayout(head)
        nav.addSpacing(13)
        self.new_btn=item("新对话","new",self.new_chat)
        self.new_btn.setToolTip("新对话  Ctrl+N")
        nav.addWidget(self.new_btn)
        self.search_btn=item("搜索对话","search",self.search)
        self.search_btn.setToolTip("在本次窗口的聊天中搜索  Ctrl+K")
        nav.addWidget(self.search_btn)
        self.find=QLineEdit()
        self.find.setPlaceholderText("搜索本次对话")
        self.find.setAccessibleName("搜索对话内容")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self.recent)
        self.find.hide()
        nav.addWidget(self.find)
        self.nav["today"]=item("待办","tasks",lambda:self.go("today"))
        self.nav["today"].setCheckable(True)
        nav.addWidget(self.nav["today"])
        nav.addSpacing(21)
        caption=self.recents_label=label("  最近对话","quiet")
        caption.setToolTip("仅当前窗口。退出或开启隐私模式后清除模型对话。")
        nav.addWidget(caption)
        nav.addSpacing(6)
        history=QWidget()
        self.listing=layout(history,gap=2)
        self.recents=scroll(history)
        self.recents.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav.addWidget(self.recents,1)
        self.tools=item("设置","settings",self.options)
        self.tools.setAccessibleName("设置")
        nav.addWidget(self.tools)
        self.menu=QMenu(self)
        try:
            choices=halo_core.call("navigation",demo=api.demo)
        except halo_core.CoreError:
            choices=("attention","gpt","listen","controls","life","memory")
            if api.demo:
                choices+=("home","demo","scenes","platform")
        for key in choices:
            if key in ("life","demo"):
                self.menu.addSeparator()
            title,_,path=PAGES[key]
            action=self.menu.addAction(icon(path),title)
            action.triggered.connect(lambda checked=False,k=key:self.go(k))
            self.nav[key]=action
        self.body=QWidget()
        horizontal.addWidget(self.body,1)
        body=layout(self.body,gap=0)
        self.menu_btn=tool("panel","打开侧栏",self.toggle_side,size=36,glyph=20)
        self.back=tool("back","返回对话",lambda:self.go("chat"),size=36,glyph=21)
        self.nav["chat"]=self.back
        self.title=label("","bar")
        self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.title.setMinimumWidth(38)
        self.unread=button("提醒",self.open_reminders,"inline")
        self.unread.hide()
        self.badge=label("无声演示" if api.demo else "","quiet")
        self.badge.setVisible(api.demo)
        self.privacy=tool("private","开启隐私模式",self.protect,size=36,glyph=19)
        self.stop=button("停止",self.halt,"danger")
        self.stop.hide()
        self.quick=tool("new","新对话",self.new_chat,size=36)
        self.extra=tool("more","设置",self.options,size=36,glyph=20)
        actions=line(self.menu_btn,self.back,(self.title,1),self.unread,self.badge,self.stop,self.privacy,
                     self.quick,self.extra,gap=6)
        actions.setContentsMargins(15,11,16,9)
        body.addLayout(actions)
        self.stack=QStackedWidget()
        body.addWidget(self.stack,1)
        self.offline=QWidget()
        offline=layout(self.offline,pad=16)
        offline.addStretch()
        offline.addWidget(HaloMark(52),0,Qt.AlignCenter)
        self.reason=label("正在连接 Halo…","muted",wrap=True)
        self.reason.setAlignment(Qt.AlignCenter)
        offline.addWidget(self.reason)
        offline.addWidget(button("重新连接",api.poll),0,Qt.AlignCenter)
        offline.addStretch()
        self.stack.addWidget(self.offline)
        self.toast=label("","notice",wrap=True)
        self.toast.setParent(root)
        self.toast.hide()
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.toast.hide)
        self.privacy.setEnabled(False)
        self.go("chat")
        for key,fn in (("Ctrl+N",self.new_chat),("Ctrl+K",self.search),
                       ("Ctrl+B",self.toggle_side),("Esc",self.escape)):
            shortcut=QShortcut(QKeySequence(key),self)
            shortcut.activated.connect(fn)
        api.alert.connect(self.notice)
        api.navigate.connect(self.go)
        api.updated.connect(self.refresh)
        self.recent()
        self.panel()

    def options(self):
        if self.side.isVisible():
            pos=self.tools.mapToGlobal(self.tools.rect().topLeft())
            pos.setY(pos.y()-self.menu.sizeHint().height()-5)
        else:
            pos=self.extra.mapToGlobal(self.extra.rect().bottomRight())
            pos.setX(pos.x()-self.menu.sizeHint().width())
        self.menu.popup(pos)

    def toggle_side(self):
        if self.wide:
            self.pinned=not self.pinned
            if enabled() and self.isVisible():
                from PySide6.QtCore import QVariantAnimation, QEasingCurve
                if hasattr(self,"slide"):
                    self.slide.stop()
                    self.slide.deleteLater()
                self.slide=QVariantAnimation(self)
                self.slide.setDuration(180)
                self.slide.setEasingCurve(QEasingCurve.OutCubic)
                self.slide.setStartValue(self.side.width() if self.side.isVisible() else 0)
                self.slide.setEndValue(236 if self.pinned else 0)
                self.side.setVisible(True)
                self.slide.valueChanged.connect(lambda v:self.side.setFixedWidth(int(v)))
                self.slide.finished.connect(self.panel)
                self.slide.start()
                return
        else:
            self.compact_open=not self.compact_open
        self.panel()

    def panel(self):
        visible=self.pinned if self.wide else self.compact_open
        self.side.setVisible(visible)
        self.body.setVisible(self.wide or not visible)
        self.menu_btn.setVisible(not visible)
        self.extra.setVisible(not visible)
        self.quick.setVisible(not visible and self.width()>=490)
        self.side.setFixedWidth(236 if self.wide else self.width())
        self.heading()

    def search(self):
        if not self.side.isVisible():
            self.toggle_side()
        show=not self.find.isVisible()
        self.find.setVisible(show)
        if show:
            self.find.setFocus()
            self.find.selectAll()
        else:
            self.find.clear()

    def escape(self):
        if self.find.isVisible():
            self.search()
        elif self.compact_open and not self.wide:
            self.toggle_side()
        elif self.active!="chat":
            self.go("chat")

    def open_reminders(self):
        self.go("chat")
        if self.online_state:
            self.pages["chat"].show_inbox()

    def new_chat(self):
        self.go("chat")
        if self.online_state:
            self.pages["chat"].begin()

    def pick(self,thread):
        self.go("chat")
        if self.online_state:
            self.pages["chat"].begin(thread)

    def recent(self):
        erase(self.listing)
        chat=self.pages.get("chat")
        query=self.find.text().strip().casefold()
        count=0
        if chat:
            for thread in chat.threads:
                first=(thread.turns[0].q or "Halo 的提醒") if thread.turns else thread.draft
                if query and not (query in thread.draft.casefold() or
                        any(query in (t.q+"\n"+t.a).casefold() for t in thread.turns)):
                    continue
                title=" ".join(first.split())
                name=self.title.fontMetrics().elidedText(title,Qt.ElideRight,165)
                b=button(name.replace("&","&&"),lambda t=thread:self.pick(t),"nav")
                b.setToolTip(title)
                b.setCheckable(True)
                b.setChecked(thread is chat.thread and self.active=="chat")
                self.listing.addWidget(b)
                count+=1
        self.recents_label.setVisible(bool(count or query))
        if query and not count:
            self.listing.addWidget(label("  没有匹配的对话","quiet"))
        self.listing.addStretch()
        self.heading()

    def heading(self):
        if self.active!="chat":
            self.title.setText(PAGES[self.active][0])
            return
        chat=self.pages.get("chat")
        title=""
        if chat and chat.thread.turns:
            title=" ".join(chat.thread.turns[0].q.split()) or "Halo 的提醒"
        if not title:
            title="" if self.side.isVisible() else "Halo"
        self.title.setText(self.title.fontMetrics().elidedText(title,Qt.ElideRight,max(64,self.body.width()-300)))

    def notice(self,text):
        if not self.api.state:
            self.reason.setText(text)
            return
        self.toast.setText(text)
        self.toast.setFixedWidth(min(530,self.width()-48,self.toast.fontMetrics().horizontalAdvance(text)+44))
        self.toast.adjustSize()
        origin=self.body.x() if self.body.isVisible() else 0
        self.toast.move((self.width()+origin-self.toast.width())//2,13)
        self.toast.raise_()
        self.toast.show()
        appear(self.toast)
        self.timer.start(4200)

    def protect(self):
        if self.api.state.get("speech",{}).get("privacy"):
            self.go("controls")
        else:
            self.api.act("senses","privacy",{"enabled":True})

    def halt(self):
        if "listen" in self.pages:
            self.pages["listen"].debounce.stop()
        self.api.send("playback/stop")

    def go(self,key):
        if key=="writer":
            key="chat"
        if key not in PAGES:
            return
        self.active=key
        self.compact_open=False
        self.panel()
        self.nav["today"].setChecked(key=="today")
        self.back.setVisible(key!="chat")
        self.heading()
        name,cls,_=PAGES[key]
        self.setWindowTitle("Halo"+("  ·  "+name if key!="chat" else "")+("  |  无声演示" if self.api.demo else ""))
        if not self.api.state:
            return
        if key not in self.pages:
            page=self.pages[key]=cls(self.api)
            if key=="chat":
                page.historyChanged.connect(self.recent)
                box=page
            else:
                wrapper=QWidget()
                l=layout(wrapper,gap=0)
                l.setContentsMargins(19,10,19,20)
                l.addWidget(page)
                box=scroll(wrapper)
            self.boxes[key]=box
            self.stack.addWidget(box)
        previous=self.stack.currentWidget()
        self.stack.setCurrentWidget(self.boxes[key])
        if key!="chat" and previous is not self.boxes[key]:
            appear(self.boxes[key])
        self.pages[key].refresh(self.api.state)
        if key=="chat":
            self.pages[key].input.setFocus()
        self.recent()

    def refresh(self,data):
        flags=data.get("speech",{})
        count=sum(not r["seen"] for r in data.get("attention",{}).get("inbox",[]))
        self.unread.setVisible(count>0)
        self.unread.setText(f"提醒 {count}")
        guest=bool(flags.get("guest"))
        privacy=bool(flags.get("privacy"))
        if not data or (guest,privacy)!=self.last:
            self.toast.clear()
            self.toast.hide()
            self.find.clear()
            self.find.hide()
            for page in self.pages.values():
                page.refresh({})
        self.last=(guest,privacy)
        self.privacy.setEnabled(bool(data))
        self.privacy.setToolTip("查看隐私模式" if privacy else "开启隐私模式")
        self.privacy.setAccessibleName(self.privacy.toolTip())
        if not data:
            self.stack.setCurrentWidget(self.offline)
            self.online_state=False
            self.stop.hide()
            return
        busy=data["audio"]["playback"]["state"] in BUSY
        writing=data.get("writer",{}).get("busy") or data.get("gpt",{}).get("busy")
        self.stop.setVisible(bool(busy or (writing and self.active!="chat") or flags.get("active")))
        self.stop.setText("全部停止" if writing else "停止播放")
        if not self.online_state:
            self.online_state=True
            self.go(self.active)
        else:
            self.pages[self.active].refresh(data)
            if self.active!="chat" and "chat" in self.pages:
                self.pages["chat"].refresh(data)

    def resizeEvent(self,event):
        self.wide=self.width()>=960
        if hasattr(self,"body"):
            self.panel()
            self.heading()
        super().resizeEvent(event)

    def closeEvent(self,event):
        self.api.close()
        super().closeEvent(event)
