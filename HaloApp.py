"""Compatibility launcher for the native Windows app."""
import argparse
from pathlib import Path
import subprocess
import sys

from desktop.open_app import open_window


def main():
    parser = argparse.ArgumentParser(description="Halo Windows")
    parser.add_argument("--reminders", action="store_true")
    parser.add_argument("--gpt", action="store_true")
    parser.add_argument("--panel", choices=("attention","gpt","listen","today","controls","memory","life","call","pair"))
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--slot", default="primary")
    parser.add_argument("--attached", action="store_true")
    args = parser.parse_args()
    if not args.attached:
        command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("house.py")),
                   "start", "--quiet", "--slot", args.slot]
        if args.demo:
            command.append("--demo")
        subprocess.run(command, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    open_window(args.demo, reminders=args.reminders, panel="gpt" if args.gpt else args.panel)


if __name__ == "__main__":
    main()
