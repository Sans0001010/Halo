"""Run with python -B -m unittest discover -s tests -p test_morning.py -v."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from morning import Morning
from plugins.simulator import START, SOURCES, simulated_event


ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = json.loads((ROOT / "plugins/scenarios.json").read_text(encoding="utf-8"))


class MorningTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="morning-synthetic-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "morning.sqlite3"
        self.core = Morning(self.path)

    def scenarios(self, case):
        fixtures = [row for row in SCENARIOS if row["name"].startswith(case)]
        self.assertTrue(fixtures)
        for index, scenario in enumerate(fixtures):
            with self.subTest(scenario=scenario["name"]):
                core = Morning(self.path.with_name(f"simulation-{index}.sqlite3"))
                claims = []
                for step, kind in enumerate(scenario["events"], start=1):
                    result = core.event(kind, str(step))
                    if result["claim"]:
                        self.assertEqual(result["outcome"], "claimed")
                        self.assertEqual(result["delivery_id"], result["claim"])
                        claims.append(step)
                        core.finish(result["claim"], "text_only")
                self.assertEqual(claims, scenario["claims"])
                if not claims:
                    self.assertIsNone(core.snapshot()["delivery_id"])
                    self.assertIsNone(core.replay()["claim"])

    def test_A04_alarm_snooze_cat_return_stale_and_single_source(self):
        self.scenarios("A04")

    def test_A06_nap_midnight_and_new_cycle(self):
        self.scenarios("A06")

    def test_A06_real_process_exit_during_simulated_playback(self):
        # Keep a second SQLite connection open. The abrupt exit exercises WAL
        # recovery, not just a hand-edited status or an in-process exception.
        child = """
from morning import Morning
from playback import DemoAudio
from pathlib import Path
import os, sqlite3, sys, threading
path = Path(sys.argv[1])
core = Morning(path)
reader = sqlite3.connect(path)
reader.execute("SELECT * FROM clock").fetchall()
core.event("alarm", "alarm-1")
result = core.event("activity", "act-1")
assert result["claim"]
def started():
    print(result["claim"], result["conversation_id"], flush=True)
def crash_on_first_gain_poll():
    # The real, silent M1 simulator has acknowledged the start of playback.
    os._exit(37)
DemoAudio().play("sim-speaker", b"", 55, crash_on_first_gain_poll, threading.Event(), started)
"""
        proc = subprocess.run(
            [sys.executable, "-B", "-c", child, str(self.path)],
            cwd=ROOT, text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 37, proc.stderr)
        original, conversation = proc.stdout.strip().split()
        recovered = Morning(self.path)
        snapshot = recovered.snapshot()
        self.assertEqual(snapshot["outcome"], "unknown")
        self.assertEqual(snapshot["delivery_id"], original)
        self.assertTrue(snapshot["can_replay"])
        for kind, event_id in [
            ("activity", "act-1"), ("awake", "tap"), ("nap", "sleep"),
            ("late_sync", "update"), ("midnight", "next-day"), ("alarm", "alarm-2"),
        ]:
            result = recovered.event(kind, event_id)
            self.assertIsNone(result["claim"])
            self.assertEqual(result["cycle"], snapshot["cycle"])
            self.assertEqual(result["outcome"], "unknown")
        # Late receipt must not alter a result that now requires a manual check.
        recovered.finish(original, "completed")
        self.assertEqual(recovered.snapshot()["outcome"], "unknown")
        replay = recovered.replay()
        self.assertTrue(replay["claim"])
        self.assertNotEqual(replay["claim"], original)
        self.assertEqual(replay["conversation_id"], conversation)
        self.assertEqual(replay["text"], snapshot["text"])
        self.assertIsNone(recovered.replay()["claim"])
        recovered.finish(replay["claim"], "completed")
        recovered.finish(replay["claim"], "failed")
        restarted = Morning(self.path)
        self.assertEqual(restarted.snapshot()["outcome"], "completed")
        self.assertIsNone(restarted.event("awake", "second-tap")["claim"])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("SELECT COUNT(*),SUM(manual) FROM deliveries").fetchone(), (2, 1))

    def test_A06_concurrent_single_claim_and_stopped_recovery(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: self.core.event("awake", str(i % 8)), range(24)))
        winners = [result["claim"] for result in results if result["claim"]]
        self.assertEqual(len(winners), 1)
        self.assertTrue(all(result["delivery_id"] == winners[0] for result in results))
        with self.assertRaises(ValueError):
            self.core.event("new_cycle", "advance-cycle")
        self.core.finish(winners[0], "stopped")
        restarted = Morning(self.path)
        self.assertEqual(restarted.snapshot()["outcome"], "stopped")
        self.assertIsNone(restarted.event("awake", "extra")["claim"])
        self.assertIsNone(restarted.event("new_cycle", "advance-cycle")["claim"])
        self.assertIsNone(restarted.event("awake", "0")["claim"])
        self.assertTrue(restarted.event("awake", "new-tap")["claim"])

    def test_M0_no_clock_drift_or_mutation_on_retries(self):
        first = self.core.event("activity", "evt-a")
        self.assertEqual(first["now"], "2026-12-28T07:02:00+08:00")
        self.assertEqual(Morning(self.path).event("activity", "evt-a"), first)
        for kind, key in [("awake", "evt-a"), ("arbitrary", "evt-b"), ("alarm", "a b")]:
            with self.assertRaises(ValueError):
                self.core.event(kind, key)
        self.assertEqual(self.core.snapshot()["state"], "可能已醒")
        claim = self.core.event("alarm", "ok")
        self.assertEqual(len(claim["context"]["evidence_ids"]), 2)
        self.assertEqual(claim["text"], "早上好。今天最重要的两件事是交项目，和练十五分钟口语。想先从哪一件开始？")
        self.core.finish(claim["claim"], "text_only")
        self.assertEqual(Morning(self.path).snapshot()["outcome"], "text_only")

    def test_M0_task_version_and_stable_report(self):
        first = self.core.event("awake", "evt-task")
        self.core.finish(first["claim"], "failed")
        self.assertEqual(self.core.transition_task("project", 1, "active"), 2)
        with self.assertRaises(ValueError):
            self.core.transition_task("project", 1, "cancelled")
        self.assertEqual(self.core.transition_task("project", 2, "completed"), 3)
        with self.assertRaises(ValueError):
            self.core.transition_task("project", 3, "pending")
        restored = Morning(self.path)
        self.assertEqual(restored.snapshot()["tasks"], ["练十五分钟口语"])
        replay = restored.replay()
        self.assertEqual(replay["text"], first["text"])
        restored.finish(replay["claim"], "completed")
        self.assertNotIn("交项目", restored.event("new_cycle", "new-cycle")["text"])

    def test_M0_protocol_manifest_and_simulated_only(self):
        manifest = json.loads((ROOT / "plugins/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["publishes"]), set(SOURCES))
        for scope in ("actions", "domains", "devices", "writes"):
            self.assertEqual(manifest[scope], [])
        for kind in SOURCES:
            event = simulated_event(kind, "fixture-1", START)
            self.assertEqual(set(event), {
                "event_id", "source", "observed_at", "received_at", "subject",
                "confidence", "expires_at", "privacy", "payload",
            })
            self.assertTrue(event["source"].startswith("sim."))
            self.assertEqual(event["privacy"], "synthetic")
            self.assertNotIn("fixture-1", json.dumps(event))
            for field in ("observed_at", "received_at", "expires_at"):
                self.assertIsNotNone(datetime.fromisoformat(event[field]).utcoffset())
            self.assertEqual(event["expires_at"] < event["received_at"], kind == "late_sync")
        with self.assertRaises(ValueError):
            simulated_event("awake", "fixture-2", datetime(2026, 12, 28))
