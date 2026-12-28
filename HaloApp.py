"""The Halo Windows application. Host startup happens in a separate user process."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PySide6.QtCore import QTimer,QStandardPaths
from PySide6.QtNetwork import QLocalSocket,QLocalServer
from PySide6.QtWidgets import QApplication

from desktop.connect import Bridge
from desktop.theme import QSS
from desktop.window import MainWindow


def start_host(demo,slot):
    frozen=getattr(sys,"frozen",False)
    project=Path(sys.executable).resolve().parents[2] if frozen else Path(__file__).resolve().parent
    entry=project/"house.py"
    if not entry.is_file():
        raise OSError("请从 Halo 项目内的 release 子目录打开程序。")
    if frozen:
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        exe=shutil.which("pythonw.exe",path=os.environ.get("PATH",""))
        if not exe: raise OSError("请检查本机 Python 运行环境。")
    else:
        exe=str(Path(sys.executable).with_name("pythonw.exe"))
    cmd=[exe,"-B","-X","utf8",str(entry),"start","--quiet","--slot",slot]
    if demo:cmd.append("--demo")
    try:
        return subprocess.Popen(cmd,cwd=project,creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True)
    finally:
        if frozen:ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)


def main():
    parser=argparse.ArgumentParser(description="Halo Windows")
    parser.add_argument("--reminders",action="store_true")
    parser.add_argument("--gpt",action="store_true")
    parser.add_argument("--demo",action="store_true")
    parser.add_argument("--slot",default="primary")
    parser.add_argument("--attached",action="store_true",help="Connect to an existing host only.")
    args=parser.parse_args()
    app=QApplication([sys.argv[0]])
    app.setApplicationName("Halo")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    channel="halo-assistant-"+hashlib.sha256((os.getenv("LOCALAPPDATA","")+str(args.demo)).encode()).hexdigest()[:24]
    other=QLocalSocket()
    other.connectToServer(channel)
    if other.waitForConnected(220):
        other.write(b"reminders" if args.reminders else b"show")
        other.flush()
        other.waitForBytesWritten(150)
        other.disconnectFromServer()
        return 0
    listener=QLocalServer()
    listener.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    api=Bridge(args.demo)
    window=MainWindow(api)
    if args.gpt: window.go("gpt")

    def raise_it():
        client=listener.nextPendingConnection()
        if client:
            if not client.bytesAvailable():
                client.waitForReadyRead(180)
            if bytes(client.readAll())==b"reminders":
                window.open_reminders()
            client.disconnectFromServer()
            client.deleteLater()
        if window.isMinimized():window.showNormal()
        window.raise_()
        window.activateWindow()
        api.poll()
    listener.newConnection.connect(raise_it)
    listener.listen(channel)
    area=app.primaryScreen().availableGeometry()
    window.resize(min(1120,area.width()-36),min(780,area.height()-55))
    window.show()
    if args.reminders: window.open_reminders()
    proc=None
    if not args.attached:
        try:
            proc=start_host(args.demo,args.slot)
        except OSError as e:
            window.reason.setText(str(e))
    def check():
        if not api.state:
            window.reason.setText("尚未连上本机主机。请检查对应托盘和本机 Python 环境，可以运行 Start.cmd 或 Demo.cmd。")
    QTimer.singleShot(30500,check)
    api.start()
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
