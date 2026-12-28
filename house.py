"""Halo launcher and maintenance. Python 3.13, Windows, normal user."""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
from desktop.open_app import open_window
from contextlib import closing
from datetime import datetime
from uuid import uuid4

from host import Host, Server
from storage import Store, protect

BASE = Path(os.environ["LOCALAPPDATA"]) / "Halo"
DATABASES = ("settings.sqlite3", "morning.sqlite3", "life.sqlite3", "senses.sqlite3", "platform.sqlite3")


def migrate_profile(folder):
    """Read only the audio settings, leaving the earlier instance and its WAL untouched."""
    old = BASE.parent / "MorningHome" / "local" / "profile-primary" / "settings.sqlite3"
    if not old.is_file() or old.is_symlink():
        return
    with closing(sqlite3.connect(old.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        row = db.execute("SELECT value FROM prefs WHERE id=1").fetchone()
    if row:
        prefs = json.loads(protect(row[0], read=True))
        if prefs.get("profiles"):
            folder.mkdir(parents=True, exist_ok=True)
            Store(folder / "settings.sqlite3").save({k:prefs[k] for k in ("last","profiles","default")})


def copy_state(source, target):
    """Copy a stopped instance into a brand new folder. Never target an existing slot."""
    for name in DATABASES:
        src = source / name
        if not src.is_file() or src.is_symlink():
            raise ValueError("缺少本机备份文件。")
    target.mkdir(parents=True, exist_ok=False)
    optional=("chat.sqlite3",) if (source/"chat.sqlite3").exists() else ()
    for name in DATABASES+optional:
        if (source/name).is_symlink() or not (source/name).is_file():
            raise ValueError("备份文件不可用。")
        with closing(sqlite3.connect((source / name).as_uri() + "?mode=ro", uri=True)) as old:
            old.execute("PRAGMA trusted_schema=OFF")
            if old.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("备份校验未通过。")
            with closing(sqlite3.connect(target / name)) as new:
                old.backup(new)
    Store(target / DATABASES[0]).load()


def probe(port, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        if token:
            conn.request("POST", "/v1/host/stop", b"{}", {
                "Authorization": "Bearer " + token, "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": "application/json"})
        else:
            conn.request("GET", "/v1/health")
        res = conn.getresponse()
        data = json.loads(res.read(256))
        return res.status == 200 and isinstance(data,dict) and (data.get("stopping") if token else
                data.get("service") == "Halo" and data.get("ok"))
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def watch(host):
    last = time.time()
    while not host.closing.wait(.25):
        now = time.time()
        if abs(now - last) > 4:
            host.revoke()
        last = now
        host.tick()


def serve(folder, runtime, port, args):
    # Acquire the exclusive listener before database recovery.
    server = Server(port=port)
    if not args.demo and args.slot == "primary" and not (folder / "settings.sqlite3").exists():
        migrate_profile(folder)
    host = Host(folder, server.origin, demo=args.demo)
    runtime.save(dict(slot=args.slot, desktop=host.desktop, admin=host.admin))
    server.start(host)
    monitor = threading.Thread(target=watch, args=(host,), daemon=True)
    monitor.start()
    observer = None
    if not args.demo and args.slot == "primary":
        from oura_watch import Observer
        observer = threading.Thread(target=Observer(host, folder).run, name="Oura observer", daemon=True)
        observer.start()
    try:
        from tray import run_tray
        run_tray(host, server, folder, not args.quiet)
    finally:
        host.closing.set()
        host.revoke()
        server.end()
        if host.sound.worker:
            host.sound.worker.join(3)
        monitor.join(1)
        if observer:
            observer.join(2)
        runtime.save({})


def wait_for(port, value, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if bool(probe(port)) == value:
            return True
        time.sleep(.12)
    return False


def main():
    parser = argparse.ArgumentParser(description="Halo · 个人管家")
    parser.add_argument("action", nargs="?", default="start",
                        choices=("start", "run", "status", "stop", "restart", "backup", "restore"))
    parser.add_argument("--quiet", action="store_true", help="仅启动主机与托盘")
    parser.add_argument("--demo", action="store_true", help="独立、无声的模拟音箱")
    parser.add_argument("--slot", default="primary", help="使用指定名称的数据副本")
    parser.add_argument("--from-backup", help="恢复时指定本机备份编号")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,50}", args.slot):
        parser.error("无效的数据副本名")
    port, group = (8866, "demo") if args.demo else (8865, "local")
    home = BASE / group
    folder = home / ("profile-" + args.slot)
    home.mkdir(parents=True, exist_ok=True)
    runtime = Store(home / "runtime.sqlite3")
    if args.action == "run":
        serve(folder, runtime, port, args)
        return
    running = probe(port)
    details = runtime.load() if running else {}
    if args.action == "status":
        print("正在运行" if running else "未运行", group, details.get("slot", ""), port)
        return
    if running and details.get("slot") != args.slot:
        raise ValueError("同一端口正在使用其他数据副本。请核对 status 结果和 --slot。")
    if args.action in ("stop", "restart"):
        if running:
            if not probe(port, details["admin"]) or not wait_for(port, False, 8):
                raise ValueError("未收到退出回执。可从托盘停止并退出。")
            for _ in range(80):
                if not runtime.load():
                    break
                time.sleep(.1)
            if runtime.load():
                raise ValueError("上个进程仍在退出，请稍后重试。")
            running = False
        if args.action == "stop":
            print("已停止", group)
            return
    if args.action in ("backup", "restore"):
        if running:
            raise ValueError("请先停止当前实例，以免备份包含两次操作之间的状态。")
        if args.action == "backup":
            tag = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
            dest = home / "backups" / tag
            copy_state(folder, dest)
            print("已创建本机备份", dest)
        else:
            if not re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{8}", args.from_backup or ""):
                raise ValueError("请提供备份编号 --from-backup。")
            if folder.exists() or args.slot == "primary":
                raise ValueError("请用 --slot 指定从未使用的新副本名。不会覆盖原有数据。")
            copy_state(home / "backups" / args.from_backup, folder)
            print("已恢复到新副本", folder)
        return
    if running:
        if not args.quiet:
            open_window(args.demo)
    else:
        command = [str(Path(sys.executable).with_name("pythonw.exe")), "-B", "-X", "utf8",
                   str(Path(__file__).resolve()), "run", "--slot", args.slot]
        if args.demo:
            command.append("--demo")
        if args.quiet:
            command.append("--quiet")
        proc = subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
        if not wait_for(port, True, 27) or proc.poll() is not None:
            raise ValueError("托盘未启动。检查依赖及端口占用，或用 python house.py run 在前台诊断。")
    print("已就绪", group, port, "请双击 Halo 托盘图标打开控制台。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("启动或维护未完成", exc)
        sys.exit(1)
