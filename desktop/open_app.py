import subprocess
import sys
from pathlib import Path


def open_window(demo=False, *, reminders=False):
    base=Path(__file__).resolve().parents[1]
    binary=base/"release"/"HaloCompanion"/"Halo.exe"
    fluent=base/"release"/"HaloFluent"/"Halo.exe"
    if not demo and fluent.is_file():
        binary=fluent
    command=([str(binary)] if binary.is_file() else
             [str(Path(sys.executable).with_name("pythonw.exe")),"-B","-X","utf8",str(base/"HaloApp.py")])
    command.append("--attached")
    if demo:command.append("--demo")
    if reminders:command.append("--reminders")
    subprocess.Popen(command,cwd=base,creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True)
