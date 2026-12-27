from datetime import datetime
from PySide6.QtCore import Qt,QSize,QTimer
from PySide6.QtGui import QIcon,QPixmap,QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMainWindow,QWidget,QStackedWidget,QFrame,QApplication
from .theme import ASSET,button,label,scroll,line,layout,card
from .today import TodayPage,WriterPage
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
        p.addLayout(line(button("音箱和手机",lambda:api.go("listen")),button("查看设备范围",lambda:api.go("home")),self.cut,None))
        p=card(outer,"数据与操作")
        for t in ("语音需逐次确认，前台最多 8 秒，转写需核对。无后台录音或家庭视频输入。",
                  "待办、手记和对话保存在当前 Windows 账户。本地问答只处理单次输入，不自动写入时间线。",
                  "摄像头、健康、日历和付费服务未连接。插件演练只使用虚构目标，自动发布关闭。"):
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
 "today":("今天", TodayPage, "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 7v5l3 2"),
 "writer":("本地问答",WriterPage,"M3 5q0-2 2-2h14q2 0 2 2v11q0 2-2 2H9l-6 4zM8 9h8m-8 4h5"),
 "life":("生活与成长",LifePage,"M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z"),
 "memory":("私人时间线",MemoryPage,"M7 4h13v16H7zM3 7h5M3 12h5M3 17h5M11 8h5M11 12h3"),
 "listen":("声音与手机",ListenPage,"M3 10v4M7 6v12M12 3v18M17 7v10M21 10v4"),
 "demo":("晨报演练",DemoPage,"M2 18h20M6 21h12M6 18a6 6 0 0 1 12 0M12 3v4M4 7l2 2M18 9l2-2M2 13h2M20 13h2"),
 "scenes":("起床与情境",ScenesPage,"M5 19V5M12 19V5M19 19V5M2 9h6M9 15h6M16 10h6"),
 "home":("家与设备",HomePage,"M3 10 12 3l9 7v10h-6v-7H9v7H3z"),
 "platform":("开放平台",PlatformPage,"M12 3 3 8l9 5 9-5-9-5ZM3 12l9 5 9-5M3 16l9 5 9-5"),
 "controls":("权限与隐私",GuardPage,"M12 2 4 5v6q0 6 8 11 8-5 8-11V5Z M8 12l3 3 5-6")
}

def icon(d):
    data=('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="none" stroke="#25665b" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" d="'+d+'"/></svg>').encode()
    im=QPixmap(48,48)
    im.fill(Qt.GlobalColor.transparent)
    painter=QPainter(im)
    QSvgRenderer(data).render(painter)
    painter.end()
    return QIcon(im)


class MainWindow(QMainWindow):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.setWindowIcon(QIcon(str(ASSET/"halo.png")))
        self.setMinimumSize(870,580)
        self.resize(1280,850)
        self.nav={}
        self.pages={}
        self.boxes={}
        self.last=None
        self.active="today"
        self.session=None
        root=QWidget()
        root.setObjectName("desk")
        self.setCentralWidget(root)
        pane=layout(root,h=True,gap=0)
        side=QWidget()
        side.setObjectName("side")
        side.setFixedWidth(192)
        pane.addWidget(side)
        nav=layout(side,pad=13,gap=3)
        mark=label()
        mark.setPixmap(QPixmap(str(ASSET/"halo.png")).scaled(37,37,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        nav.addSpacing(7)
        nav.addLayout(line(mark,label("Halo","brand"),None,gap=11))
        nav.addSpacing(8)
        for key,(name,_,drawing) in PAGES.items():
            if key in ("today","listen","platform"):
                nav.addSpacing(10)
                nav.addWidget(label("   "+{"today":"个人空间","listen":"家与日常","platform":"管理"}[key],"muted"))
            b=button("   "+name,lambda k=key:self.go(k),"nav")
            b.setIcon(icon(drawing))
            b.setIconSize(QSize(19,19))
            b.setCheckable(True)
            self.nav[key]=b
            nav.addWidget(b)
        nav.addStretch()
        self.online=label("正在连接主机","context")
        nav.addWidget(self.online)
        body=layout(pad=22,gap=15)
        pane.addLayout(body,1)
        self.title=label("今天","bar")
        self.date=label("","muted")
        self.privacy=button("隐私模式",self.protect)
        self.stop=button("停止播放",self.halt,"danger")
        body.addLayout(line(self.title,self.date,None,
             label("无声演示" if api.demo else "本机运行","context"),self.privacy,self.stop,gap=12))
        self.stack=QStackedWidget()
        body.addWidget(self.stack,1)
        self.offline=QWidget()
        off=layout(self.offline,pad=16)
        off.addStretch()
        p=card(off,"正在连接 Halo")
        self.reason=label("本机服务首次启动需要加载中文语音。请稍候…","muted",wrap=True)
        p.addWidget(self.reason)
        p.addLayout(line(button("重新连接",api.poll),None))
        off.addStretch()
        self.stack.addWidget(self.offline)
        self.footer=label("仅本机处理    ·    无后台采集    ·    付费调用与自动发布已关闭","muted")
        body.addWidget(self.footer)
        self.toast=label("","notice",wrap=True)
        self.toast.setParent(root)
        self.toast.hide()
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.toast.hide)
        self.online_state=False
        api.alert.connect(self.notice)
        api.navigate.connect(self.go)
        api.updated.connect(self.refresh)
        self.go("today")
        self.privacy.setEnabled(False)
        self.stop.setEnabled(False)

    def notice(self,text):
        if not self.api.state:
            self.reason.setText(text)
            return
        self.toast.setText(text)
        self.toast.setFixedWidth(min(560,self.width()-250))
        self.toast.adjustSize()
        self.toast.move((self.width()-self.toast.width()+165)//2,self.height()-self.toast.height()-50)
        self.toast.raise_()
        self.toast.show()
        self.timer.start(4000)

    def protect(self):
        if self.api.state.get("speech",{}).get("privacy"):self.go("controls")
        else:self.api.act("senses","privacy",{"enabled":True})

    def halt(self):
        if "listen" in self.pages:self.pages["listen"].debounce.stop()
        self.api.send("playback/stop")

    def go(self,key):
        if key not in PAGES:return
        self.active=key
        name,cls,_=PAGES[key]
        for k,b in self.nav.items():b.setChecked(k==key)
        self.title.setText(name)
        self.setWindowTitle("Halo  ·  "+name+("  |  无声演示" if self.api.demo else ""))
        if not self.api.state:return
        if key not in self.pages:
            self.pages[key]=cls(self.api)
            self.boxes[key]=scroll(self.pages[key])
            self.stack.addWidget(self.boxes[key])
        self.stack.setCurrentWidget(self.boxes[key])
        self.pages[key].refresh(self.api.state)

    def refresh(self,data):
        flags=data.get("speech",{})
        guest=bool(flags.get("guest"))
        privacy=bool(flags.get("privacy"))
        hide=not data or (guest,privacy)!=self.last
        if hide:
            self.toast.clear()
            self.toast.hide()
            for p in self.pages.values():p.refresh({})
        self.last=(guest,privacy)
        self.privacy.setEnabled(bool(data))
        self.privacy.setText("隐私已开启" if privacy else "隐私模式")
        self.online.setText("●  主机在线" if data else "主机离线")
        if not data:
            self.stack.setCurrentWidget(self.offline)
            self.online_state=False
            self.stop.setEnabled(False)
            return
        self.date.setText(datetime.now().strftime("%m 月 %d 日  ")+"星期"+"一二三四五六日"[datetime.now().weekday()])
        busy=data["audio"]["playback"]["state"] in BUSY
        writing=data.get("writer",{}).get("busy")
        self.stop.setEnabled(bool(busy or writing or flags.get("active")))
        self.stop.setText("全部停止" if writing else "停止播放")
        self.footer.setText(("前台语音授权中" if flags.get("active") else "无后台采集")+"    ·    付费调用与自动发布已关闭    ·    关闭窗口后可从托盘退出主机")
        if not self.online_state:
            self.online_state=True
            self.go(self.active)
        else:
            self.pages[self.active].refresh(data)

    def resizeEvent(self,event):
        small=self.height()<710
        if hasattr(self,"nav"):
            for b in self.nav.values():
                b.setStyleSheet("min-height:21px;padding:3px 14px" if small else "")
        super().resizeEvent(event)

    def closeEvent(self,event):
        self.api.close()
        super().closeEvent(event)
