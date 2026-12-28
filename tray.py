"""User-session controls. No login task, external service or firewall change."""
import os
from pathlib import Path
import threading
import time
from attention_windows import _display
from desktop.open_app import open_window


class _TrayAttention:
    """Only an approved pending item starts the short-lived Windows worker."""
    def __init__(self, host, image):
        self.host = host
        self.image = image
        self.clicked = threading.Event()
        self.cancel = threading.Event()
        self.worker = self.quiet_worker = None
        self.status = ""
        self.status_until = self.next_check = 0

    def _note(self, text):
        self.status_until = time.monotonic() + 30
        self.status = text

    def _active(self):
        host = self.host
        return not (host.closing.is_set() or host.guest or host.privacy) and host.active()

    def open_reminders(self):
        if self._active():
            self.status = ""
            try:
                open_window(self.host.demo, reminders=True)
            except OSError:
                self._note("无法打开提醒，请从 Halo 应用查看")

    def _quiet(self):
        try:
            if self._active():
                self.host.attention.quiet_today()
                self._note("今天别催已开启")
        except Exception:
            self._note("请打开提醒，核对今天别催状态")

    def quiet_today(self):
        self.cancel.set()
        if not self.quiet_worker or not self.quiet_worker.is_alive():
            self.quiet_worker = threading.Thread(target=self._quiet, name="HaloQuiet", daemon=True)
            self.quiet_worker.start()

    def _deliver(self):
        identifier = None
        reported = False
        check_after = 0
        session = self.host.attention.delivery_session

        def allowed():
            nonlocal check_after
            host = self.host
            if self.cancel.is_set() or host.demo or host.privacy or host.guest or host.closing.is_set():
                return False
            owner = host.attention
            if session != owner.delivery_session:
                return False
            if identifier is None:
                options = owner.options
                return options["enabled"] and options["notifications"] and host.active()
            # Recheck before submission, then at most twice per second while
            # visible. The owner also checks for a completed or canceled task.
            now = time.monotonic()
            if reported and now < check_after:
                return True
            check_after = now + .5
            return owner.notice_allowed(identifier)

        def report(ok):
            nonlocal reported
            if not reported:
                reported = True
                self.host.attention.notice_result(identifier, ok)
                if not self.cancel.is_set():
                    self._note("" if ok else "系统提醒未确认，请打开提醒查看")

        try:
            item = self.host.attention.take_notice() if allowed() else None
            if item:
                identifier = item["id"]
                try:
                    if allowed():
                        _display(self.image, allowed, report, self.clicked.set)
                finally:
                    report(False)
        except Exception:
            # Keep the local entry. Never retry with an audible notification.
            self._note("系统提醒未确认，请打开提醒查看")

    def refresh(self):
        host = self.host
        now = time.monotonic()
        if now >= self.status_until:
            self.status = ""
        if host.demo or host.privacy or host.guest or host.closing.is_set():
            self.cancel.set()
            self.clicked.clear()
            return
        if self.clicked.is_set():
            self.clicked.clear()
            self.open_reminders()
        if (now < self.next_check or (self.worker and self.worker.is_alive()) or
                (self.quiet_worker and self.quiet_worker.is_alive()) or
                not host.attention.pending_notice):
            return
        self.next_check = now + 1
        self.cancel.clear()
        self.worker = threading.Thread(target=self._deliver, name="HaloNotice", daemon=True)
        self.worker.start()



class PrivateLink:
    """The WinUI pairing dialog is the only place which enables the 30 minute listener."""
    def __init__(self,host,server,folder):
        self.host,self.server,self.folder=host,server,folder
        self.listener=None
        self.deadline=0
        self.details={}

    def close(self):
        with self.host.lock:
            old,self.listener=self.listener,None
            self.details={}
            if old:
                self.host.revoke()
                self.host.pair.lan=""
                self.host.pair.qr=None
                threading.Thread(target=old.end,daemon=True).start()

    def act(self,action,data):
        from playback import require
        import lan
        host=self.host
        if action=="disable" and not data:
            self.close()
            return {}
        require(not host.privacy and not host.guest and host.active())
        if action=="list" and not data:
            return dict(options=[dict(ip=ip,subnet=str(net)) for ip,net in lan.addresses()])
        require(action=="enable" and set(data)=={"ip","subnet","confirmed"} and data["confirmed"] is True)
        require(not self.listener and not host.sound.cancel and not host.listen_ticket and not host.cloud.running
                and not host.cloud.monitoring(),
                "请先结束通话、配对入口或播放。")
        ip=data["ip"]
        match=next((net for addr,net in lan.addresses() if addr==ip and str(net)==data["subnet"]),None)
        require(match is not None,"网络状态有变化，请重新核对。")
        port=self.server.server_port+1000
        target=f"https://{ip}:{port}/phone"
        try:
            context,certificate,digest=lan.prepare(self.folder/"tls",ip)
            qr=lan.qr(target)
            require(host.active() and (ip,match) in lan.addresses())
            listener=type(self.server)(ip,port,tls=context,subnet=match)
            self.listener=listener
            host.revoke()
            host.pair.lan,host.pair.qr=target,qr
            self.details=dict(certificate=str(certificate),digest=digest)
            self.deadline=time.monotonic()+1800
            listener.start(host)
        except Exception:
            self.close()
            raise ValueError("局域网入口未开启，请核对依赖、网络和证书。") from None
        return self.details

class ShellImage:
    def toHICON(self):
        import ctypes as c
        from ctypes import wintypes as w
        from attention_windows import _bind
        user=c.WinDLL("user32")
        load=_bind(user,"LoadImageW",w.HANDLE,w.HINSTANCE,w.LPCWSTR,w.UINT,c.c_int,c.c_int,w.UINT)
        path=Path(__file__).parent/"release"/"HaloConnect"/"Halo.ico"
        image=load(None,str(path),1,32,32,16) if path.is_file() else None
        if not image:
            icon=_bind(user,"LoadIconW",w.HICON,w.HINSTANCE,c.c_void_p)(None,32512)
            image=_bind(user,"CopyIcon",w.HICON,w.HICON)(icon)
        return image

def run_tray(host,server,folder,auto_open):
    """The taskbar icon is a Windows shell surface. All application panels live in WinUI."""
    import ctypes as c
    from ctypes import wintypes as w
    from attention_windows import _notice_api,_bind,_message_window,_Icon,_CALLBACK
    user,shell=_notice_api()
    image=ShellImage()
    notices=_TrayAttention(host,image)
    link=host.private_link=PrivateLink(host,server,folder)
    name="Halo · 无声演示" if host.demo else "Halo"
    def show(panel=""):
        if host.active():
            try:open_window(host.demo,panel=panel)
            except OSError:notices._note("请先构建 WinUI 3 应用")
    choices=[
        ("打开 Halo",show),("打开提醒",notices.open_reminders),("今天别催",notices.quiet_today),
        ("停止播放、倒计时与生成",host.stop),("开启隐私模式",host.hide),
        ("iPhone 配对与证书…",lambda:show("pair")),("撤销手机配对并停止",host.revoke),
        ("关闭局域网入口",link.close),("打开说明",lambda:os.startfile(str(Path(__file__).with_name("README.md")))),
        ("停止并退出",host.closing.set)]
    create=_bind(user,"CreatePopupMenu",w.HMENU)
    append=_bind(user,"AppendMenuW",w.BOOL,w.HMENU,w.UINT,c.c_size_t,w.LPCWSTR)
    track=_bind(user,"TrackPopupMenu",w.UINT,w.HMENU,w.UINT,c.c_int,c.c_int,c.c_int,w.HWND,c.c_void_p)
    destroy=_bind(user,"DestroyMenu",w.BOOL,w.HMENU)
    focus=_bind(user,"SetForegroundWindow",w.BOOL,w.HWND)
    point=_bind(user,"GetCursorPos",w.BOOL,c.POINTER(w.POINT))
    def popup(hwnd):
        handle=create()
        try:
            append(handle,1,0,name)
            for i,(label,_) in enumerate(choices,1):
                if i in (1,4,6,10):append(handle,0x800,0,None)
                append(handle,0,i,label)
            p=w.POINT()
            if point(c.byref(p)):
                focus(hwnd)
                n=track(handle,0x102,p.x,p.y,0,hwnd,None)
                if 0<n<=len(choices):choices[n-1][1]()
        finally:destroy(handle)

    with _message_window(user) as (hwnd,events):
        icon=_Icon(c.sizeof(_Icon),hwnd,1,1|2|4,_CALLBACK)
        icon.szTip=name
        icon.hIcon=image.toHICON()
        msg=w.MSG()
        try:
            if auto_open:show()
            due=0
            while not host.closing.wait(.035):
                now=time.monotonic()
                if now>=due:
                    if link.listener and (host.privacy or host.guest or not host.active() or now>=link.deadline):link.close()
                    notices.refresh()
                    icon.szTip=(name+" · "+("局域网" if link.listener else "仅本机")+"\n"+(notices.status or host.privacy_status()))[:123]
                    if not shell.Shell_NotifyIconW(1,c.byref(icon)):
                        shell.Shell_NotifyIconW(0,c.byref(icon))
                        icon.uVersion=4
                        shell.Shell_NotifyIconW(4,c.byref(icon))
                    due=now+.35
                while user.PeekMessageW(c.byref(msg),hwnd,0,0,1):
                    user.DispatchMessageW(c.byref(msg))
                while events:
                    event=events.pop(0)
                    if event in (0x203,0x401):show()
                    elif event in (0x7b,0x205):popup(hwnd)
        finally:
            notices.cancel.set()
            shell.Shell_NotifyIconW(2,c.byref(icon))
            user.DestroyIcon(icon.hIcon)
            link.close()
