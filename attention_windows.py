"""Opt-in Windows foreground classification and temporary silent Shell notices.

No foreground or input API runs at import time. Only the host's authorized
attention policy may call sample_context(). Raw process information stays local
to a single sample. There is no global hook, notification registration or log.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from functools import lru_cache
import ntpath
import threading
import time

_GAMES = frozenset({
    "r5apex.exe", "r5apex_dx12.exe", "r5apex_dx11.exe", "cs2.exe", "dota2.exe",
    "valorant-win64-shipping.exe", "league of legends.exe", "overwatch.exe",
    "fortniteclient-win64-shipping.exe", "tslgame.exe", "deltaforceclient-win64-shipping.exe",
    "deltaforceclient.exe", "genshinimpact.exe", "yuanshen.exe", "starrail.exe",
})
_MEETINGS = frozenset({
    "teams.exe", "ms-teams.exe", "zoom.exe", "voovmeeting.exe", "wemeetapp.exe",
    "wemeet.exe", "webex.exe", "webexmta.exe", "ciscocollabhost.exe", "rooms.exe",
})
_WORK = frozenset({
    "unrealeditor.exe", "ue4editor.exe", "blender.exe", "unity.exe", "resolve.exe",
    "maya.exe", "3dsmax.exe", "houdini.exe", "photoshop.exe", "illustrator.exe",
    "afterfx.exe", "adobe premiere pro.exe", "jianyingpro.exe", "capcut.exe",
    "figma.exe", "code.exe", "devenv.exe", "rider64.exe", "pycharm64.exe",
    "winword.exe", "excel.exe", "powerpnt.exe", "wps.exe", "et.exe", "wpp.exe",
})


class _LastInput(c.Structure):
    _fields_ = [("cbSize", w.UINT), ("dwTime", w.DWORD)]


class _Monitor(c.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result
    return fn


def _require(value):
    if not value:
        raise OSError("Windows 状态不可用")
    return value


@lru_cache(maxsize=1)
def _context_api():
    user = c.WinDLL("user32")
    kernel = c.WinDLL("kernel32")
    _bind(user, "GetLastInputInfo", w.BOOL, c.POINTER(_LastInput))
    _bind(kernel, "GetTickCount", w.DWORD)
    _bind(user, "GetForegroundWindow", w.HWND)
    _bind(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    _bind(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    _bind(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    _bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    _bind(user, "MonitorFromWindow", w.HMONITOR, w.HWND, w.DWORD)
    _bind(user, "GetMonitorInfoW", w.BOOL, w.HMONITOR, c.POINTER(_Monitor))
    _bind(user, "GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
    _bind(user, "ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
    return user, kernel


def _basename(kernel, pid):
    # PROCESS_QUERY_LIMITED_INFORMATION only. Never read process memory.
    handle = _require(kernel.OpenProcess(0x1000, False, pid))
    try:
        length = w.DWORD(32768)
        path = c.create_unicode_buffer(length.value)
        _require(kernel.QueryFullProcessImageNameW(handle, 0, path, c.byref(length)))
        return _require(ntpath.basename(path.value)).casefold()
    finally:
        kernel.CloseHandle(handle)


def _fullscreen(user, window):
    # Compare client coordinates, not maximized frames with invisible borders.
    display = _require(user.MonitorFromWindow(window, 0))
    info = _Monitor(c.sizeof(_Monitor))
    _require(user.GetMonitorInfoW(display, c.byref(info)))
    client = w.RECT()
    _require(user.GetClientRect(window, c.byref(client)))
    start, end = w.POINT(client.left, client.top), w.POINT(client.right, client.bottom)
    _require(user.ClientToScreen(window, c.byref(start)))
    _require(user.ClientToScreen(window, c.byref(end)))
    rect = info.rcMonitor
    return (start.x <= rect.left and start.y <= rect.top and end.x >= rect.right
            and end.y >= rect.bottom and rect.right > rect.left and rect.bottom > rect.top)


def sample_context() -> dict:
    """One authorized sample. Categories describe the foreground app, not intent."""
    try:
        user, kernel = _context_api()
        last = _LastInput(c.sizeof(_LastInput))
        _require(user.GetLastInputInfo(c.byref(last)))
        # Both values are 32-bit milliseconds and wrap every ~49.7 days.
        elapsed = (kernel.GetTickCount() - last.dwTime) & 0xFFFFFFFF
        window = _require(user.GetForegroundWindow())
        pid = w.DWORD()
        _require(user.GetWindowThreadProcessId(window, c.byref(pid)))
        app = _basename(kernel, _require(pid.value))
        full = _fullscreen(user, window)
        _require(window == user.GetForegroundWindow())
        if app in _GAMES:
            kind = "game"
        elif app in _MEETINGS:
            kind = "meeting"
        elif full and app != "explorer.exe":
            kind = "fullscreen"
        elif app in _WORK:
            kind = "work"
        else:
            kind = "normal"
        return {"kind": kind, "idle": elapsed // 1000}
    except (OSError, AttributeError, ValueError, c.ArgumentError):
        return {"kind": "unknown", "idle": 0}


# Windows SDK shellapi.h, NOTIFYICONDATAW (Vista+).
# https://learn.microsoft.com/windows/win32/api/shellapi/ns-shellapi-notifyicondataw
class _Icon(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
        ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
        ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
        ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", c.c_ubyte * 16), ("hBalloonIcon", w.HICON),
    ]


_NIM_ADD, _NIM_MODIFY, _NIM_DELETE, _NIM_SETVERSION = 0, 1, 2, 4
_NIF_MESSAGE, _NIF_ICON, _NIF_TIP, _NIF_INFO, _NIF_REALTIME = 1, 2, 4, 16, 64
_NIIF_INFO, _NIIF_NOSOUND, _NIIF_RESPECT_QUIET_TIME = 1, 16, 128
_CALLBACK = 0x8000 + 37  # WM_APP + 37
_SHOW, _HIDE, _TIMEOUT, _CLICK = 0x402, 0x403, 0x404, 0x405
_ACCEPTS_NOTIFICATIONS = 5


@lru_cache(maxsize=1)
def _notice_api():
    user = c.WinDLL("user32")
    shell = c.WinDLL("shell32")
    _bind(shell, "SHQueryUserNotificationState", w.LONG, c.POINTER(c.c_int))
    _bind(shell, "Shell_NotifyIconW", w.BOOL, w.DWORD, c.POINTER(_Icon))
    _bind(user, "DestroyIcon", w.BOOL, w.HICON)
    _bind(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
          c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
    _bind(user, "DestroyWindow", w.BOOL, w.HWND)
    _bind(user, "PeekMessageW", w.BOOL, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
    _bind(user, "DispatchMessageW", w.LPARAM, c.POINTER(w.MSG))
    _bind(user, "CallWindowProcW", w.LPARAM, c.c_void_p, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    name = "SetWindowLongPtrW" if c.sizeof(c.c_void_p) == 8 else "SetWindowLongW"
    user.set_proc = _bind(user, name, c.c_void_p, w.HWND, c.c_int, c.c_void_p)
    return user, shell


@contextmanager
def _message_window(user):
    # A message-only HWND owned by this short-lived worker. It never receives
    # keyboard focus, appears on screen or subscribes to other applications.
    hwnd = _require(user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, -3, None, None, None))
    previous = None
    events = []

    @c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    def proc(window, message, param, detail):
        if message == _CALLBACK:
            # NOTIFYICON_VERSION_4 stores the icon ID in the high word.
            if (detail >> 16) & 0xFFFF == 1:
                events.append(detail & 0xFFFF)
            return 0
        return user.CallWindowProcW(previous, window, message, param, detail)

    try:
        previous = _require(user.set_proc(hwnd, -4, proc))  # GWLP_WNDPROC
        yield hwnd, events
    finally:
        if previous:
            user.set_proc(hwnd, -4, previous)
        user.DestroyWindow(hwnd)


def _display(image, allowed, report, clicked):
    """One visible, silent, time-limited notification. Return on any uncertainty."""
    user, shell = _notice_api()
    state = c.c_int()
    if shell.SHQueryUserNotificationState(c.byref(state)) != 0 or state.value != _ACCEPTS_NOTIFICATIONS:
        return
    if not allowed():
        return
    with _message_window(user) as (hwnd, events):
        icon = _Icon(c.sizeof(_Icon), hwnd, 1, _NIF_MESSAGE | _NIF_ICON | _NIF_TIP, _CALLBACK)
        icon.szTip = "Halo · 打开提醒"
        icon.hIcon = _require(image.toHICON())
        added = False
        try:
            added = _require(shell.Shell_NotifyIconW(_NIM_ADD, c.byref(icon)))
            icon.uVersion = 4
            _require(shell.Shell_NotifyIconW(_NIM_SETVERSION, c.byref(icon)))
            icon.uFlags = _NIF_INFO | _NIF_REALTIME
            icon.szInfoTitle = "Halo"
            icon.szInfo = "有一条提醒，点击打开 Halo 查看。"
            icon.dwInfoFlags = _NIIF_INFO | _NIIF_NOSOUND | _NIIF_RESPECT_QUIET_TIME
            if not allowed():
                return
            _require(shell.Shell_NotifyIconW(_NIM_MODIFY, c.byref(icon)))
            # Shell submission alone is not evidence of an on-screen banner.
            deadline = time.monotonic() + 5
            message = w.MSG()
            shown = False
            while time.monotonic() < deadline and allowed():
                for _ in range(64):
                    if not user.PeekMessageW(c.byref(message), hwnd, 0, 0, 1):
                        break
                    user.DispatchMessageW(c.byref(message))
                for event in events:
                    if event in (_SHOW, _CLICK) and not shown:
                        shown = True
                        deadline = time.monotonic() + 30
                        report(True)
                    if event in (_CLICK, 0x400, 0x401) and allowed():
                        clicked()
                        return
                    if event in (_HIDE, _TIMEOUT):
                        return
                events.clear()
                time.sleep(.1)
        finally:
            if added:
                shell.Shell_NotifyIconW(_NIM_DELETE, c.byref(icon))
            user.DestroyIcon(icon.hIcon)
