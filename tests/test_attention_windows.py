"""Windows attention tests. Never inspect the user's desktop or post a notification."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import attention_windows as a
import tray


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.user, self.kernel = Mock(), Mock()
        self.enterContext(patch.object(a, "_context_api", return_value=(self.user, self.kernel)))
        self.name = "editor.exe"
        self.user.GetForegroundWindow.return_value = 81
        self.kernel.GetTickCount.return_value = 45678
        self.kernel.OpenProcess.return_value = 55
        self.full = False

        def last_input(p):
            self.assertEqual(p._obj.cbSize, c.sizeof(a._LastInput))
            p._obj.dwTime = 10000
            return True

        def thread_id(hwnd, p):
            p._obj.value = 234
            return 123

        def path(handle, flags, buf, length):
            buf.value = "C:\\synthetic\\do-not-emit\\" + self.name
            return True

        def info(monitor, p):
            p._obj.rcMonitor = w.RECT(-1920, 100, 0, 1180)
            return True

        def client(hwnd, p):
            p._obj.right = 1920
            p._obj.bottom = 1080 if self.full else 1040
            return True

        def convert(hwnd, p):
            p._obj.x -= 1920
            p._obj.y += 100
            return True

        self.user.GetLastInputInfo.side_effect = last_input
        self.user.GetWindowThreadProcessId.side_effect = thread_id
        self.kernel.QueryFullProcessImageNameW.side_effect = path
        self.user.GetMonitorInfoW.side_effect = info
        self.user.GetClientRect.side_effect = client
        self.user.ClientToScreen.side_effect = convert

    def test_only_class_and_seconds_returned(self):
        for name, kind in [
            ("r5apex.exe", "game"), ("r5APEX_dx12.EXE", "game"), ("League of Legends.exe", "game"),
            ("Zoom.exe", "meeting"), ("MS-Teams.EXE", "meeting"), ("wemeetapp.exe", "meeting"),
            ("UnrealEditor.exe", "work"), ("Resolve.exe", "work"), ("code.exe", "work"),
            ("unknown-tool.exe", "normal"), ("fake-Zoom.exe", "normal"),
        ]:
            with self.subTest(app=name):
                self.name = name
                self.assertEqual(a.sample_context(), {"kind": kind, "idle": 35})
        self.kernel.OpenProcess.assert_called_with(0x1000, False, 234)
        self.kernel.CloseHandle.assert_called_with(55)
        self.assertEqual(self.kernel.CloseHandle.call_count, self.kernel.OpenProcess.call_count)
        self.assertEqual({call[0] for call in self.user.mock_calls},
                         {"GetForegroundWindow", "GetLastInputInfo", "GetWindowThreadProcessId",
                          "MonitorFromWindow", "GetMonitorInfoW", "GetClientRect", "ClientToScreen"})

    def test_fullscreen_negative_monitor_and_maximized_work_area(self):
        self.assertEqual(a.sample_context()["kind"], "normal")
        self.full = True
        self.assertEqual(a.sample_context()["kind"], "fullscreen")
        for self.name, expected in (("explorer.exe", "normal"), ("r5apex.exe", "game"),
                                    ("zoom.exe", "meeting")):
            self.assertEqual(a.sample_context()["kind"], expected)

    def test_tick_wrap(self):
        def last(p):
            p._obj.dwTime = 0xFFFFFFFF - 1500
            return True

        self.user.GetLastInputInfo.side_effect = last
        self.kernel.GetTickCount.return_value = 1600
        self.assertEqual(a.sample_context()["idle"], 3)

    def test_no_foreground_or_failed_query_is_unknown(self):
        unknown = {"kind": "unknown", "idle": 0}
        self.user.GetForegroundWindow.return_value = None
        self.assertEqual(a.sample_context(), unknown)
        self.kernel.OpenProcess.assert_not_called()
        self.user.GetForegroundWindow.return_value = 81
        self.kernel.QueryFullProcessImageNameW.side_effect = OSError("path must stay local")
        self.assertEqual(a.sample_context(), unknown)
        self.kernel.CloseHandle.assert_called_once_with(55)

    def test_focus_changed_during_sample(self):
        self.user.GetForegroundWindow.side_effect = [81, 82]
        self.assertEqual(a.sample_context(), {"kind": "unknown", "idle": 0})

    def test_no_input_does_not_query_application(self):
        self.user.GetLastInputInfo.side_effect = None
        self.user.GetLastInputInfo.return_value = False
        self.assertEqual(a.sample_context(), {"kind": "unknown", "idle": 0})
        self.user.GetForegroundWindow.assert_not_called()


class FakeShell:
    """No Windows notification method is called. Queue synthetic callback codes."""
    state = a._ACCEPTS_NOTIFICATIONS
    fail_at = None
    events = (a._SHOW, a._CLICK)

    def __init__(self, send):
        self.calls = []
        self.send = send

    def SHQueryUserNotificationState(self, p):
        p._obj.value = self.state
        return 0

    def Shell_NotifyIconW(self, command, p):
        icon = p._obj
        self.calls.append((command, icon.uFlags, icon.dwInfoFlags, icon.szInfoTitle, icon.szInfo))
        if command == self.fail_at:
            return False
        if command == a._NIM_MODIFY:
            for event in self.events:
                self.send(icon.hWnd, icon.uCallbackMessage, 0, (icon.uID << 16) | event)
        return True


@unittest.skipUnless(sys.platform == "win32", "Win32 message-only window required")
class NativeWindowTests(unittest.TestCase):
    """Exercise ABI, temporary message-only window and icon lifetime on Windows."""
    def setUp(self):
        from PySide6.QtGui import QImage
        self.image = QImage(16, 16, QImage.Format.Format_ARGB32)
        self.image.fill(0)
        self.user, _ = a._notice_api()
        post = a._bind(self.user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.shell = FakeShell(post)
        self.enterContext(patch.object(a, "_notice_api", return_value=(self.user, self.shell)))
        self.enterContext(patch.object(self.user, "DestroyWindow", wraps=self.user.DestroyWindow))
        self.enterContext(patch.object(self.user, "DestroyIcon", wraps=self.user.DestroyIcon))
        self.report = Mock()
        self.clicked = Mock()

    def display(self):
        a._display(self.image, lambda: True, self.report, self.clicked)

    def test_win32_abi_and_opt_in_bindings_only(self):
        self.assertEqual(c.sizeof(a._LastInput), 8)
        self.assertEqual(c.sizeof(a._Monitor), 40)
        self.assertEqual(c.sizeof(a._Icon), 976 if c.sizeof(w.HWND) == 8 else 956)
        user, kernel = a._context_api()
        # Inspect function signatures only. Never call real foreground APIs.
        self.assertIs(user.GetForegroundWindow.restype, w.HWND)
        self.assertIs(kernel.OpenProcess.restype, w.HANDLE)
        self.assertEqual(self.shell.calls, [])

    def test_silent_generic_banner_click_and_cleanup(self):
        self.display()
        self.report.assert_called_once_with(True)
        self.clicked.assert_called_once_with()
        self.assertEqual([r[0] for r in self.shell.calls], [0, 4, 1, 2])
        _, flags, info, title, body = self.shell.calls[2]
        self.assertEqual(flags, 0x10 | 0x40)
        self.assertEqual(info, 0x01 | 0x10 | 0x80)
        self.assertEqual((title, body), ("Halo", "有一条提醒，点击打开 Halo 查看。"))
        self.user.DestroyWindow.assert_called_once()
        self.user.DestroyIcon.assert_called_once()

    def test_windows_busy_or_unknown_never_adds_icon(self):
        for self.shell.state in (0, 1, 2, 3, 4, 6, 7):
            self.display()
        self.assertFalse(self.shell.calls)
        self.report.assert_not_called()
        self.clicked.assert_not_called()
        self.user.DestroyWindow.assert_not_called()

    def test_hidden_before_visible_is_not_success(self):
        self.shell.events = (a._HIDE,)
        self.display()
        self.report.assert_not_called()
        self.clicked.assert_not_called()
        self.user.DestroyWindow.assert_called_once()

    def test_timeout_after_show(self):
        self.shell.events = (a._SHOW, a._TIMEOUT)
        self.display()
        self.report.assert_called_once_with(True)
        self.clicked.assert_not_called()
        self.user.DestroyWindow.assert_called_once()

    def test_no_shell_acknowledgement(self):
        self.shell.events = ()
        with patch.object(a.time, "monotonic", side_effect=[0, 6]):
            self.display()
        self.report.assert_not_called()
        self.clicked.assert_not_called()
        self.user.DestroyWindow.assert_called_once()
        self.user.DestroyIcon.assert_called_once()

    def test_submission_failure_releases_resources(self):
        self.shell.fail_at = a._NIM_MODIFY
        with self.assertRaises(OSError):
            self.display()
        self.report.assert_not_called()
        self.assertEqual(self.shell.calls[-1][0], a._NIM_DELETE)
        self.user.DestroyWindow.assert_called_once()
        self.user.DestroyIcon.assert_called_once()


class TrayTests(unittest.TestCase):
    def setUp(self):
        self.attention = Mock(pending_notice=True, options={"enabled": True, "notifications": True})

        def take():
            self.attention.pending_notice = False
            return {"id": "synthetic", "title": "must not enter the notification"}

        self.attention.take_notice.side_effect = take
        self.host = SimpleNamespace(demo=False, privacy=False, guest=False, closing=threading.Event(),
                                    active=Mock(return_value=True), attention=self.attention)
        self.display = self.enterContext(patch.object(tray, "_display"))
        self.open = self.enterContext(patch.object(tray, "open_window"))
        self.relay = tray._TrayAttention(self.host, None)

    def wait(self):
        self.relay.worker.join(2)
        self.assertFalse(self.relay.worker.is_alive())

    def test_no_pending_no_registration_and_no_sampling(self):
        self.attention.pending_notice = False
        self.relay.refresh()
        self.assertIsNone(self.relay.worker)
        self.host.active.assert_not_called()
        self.attention.take_notice.assert_not_called()
        self.display.assert_not_called()

    def test_notifications_disabled_before_delivery(self):
        self.attention.options["notifications"] = False
        self.relay.refresh()
        self.wait()
        self.display.assert_not_called()
        self.attention.take_notice.assert_not_called()

    def test_cancelled_after_claim_does_not_submit_or_report_success(self):
        self.attention.notice_allowed.return_value = False
        self.relay.refresh()
        self.wait()
        self.attention.notice_allowed.assert_called_once_with("synthetic")
        self.attention.notice_result.assert_called_once_with("synthetic", False)
        self.display.assert_not_called()

    def test_task_update_during_shell_handshake(self):
        def display(image, allowed, report, clicked):
            self.attention.notice_allowed.return_value = False
            if allowed():
                report(True)
                clicked()

        self.display.side_effect = display
        self.relay.refresh()
        self.wait()
        self.relay.refresh()
        self.attention.notice_result.assert_called_once_with("synthetic", False)
        self.open.assert_not_called()

    def test_never_send_in_demo_privacy_guest_or_on_shutdown(self):
        for flag in ("demo", "privacy", "guest"):
            setattr(self.host, flag, True)
            self.relay.refresh()
            setattr(self.host, flag, False)
        self.host.closing.set()
        self.relay.refresh()
        self.assertIsNone(self.relay.worker)
        self.attention.take_notice.assert_not_called()
        self.display.assert_not_called()

    def test_click_forwarded_on_refresh_only(self):
        def display(image, allowed, report, clicked):
            if allowed():
                report(True)
                clicked()

        self.display.side_effect = display
        self.relay.refresh()
        self.wait()
        self.open.assert_not_called()
        self.relay.refresh()
        self.relay.refresh()
        self.open.assert_called_once_with(False, reminders=True)
        self.attention.notice_result.assert_called_once_with("synthetic", True)
        self.assertNotIn("must not enter", repr(self.display.call_args))

    def test_unacknowledged_is_failure_without_retry(self):
        self.relay.refresh()
        self.wait()
        self.relay.refresh()
        self.attention.notice_result.assert_called_once_with("synthetic", False)
        self.display.assert_called_once()
        self.assertIn("打开提醒", self.relay.status)

    def test_system_failure_keeps_generic_fallback(self):
        self.display.side_effect = OSError("do not display")
        self.relay.refresh()
        self.wait()
        self.attention.notice_result.assert_called_once_with("synthetic", False)
        self.assertNotIn("do not display", self.relay.status)
        self.open.assert_not_called()

    def test_quiet_cancels_worker_without_blocking_gui(self):
        started, resume = threading.Event(), threading.Event()
        self.addCleanup(resume.set)

        def display(image, allowed, report, clicked):
            started.set()
            resume.wait(2)
            if allowed():
                report(True)
                clicked()

        self.display.side_effect = display
        self.relay.refresh()
        self.assertTrue(started.wait(1))
        self.relay.refresh()
        self.relay.quiet_today()
        self.relay.quiet_worker.join(1)
        self.attention.quiet_today.assert_called_once()
        resume.set()
        self.wait()
        self.relay.refresh()
        self.attention.take_notice.assert_called_once_with()
        self.attention.notice_result.assert_called_once_with("synthetic", False)
        self.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
