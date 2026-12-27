"""A native Windows endpoint selector and bounded, application-only gain controller."""
from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import (QComboBox,QLineEdit,QWidget,QCheckBox,QSlider,QSpinBox,
                               QSizePolicy,QBoxLayout)
from .theme import line,layout,label,button,card

NAMES={"open":"卧室开门","closed":"卧室关门","desk":"电脑前","night":"夜间"}
BUSY=("queued","starting","playing")


class ListenPage(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.state={}
        self.device_signature=None
        self.check=None
        self.columns=layout(self,h=True,gap=16)
        a=layout()
        b=layout()
        self.columns.addLayout(a,11)
        self.columns.addLayout(b,10)
        p=card(a)
        self.room=label("卧室试听","title")
        self.live=label("","context")
        p.addLayout(line(self.room,None,self.live))
        self.profile=QComboBox()
        for key,name in NAMES.items(): self.profile.addItem(name,key)
        self.profile.activated.connect(self.choose)
        p.addLayout(line(label("使用场景","subtitle"),(self.profile,1)))
        self.level=label()
        self.level.setStyleSheet("color:#105947;font-size:34px;font-weight:700")
        self.limit=QSpinBox()
        self.limit.setRange(1,60)
        self.limit.setSuffix("%")
        self.limit.setKeyboardTracking(False)
        self.limit.valueChanged.connect(self.change_limit)
        p.addLayout(line(label("Halo 音量","subtitle"),self.level,None,label("上限","muted"),self.limit))
        self.gain=QSlider(Qt.Orientation.Horizontal)
        self.gain.setAccessibleName("Halo 应用音量")
        self.gain.valueChanged.connect(self.level_changed)
        self.debounce=QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.flush)
        self.minus=button("−",lambda:self.gain.setValue(self.gain.value()-1))
        self.plus=button("＋",lambda:self.gain.setValue(self.gain.value()+1))
        p.addLayout(line(self.minus,(self.gain,1),self.plus))
        self.feedback=label("","muted",wrap=True)
        p.addWidget(self.feedback)
        self.delay=QComboBox()
        for seconds in (0,5,15,30,45,60,90):self.delay.addItem(f"{seconds} 秒后" if seconds else "立即播放",seconds)
        p.addLayout(line(label("延迟试听","subtitle"),None,self.delay))
        self.preview=button("试听同一句",lambda:api.send("voice/preview",{"delay":self.delay.currentData()}),"primary")
        self.stop=button("停止",self.halt,"danger")
        self.preview.setMinimumHeight(36)
        self.stop.setMinimumHeight(36)
        p.addLayout(line((self.preview,2),(self.stop,1)))
        self.save=button("保存当前档",self.store)
        self.use=button("设为默认晨报档",self.set_default)
        p.addLayout(line((self.save,1),(self.use,1)))
        self.saved=label("","muted",wrap=True)
        self.phrase=label("","muted",wrap=True)
        p.addWidget(self.saved)
        p.addWidget(self.phrase)
        a.addStretch()
        q=card(b,"电脑音箱")
        self.preset=QComboBox()
        self.preset.activated.connect(self.change_preset)
        self.device=QComboBox()
        for combo in (self.preset,self.device):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
            q.addWidget(combo)
        self.alias=QLineEdit()
        self.alias.setMaxLength(24)
        self.alias.setPlaceholderText("音箱别名")
        self.confirm=button("确认音箱",self.choose,"primary")
        q.addLayout(line((self.alias,1),self.confirm))
        self.details=label("","muted",wrap=True)
        q.addWidget(self.details)
        self.device.currentIndexChanged.connect(self.dev_info)
        r=card(b,"iPhone 配对")
        self.pair_status=label("","muted",wrap=True)
        self.digits=label("","title")
        self.extra=QCheckBox("另允许接续普通待办和本地指令")
        self.issue=button("生成配对码",lambda:api.send("pair/start"))
        self.approve=button("核对一致，允许",self.allow,"primary")
        self.cut=button("撤销并停止",lambda:api.send("pair/revoke"),"danger")
        r.addWidget(self.pair_status)
        r.addWidget(self.digits)
        r.addWidget(self.extra)
        r.addLayout(line((self.issue,1),(self.approve,1),self.cut))
        b.addStretch()

    def resizeEvent(self,event):
        self.columns.setDirection(QBoxLayout.Direction.TopToBottom if self.width()<810
                                  else QBoxLayout.Direction.LeftToRight)
        super().resizeEvent(event)

    def level_changed(self,value):
        self.level.setText(f"{value}%")
        self.preview.setEnabled(False)
        self.save.setEnabled(False)
        self.debounce.start(110)

    def flush(self):
        if not self.state:return
        if self.api.writing:
            self.debounce.start(100)
        elif self.state.get("epoch")==self.api.state.get("epoch"):
            self.api.send("audio/volume",{"volume":self.gain.value()})

    def halt(self):
        self.debounce.stop()
        self.api.send("playback/stop")

    def change_limit(self,value):
        self.debounce.stop()
        self.api.send("audio/limit",{"limit":value})

    def change_preset(self,*args):
        self.debounce.stop()
        self.api.send("voice/preset",{"name":self.preset.currentText()})

    def store(self):
        profile=self.state["audio"]["profile"]
        self.api.send("audio/profiles/"+profile,{},"PUT",lambda r:self.api.notice("已保存 "+NAMES[profile]) if r is not None else None)

    def set_default(self):
        self.api.send("audio/default",{"profile":self.state["audio"]["profile"]})

    def choose(self,*args):
        self.debounce.stop()
        if not self.device.currentData():
            self.api.notice("请核对默认外放音箱。")
            return
        self.api.send("audio/select",dict(profile=self.profile.currentData(),
            device_id=self.device.currentData(),alias=self.alias.text().strip() or "电脑房音箱"))

    def allow(self):
        if self.check:
            self.api.send("pair/approve",{"check":self.check,"companion":self.extra.isChecked()})

    def dev_info(self,*args):
        d=next((d for d in self.state.get("devices",[]) if d["id"]==self.device.currentData()),None)
        text="未找到可用的默认音箱。耳机、虚拟或未知输出已阻止。"
        if self.state.get("demo"):text="模拟输出，仅演练控制流程。不会发出真实声音。"
        elif d:
            text=f"系统音量 {d['volume']}%（只读）。"+("系统静音，已阻止外放。" if d["muted"]
                    else "请确认接的是外放音箱。换音色后重新校准。")
        self.details.setText(text)

    def hideEvent(self,event):
        self.extra.setChecked(False)
        super().hideEvent(event)

    def refresh(self,state):
        old=self.state
        self.state=state
        if old.get("epoch")!=state.get("epoch"):self.debounce.stop()
        if not state:
            self.digits.clear()
            self.alias.clear()
            self.device.clear()
            self.device_signature=self.check=None
            self.extra.setChecked(False)
            self.pair_status.clear()
            self.details.clear()
            return
        a=state["audio"]
        pb=a["playback"]
        active=pb["state"] in BUSY
        guarded=state["speech"]["privacy"] or state["speech"]["guest"]
        ready=bool(state.get("device_id")) and not guarded
        self.profile.setCurrentIndex(self.profile.findData(a["profile"]))
        self.room.setText("电脑试听" if a["profile"]=="desk" else "卧室试听")
        self.live.setText("无声演练" if state["demo"] else "电脑外放" if a["ready"] else "外放未就绪")
        if not self.gain.isSliderDown() and not self.debounce.isActive():
            with QSignalBlocker(self.gain):
                self.gain.setRange(0,a["limit"])
                self.gain.setValue(a["volume"])
            self.level.setText(f"{a['volume']}%")
        with QSignalBlocker(self.limit):
            self.limit.setValue(a["limit"])
        enabled=ready and not pb["morning"]
        self.limit.setEnabled(ready and not active)
        self.gain.setEnabled(enabled)
        self.minus.setEnabled(enabled and self.gain.value()>0)
        self.plus.setEnabled(enabled and self.gain.value()<a["limit"])
        self.preview.setEnabled(a["ready"] and not active and not self.debounce.isActive() and a["volume"]>0)
        self.stop.setEnabled(active)
        self.delay.setEnabled(not active)
        self.profile.setEnabled(not guarded and not active)
        self.save.setEnabled(ready and a["ready"] and not pb["morning"] and not self.debounce.isActive())
        self.use.setEnabled(a["ready"] and a["saved"] and not active and a["default_profile"]!=a["profile"])
        msg=a["reason"] or pb["message"]
        self.feedback.setText(f"将在 {pb['remaining']} 秒后试听" if pb["state"]=="queued" else msg)
        self.saved.setText(("本档已保存" if a["saved"] else "未保存，请先试听当前音量")+"  ·  晨报默认 "+NAMES.get(a["default_profile"],"未指定"))
        self.phrase.setText("试听内容　"+a.get("phrase",""))
        options=state["presets"] or [a["voice"]]
        if self.preset.count()!=len(options):
            self.preset.clear()
            self.preset.addItems(options)
        self.preset.setCurrentText(a["voice"])
        self.preset.setEnabled(not guarded and not active and len(options)>1)
        signature=[(d["id"],d["default"],d["kind"],d["name"]) for d in state["devices"]]
        if signature!=self.device_signature:
            self.device_signature=signature
            self.device.clear()
            for key,default,kind,name in signature:
                if default and kind=="speaker":self.device.addItem(name,key)
            if not self.device.count():self.device.addItem("没有可用的默认音箱",None)
        if not self.alias.hasFocus() and not self.alias.isModified():self.alias.setText(a["alias"])
        self.dev_info()
        self.confirm.setEnabled(bool(self.device.currentData()) and not guarded and not active)
        self.alias.setEnabled(not guarded and not active)
        self.device.setEnabled(not guarded and not active)
        p=state["pairing"]
        if self.check!=p["check"]:self.extra.setChecked(False)
        self.check=p["check"]
        exists=bool(p["connected"] or self.check or p["code"])
        text=("已授权对话与普通待办" if p.get("companion") else "仅授权音箱遥控") if p["connected"] else (
            "请在两端核对数字，默认仅授权试听、调音、停止与保存。" if self.check else
            "隐私或访客模式暂停配对。" if guarded else "仅在需要时从 Halo 托盘开放局域网。模拟器离线演练无需配对。")
        if exists:text+=f"　剩余 {p['expires']} 秒"
        if str(p["url"]).startswith("https://"):text+="\n"+p["url"]
        self.pair_status.setText(text)
        self.digits.setVisible(bool(self.check or p["code"]))
        self.digits.setText("核对号  "+self.check if self.check else "配对码  "+(p['code'] or ""))
        self.extra.setVisible(bool(self.check))
        self.approve.setVisible(bool(self.check))
        self.issue.setVisible(not exists)
        self.issue.setEnabled(p["enabled"])
        self.cut.setVisible(exists)
