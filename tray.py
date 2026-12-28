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


def run_tray(host, server, folder, auto_open):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox, QInputDialog
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    name = "Halo" + (" · 模拟音箱" if host.demo else "")
    icon = QPixmap(64, 64)
    icon.fill(Qt.GlobalColor.transparent)
    pen = QPainter(icon)
    pen.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen.setPen(Qt.PenStyle.NoPen)
    pen.setBrush(QColor("#1d3040"))
    pen.drawRoundedRect(0, 0, 64, 64, 15, 15)
    pen.setBrush(QColor("#ffa860" if not host.demo else "#84d6c9"))
    pen.drawEllipse(14, 12, 36, 36)
    pen.fillRect(8, 35, 48, 14, QColor("#1d3040"))
    pen.fillRect(10, 38, 44, 4, QColor("#fff4db"))
    pen.fillRect(19, 46, 26, 3, QColor("#fff4db"))
    pen.end()
    tray = QSystemTrayIcon(QIcon(icon) if host.demo else QIcon(str(Path(__file__).parent / "web" / "halo.png")))
    notices = _TrayAttention(host, tray.icon().pixmap(32, 32).toImage())
    menu = QMenu()
    info = menu.addAction(name)
    info.setEnabled(False)
    menu.addSeparator()

    def open_control():
        if host.active():
            open_window(host.demo)

    menu.addAction("打开 Halo 应用", open_control)
    menu.addAction("打开提醒", notices.open_reminders)
    quiet = menu.addAction("今天别催", notices.quiet_today)
    menu.addAction("停止播放、倒计时与生成", lambda: host.stop())
    menu.addAction("开启隐私模式", host.hide)
    menu.addAction("撤销手机配对并停止", host.revoke)
    toggle = menu.addAction("开启 iPhone 局域网 HTTPS…")
    evidence = menu.addAction("查看公开证书与指纹")
    evidence.setEnabled(False)
    menu.addAction("打开中文说明", lambda: os.startfile(str(Path(__file__).with_name("README.md"))))
    menu.addSeparator()
    menu.addAction("停止并退出", host.closing.set)

    lan_server = None
    certificate = digest = None
    deadline = 0

    def disable():
        nonlocal lan_server
        if lan_server:
            with host.lock:
                host.revoke()
                host.pair.lan = ""
                host.pair.qr = None
            lan_server.end()
            lan_server = None
        toggle.setText("开启 iPhone 局域网 HTTPS…")
        evidence.setEnabled(False)

    def show_public():
        if not lan_server:
            return
        text = (f"手机入口  {host.pair.lan}\n\n公开根证书  {certificate}\nSHA-256\n{digest}\n\n"
                "仅把 .cer 通过可信渠道交给本人的 iPhone，先核对指纹。"
                "信任根证书会改变手机的信任设置，请自行决定。不要传输其他文件。"
                "如不接受，请关闭局域网并使用延迟试听。请勿绕过证书警告。\n\n"
                "连接就绪后在电脑控制台生成临时配对码，在两端核对四位数字。")
        dialog = QMessageBox(QMessageBox.Icon.Information, name, text)
        dialog.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        reveal = dialog.addButton("打开证书目录", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton("关闭说明", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        if dialog.clickedButton() == reveal:
            os.startfile(str(certificate.parent))

    def enable():
        nonlocal lan_server, certificate, digest, deadline
        if lan_server:
            disable()
            return
        if not host.active():
            return
        if host.sound.cancel:
            QMessageBox.information(None, name, "请先停止试听。")
            return
        try:
            import lan
            options = lan.addresses()
            if not options:
                QMessageBox.information(None, name, "未找到可用的专用局域网 IPv4。保留电脑延迟试听。")
                return
            ip, subnet = options[0]
            if len(options) > 1:
                ip, ok = QInputDialog.getItem(None, name, "选择与 iPhone 同网的电脑地址",
                                              [x[0] for x in options], 0, False)
                if not ok:
                    return
                subnet = dict(options)[ip]
            port = server.server_port + 1000
            target = f"https://{ip}:{port}/phone"
            notice = (f"在 {target} 开放 30 分钟，限 {subnet}。\n"
                      "将创建或复用本机专用 HTTPS 证书，密钥仅保存在当前账户。"
                      "不会自动添加防火墙规则或安装证书。请仅在可信家庭网络启用。\n\n"
                      "手机须先信任证书，再输入一次性配对码，并在此电脑确认。"
                      "默认只允许试听、调音、停止与保存。需另行勾选才允许接续对话和待办。"
                      "启用会取消已有配对与待播试听。\n\n现在开启吗？")
            answer = QMessageBox.question(None, name, notice, QMessageBox.StandardButton.Yes |
                                           QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if (answer != QMessageBox.StandardButton.Yes or not host.active()
                    or (ip, subnet) not in lan.addresses()):
                return
            context, certificate, digest = lan.prepare(folder / "tls", ip)
            qr = lan.qr(target)
            lan_server = type(server)(ip, port, tls=context, subnet=subnet)
            with host.lock:
                host.revoke()
                host.pair.lan, host.pair.qr = target, qr
            lan_server.start(host)
            deadline = time.monotonic() + 1800
            toggle.setText("关闭局域网并撤销配对")
            evidence.setEnabled(True)
            show_public()
        except Exception:
            disable()
            QMessageBox.warning(None, name, "局域网 HTTPS 未开启，请检查本机依赖、证书与地址。仍可延迟试听。")

    toggle.triggered.connect(enable)
    evidence.triggered.connect(show_public)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: open_control()
                           if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
    tray.show()

    def refresh():
        if host.closing.is_set():
            notices.cancel.set()
            app.quit()
            return
        if lan_server and (host.privacy or host.guest or not host.active() or time.monotonic() >= deadline):
            disable()
        toggle.setEnabled(not (host.privacy or host.guest))
        quiet.setEnabled(not (host.privacy or host.guest))
        notices.refresh()
        status = name + (" · 局域网 HTTPS" if lan_server else " · 仅本机")
        if notices.status and not (host.privacy or host.guest):
            status += " · " + notices.status
        info.setText(status)
        tray.setToolTip(status + "\n" + host.sound.message + "\n" + host.privacy_status())

    timer = QTimer()
    timer.timeout.connect(refresh)
    timer.start(300)
    refresh()
    if auto_open:
        QTimer.singleShot(50, open_control)
    try:
        app.exec()
    finally:
        notices.cancel.set()
        tray.hide()
        disable()
