"""Asynchronous, loopback-only JSON client. Never send a credential on the command line."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from PySide6.QtCore import QObject, Signal, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkProxy

from storage import protect


def credential(demo):
    db=Path(os.environ["LOCALAPPDATA"])/"Halo"/("demo" if demo else "local")/"runtime.sqlite3"
    if not db.is_file() or db.is_symlink():
        return ""
    try:
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=.2)) as conn:
            val=conn.execute("SELECT value FROM prefs WHERE id=1").fetchone()
        return json.loads(protect(val[0],read=True)).get("desktop","") if val else ""
    except (OSError,ValueError,sqlite3.Error,TypeError):
        return ""


class Bridge(QObject):
    updated=Signal(dict)
    alert=Signal(str)
    navigate=Signal(str)
    def __init__(self,demo=False,*,port=None,token=None):
        super().__init__()
        self.demo=demo
        self.token=token or ""
        self.injected=bool(token)
        self.base="http://127.0.0.1:"+str(port or (8866 if demo else 8865))
        self.state={}
        self.manager=QNetworkAccessManager(self)
        self.manager.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.poller=QTimer(self)
        self.poller.timeout.connect(self.poll)
        self.poller.setInterval(950)
        self.reading=self.writing=False
        self.sequence=0
        self.closed=False

    def start(self):
        self.poller.start()
        self.poll()

    def close(self):
        self.closed=True
        self.poller.stop()
        self.sequence+=1
        self.state={}
        self.token=""

    def notice(self,text):
        self.alert.emit(str(text))

    def go(self,key):
        self.navigate.emit(key)

    def poll(self):
        if self.closed or self.reading or self.writing:
            return
        if not self.token:
            self.token=credential(self.demo)
        if not self.token:
            return
        self._request("state",None,"GET",None)

    def act(self,area,action,data=None,done=None):
        self.send("work/"+area,{"action":action,"data":data or {}},done=done)

    def send(self,path,body=None,method="POST",done=None):
        emergency=(path in ("playback/stop","pair/revoke") or
                   (path=="work/senses" and body and body.get("action") in ("privacy","guest")
                    and body.get("data",{}).get("enabled")))
        if self.closed or not self.token or (not emergency and (self.writing or not self.state)):
            self.notice("请等待上一次操作返回，或检查主机连接。")
            if done: done(None)
            return
        self._request(path,body or {},method,done)

    def recognize(self,pcm,ticket,done):
        if self.closed or self.writing or not self.token or not self.state:
            done(None)
            return
        self._request("speech/pcm",pcm,"POST",done,ticket)

    def realtime(self,pcm,ticket,done):
        if self.closed or self.writing or not self.token or not self.state:
            done(None)
            return
        self._request("speech/realtime",pcm,"POST",done,ticket)

    def _request(self,path,body,method,done,ticket=None):
        self.sequence+=1
        serial=self.sequence
        req=QNetworkRequest(QUrl(self.base+"/v1/"+path))
        req.setTransferTimeout(16000 if ticket else 6500)
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        def header(key,value): req.setRawHeader(key.encode(),value.encode("ascii"))
        header("Authorization","Bearer "+self.token)
        header("Origin",self.base)
        header("Cache-Control","no-store")
        if method=="GET":
            self.reading=True
            reply=self.manager.get(req)
        else:
            self.writing=True
            header("X-Request-ID",uuid4().hex)
            header("X-Control-Epoch",self.state.get("epoch",""))
            if ticket:
                header("Content-Type","application/octet-stream")
                header("X-Voice-Ticket",ticket)
                payload=body
            else:
                header("Content-Type","application/json")
                payload=json.dumps(body,ensure_ascii=False).encode()
            reply=self.manager.sendCustomRequest(req,method.encode(),payload)

        def finish():
            code=reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            raw=bytes(reply.readAll())
            reply.deleteLater()
            if method=="GET": self.reading=False
            elif serial==self.sequence: self.writing=False
            if self.closed: return
            if serial!=self.sequence:
                if done: done(None)
                return
            try: data=json.loads(raw)
            except (ValueError,RecursionError): data={}
            if not isinstance(data,dict): data={}
            if code==200 and path=="speech/pcm" and data.get("text"):
                done(data)
                return
            if code==200 and data.get("role")=="desktop" and "audio" in data and data.get("demo")==self.demo:
                result=data.pop("result",{})
                self.state=data
                interval=180 if data.get("gpt",{}).get("busy") else 950
                if self.poller.interval()!=interval: self.poller.setInterval(interval)
                self.updated.emit(data)
                if done: done(result)
                return
            if code in (401,423) or code not in (400,403,409):
                if not self.injected: self.token=""
                self.state={}
                self.updated.emit({})
            self.notice(data.get("error") or "主机暂时不可用。未重试本次操作。")
            if done: done(None)
        reply.finished.connect(finish)
