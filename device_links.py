"""Short-lived owner-window bridge. Receives one DPAPI envelope via stdin.
There is no phone, GPT, plugin, command-line secret or HTTP execution route.
"""
import base64
from contextlib import closing
import http.client
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
from urllib.parse import quote

from storage import Store, protect
from oura_link import LinkError, check
import oura_link
import oura_watch

LAN=tuple(map(IPv4Network,("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")))


def camera_url(profile):
    check(isinstance(profile,dict) and set(profile)=={"ip","user","password"},"请填写摄像机的本地信息。")
    ip,user,password=(profile[k] for k in ("ip","user","password"))
    try:
        addr=IPv4Address(ip if type(ip) is str else "")
    except ValueError:
        raise LinkError("请填写 TP-LINK 摄像机的局域网 IPv4 地址。") from None
    check(any(addr in network for network in LAN) and not ip.endswith((".0",".255")),
          "仅支持私有局域网内的一台摄像机。")
    check(all(isinstance(s,str) and 0<len(s)<=128 and s.isprintable() for s in (user,password)),
          "请填写摄像机本地账号和密码。")
    return f"rtsp://{quote(user,safe='')}:{quote(password,safe='')}@{addr}:554/stream2"


def emit(**fields):
    print(json.dumps(fields,ensure_ascii=True,separators=(",",":")),flush=True)


def preview(profile,ready,output=emit):
    url=camera_url(profile)
    # TCP interleaving. Ask the demuxer for video only. No recording, audio renderer or cache.
    for key in tuple(os.environ):
        if key.startswith(("OPENCV_","FFREPORT","AV_LOG_")) or key.lower().endswith("_proxy"):
            os.environ.pop(key,None)
    os.environ.update(OPENCV_LOG_LEVEL="SILENT",OPENCV_FFMPEG_LOGLEVEL="-8",
        OPENCV_FFMPEG_CAPTURE_OPTIONS="rtsp_transport;tcp|allowed_media_types;video|fflags;nobuffer|protocol_whitelist;tcp,rtp,rtsp")
    import cv2
    cv2.setNumThreads(1)
    source=cv2.VideoCapture()
    try:
        check(source.open(url,cv2.CAP_FFMPEG,[cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,7000,
              cv2.CAP_PROP_READ_TIMEOUT_MSEC,4500]),"没有连接到摄像机。请核对地址、设备密码和 RTSP 子码流权限。")
        sent=0
        while True:
            ok,frame=source.read()
            check(ok and frame is not None,"画面已中断，点击预览可重新连接。")
            t=time.monotonic()
            if sent and t-sent<.095:
                continue
            h,w=frame.shape[:2]
            check(0<h<=2160 and 0<w<=3840,"子码流尺寸异常，已停止。")
            scale=min(640/w,360/h,1)
            if scale<1:
                frame=cv2.resize(frame,(max(1,round(w*scale)),max(1,round(h*scale))))
            bgra=cv2.cvtColor(frame,cv2.COLOR_BGR2BGRA)
            if not sent:
                ready()
            output(width=bgra.shape[1],height=bgra.shape[0],pixels=base64.b64encode(bgra).decode("ascii"))
            sent=t
    finally:
        source.release()


def owner(epoch):
    home=Path(os.environ["LOCALAPPDATA"])/"Halo"/"local"
    runtime=home/"runtime.sqlite3"
    check(runtime.is_file() and not runtime.is_symlink(),"主机未连接。")
    with closing(sqlite3.connect(runtime.as_uri()+"?mode=ro",uri=True,timeout=.5)) as db:
        raw=db.execute("SELECT value FROM prefs WHERE id=1").fetchone()[0]
    active=json.loads(protect(raw,read=True))
    slot=active["slot"]
    check(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,50}",slot),"当前档案不可用。")
    folder=home/("profile-"+slot)
    check(folder.is_dir() and not folder.is_symlink() and not (folder/"device-links.sqlite3").is_symlink(),
          "本地连接档案不可用。")
    c=http.client.HTTPConnection("127.0.0.1",8865,timeout=3)
    try:
        c.request("GET","/v1/state",headers={"Authorization":"Bearer "+active["desktop"],"Origin":"http://127.0.0.1:8865"})
        r=c.getresponse()
        check(r.status==200,"请返回已解锁的个人版。")
        v=json.loads(r.read(4194304))
        check(v["role"]=="desktop" and v["demo"] is False and not v["speech"]["guest"]
              and not v["speech"]["privacy"] and epoch and v["epoch"]==epoch,"隐私或会话状态已变化，请重新打开。")
    finally:
        c.close()
    return Store(folder/"device-links.sqlite3")


def run(req,db,output=emit):
    action=req["action"]
    records=db.load()
    def status(**more):
        if records.get("oura"):
            more.setdefault("mode",records["oura"].get("mode","sleep"))
            if action in ("connect_oura","reconnect_oura","sleep") or action.startswith("wake_"):
                more["wake"]=oura_watch.summary(records["oura"],oura_watch.local_now())
        output(oura=bool(records.get("oura")),camera=bool(records.get("camera")),**more)
    if action in ("status","wake_status"):
        return status()
    check(req.get("approved") is True,"请在个人版里核对连接范围。")
    if action.startswith("wake_"):
        with db.edit() as records:
            oura_watch.change(records.get("oura"),action,req.get("profile"),oura_watch.local_now())
        return status()
    if action in ("forget_camera","forget_oura"):
        check(req.get("confirmed") is True,"请确认断开连接。")
        with db.edit() as records:
            records.pop(action.split("_")[1],None)
        return status()
    if action in ("connect_oura","reconnect_oura","sleep"):
        if action in ("connect_oura","reconnect_oura"):
            mode=req.get("mode","sleep")
            if action=="reconnect_oura":
                old=records.get("oura")
                check(old and req.get("confirmed") is True,"请确认重新授权。")
                client,secret=old["client"],old["secret"]
            else:
                check(not records.get("oura"),"请先断开已有连接。")
                client,secret=req["client"],req["secret"]
            # A cancelled re-authorization must not erase the previous connection.
            grant=oura_link.connect(client,secret,mode)
            with db.edit() as latest:
                # An explicit new grant starts without any other account's observations.
                check(latest.get("oura")==records.get("oura") or
                      (action=="reconnect_oura" and latest.get("oura",{}).get("refresh")==old.get("refresh")),
                      "连接已变化，请重新打开健康页。")
                latest["oura"]=grant
                records=latest
        check(records.get("oura"),"请先连接 Oura。")
        try:
            account=oura_link.current(db)
            if account.get("mode","sleep")=="sleep":
                result=dict(nights=oura_link.nights(account,None))
            else:
                result=oura_link.health(account,None)
            records=db.load()
            check(records.get("oura",{}).get("access")==account.get("access"),"Oura 连接已变化，请刷新。")
            return status(mode=account.get("mode","sleep"),**result)
        except LinkError as exc:
            return status(error=str(exc))
    if action in ("connect_camera","preview"):
        new=action=="connect_camera"
        check(not new or not records.get("camera"),"请先断开已有连接。")
        config=req.get("profile") if new else records.get("camera")
        def first():
            if new:
                with db.edit() as latest:
                    check(not latest.get("camera"),"摄像机连接已变化。")
                    latest["camera"]=config
                records.update(latest)
            status(stream=True)
        return preview(config,first,output)
    raise LinkError("不支持的连接操作。")


def main():
    # Waiting on the parent-owned pipe also ends the worker if the window crashes.
    pipe=sys.stdin.buffer
    raw=pipe.readline(32769)
    if not raw.endswith(b"\n") or len(raw)>32768:
        return
    def watch():
        pipe.read(1)
        os._exit(0)
    threading.Thread(target=watch,daemon=True).start()
    try:
        request=json.loads(protect(base64.b64decode(raw.strip(),validate=True),read=True))
        run(request,owner(request["epoch"]))
    except LinkError as exc:
        emit(error=str(exc))
    except Exception:
        emit(error="设备连接未完成。请核对本机环境、网络与授权。")
    finally:
        os._exit(0)


if __name__=="__main__":
    main()
