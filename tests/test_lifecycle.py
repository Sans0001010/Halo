"""Optional real Windows tray-process test using the silent demo and a new local data root."""
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4

from house import probe
from storage import Store, unlocked

ROOT = Path(__file__).resolve().parents[1]
PORT = 8866


@unittest.skipUnless(os.getenv("MORNING_TEST_TRAY") == "1", "Set MORNING_TEST_TRAY=1 to test tray lifecycle")
class Lifecycle(unittest.TestCase):
    def test_A01_real_tray_restart_and_backup_silent_demo(self):
        if probe(PORT) or not unlocked():
            self.skipTest("Close only the demo tray yourself and unlock the test computer first")
        with tempfile.TemporaryDirectory(prefix="morning-tray-simulation-") as temp:
            env = dict(os.environ, LOCALAPPDATA=temp)
            home = Path(temp) / "Halo" / "demo"
            slot = "e2e-" + uuid4().hex[:10]
            restored = slot + "-restored"
            token, epoch = "", ""

            def cli(action, name=slot, *more):
                result = subprocess.run([sys.executable, "-X", "utf8", "-B", "house.py", action,
                                        "--demo", "--slot", name, "--quiet", *more],
                                        env=env, cwd=ROOT, capture_output=True, timeout=40)
                self.assertEqual(result.returncode, 0, result.stdout.decode("utf8", "replace"))

            def load_token(name):
                nonlocal token
                current = Store(home / "runtime.sqlite3").load()
                self.assertEqual(current["slot"], name)
                token = current["desktop"]

            def request(path="state", body=None, method="POST"):
                nonlocal epoch
                with closing(http.client.HTTPConnection("127.0.0.1", PORT, timeout=4)) as conn:
                    conn.request(method if body is not None else "GET", "/v1/" + path,
                                 None if body is None else json.dumps(body), {
                                     "Authorization": "Bearer " + token, "Origin": f"http://127.0.0.1:{PORT}",
                                     "Content-Type": "application/json", "X-Request-ID": uuid4().hex,
                                     "X-Control-Epoch": epoch})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    data = json.loads(response.read())
                    self.assertTrue(data["demo"])
                    epoch = data["epoch"]
                    return data
            try:
                cli("start")
                load_token(slot)
                self.assertIsNone(request()["device_id"])
                request("audio/select", dict(device_id="sim-speaker", profile="closed", alias="test"))
                request("audio/limit", {"limit": 14})
                request("audio/volume", {"volume": 7})
                request("voice/preview", {"delay": 0})
                time.sleep(.3)
                self.assertEqual(request()["audio"]["playback"]["state"], "playing")
                request("playback/stop", {})
                state = request("audio/profiles/closed", {}, "PUT")
                request("audio/default", {"profile": "closed"})
                old_token = token
                cli("restart")
                load_token(slot)
                self.assertTrue(token != old_token)
                after = request()
                self.assertEqual(after["audio"]["playback"]["state"], "idle")
                self.assertEqual(after["profiles"], state["profiles"])
                self.assertEqual(after["audio"]["default_profile"], "closed")
                self.assertEqual(after["audio"]["volume"], 7)
                self.assertEqual(after["audio"]["limit"], 14)
                cli("stop")
                cli("backup")
                tag = next((home / "backups").iterdir()).name
                cli("restore", restored, "--from-backup", tag)
                cli("start", restored)
                load_token(restored)
                self.assertEqual(request()["profiles"], state["profiles"])
            finally:
                if (home / "runtime.sqlite3").exists():
                    name = Store(home / "runtime.sqlite3").load().get("slot")
                    if name in (slot, restored):
                        cli("stop", name)
