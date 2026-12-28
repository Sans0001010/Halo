"""Open or activate the native client from a running host."""
from pathlib import Path
import subprocess


def open_window(demo=False, *, reminders=False, panel=""):
    base = Path(__file__).resolve().parents[1]
    binary = base/"release"/"HaloConnect"/"Halo.exe"
    if not binary.is_file():
        binary = base/"windows"/"Halo"/"bin"/"Release"/"net8.0-windows10.0.22621.0"/"win-x64"/"Halo.exe"
    if not binary.is_file():
        raise FileNotFoundError("请先运行 python tools/build_windows.py 构建 Halo。")
    command = [str(binary), "--attached"]
    if demo:
        command.append("--demo")
    if reminders:
        command.append("--reminders")
    elif panel == "pair":
        command.append("--pair")
    elif panel in ("attention", "gpt", "listen", "today", "controls", "memory", "life", "call"):
        command.append("--panel="+panel)
    subprocess.Popen(command, cwd=base, creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
