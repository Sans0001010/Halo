"""Production accounting exercised with temporary profiles, fake keys and no network."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from gpt_budget import Budget, USD, UNAVAILABLE
from storage import protect


@unittest.skipUnless(sys.platform == "win32", "使用 Windows 当前用户的 DPAPI")
class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="halo-ledger-")
        self.addCleanup(tmp.cleanup)
        offline = patch("socket.socket", side_effect=AssertionError("本地账本不能联网"))
        offline.start()
        self.addCleanup(offline.stop)
        self.home = Path(tmp.name) / "local"
        self.now = datetime(2026, 12, 28, 9, 30, tzinfo=timezone(timedelta(hours=8)))
        self.key = "sk-proj-FAKE_offline_only"
        self.b = self.slot()

    def slot(self, name="primary", **options):
        return Budget(self.home / ("profile-" + name), clock=lambda: self.now, **options)

    def enable(self, balance=500*USD):
        self.b.save_key(self.key)
        self.b.confirm(balance, confirmed=True)
        return self.b

    def test_demo_never_opens_real_ledger(self):
        b = self.enable()
        before = b.path.read_bytes()
        demo = self.slot(demo=True)
        with patch("gpt_budget.sqlite3.connect", side_effect=AssertionError("演示不能接触账本")), \
                patch("gpt_budget.protect", side_effect=AssertionError("演示不能解密凭据")):
            self.assertFalse(demo.view()["ready"] or demo.view()["has_key"])
            self.assertIsNone(demo.view()["balance"])
            self.assertRaises(ValueError, demo.save_key, self.key)
            self.assertRaises(ValueError, demo.confirm, 50*USD, confirmed=True)
            self.assertRaises(ValueError, demo.reserve, 1)
            demo.close()
        self.assertEqual(before, b.path.read_bytes())
        self.assertTrue(b.view()["ready"])

    def test_explicit_observation_and_zero_or_one_cent(self):
        b = self.b
        self.assertIsNone(b.view()["balance"])
        self.assertFalse(b.path.exists())
        self.assertRaises(ValueError, b.confirm, USD, confirmed=True)
        for invalid in (None, "key", "sk-", "sk-测试", "sk-a\r\n", "sk-a b", "sk-a\t", "sk-a\0"):
            self.assertRaises(ValueError, b.save_key, invalid)
        b.save_key(self.key)
        self.assertFalse(b.view()["enabled"])
        self.assertIsNone(b.view()["balance"])
        self.assertRaises(ValueError, b.reserve, 1)
        for amount in (None, -1, True, .01, "10000", 2**53):
            self.assertRaises(ValueError, b.confirm, amount, confirmed=True)
        for approval in (1, None, False, "True"):
            self.assertRaises(ValueError, b.confirm, USD, confirmed=approval)
        self.assertRaises(ValueError, b.confirm, USD)
        b.confirm(0, confirmed=True)
        self.assertEqual(b.view()["balance"], 0)
        self.assertTrue(b.view()["enabled"])
        self.assertFalse(b.view()["ready"])
        self.assertRaises(ValueError, b.reserve, 1)
        b.confirm(10_000, confirmed=True)
        for invalid in (None, False, True, -1, 0, .01, 10_001):
            self.assertRaises(ValueError, b.reserve, invalid)
        self.assertRaises(ValueError, b.reserve, 1, "unknown")
        ticket = b.reserve(10_000)
        b.settle(ticket, 0)
        self.assertEqual(b.view()["balance"], 10_000)
        b.settle(b.reserve(10_000), 10_000)
        self.assertEqual(b.view()["balance"], 0)
        self.assertFalse(b.view()["ready"])

    def test_dpapi_hidden_key_and_no_inferred_credit_or_reset(self):
        b = self.enable()
        ticket = b.reserve(2*USD, kind="voice")
        self.assertEqual(ticket.key, self.key)
        self.assertNotIn(self.key, repr(ticket))
        self.assertNotIn(self.key, json.dumps(b.view()))
        self.assertFalse(hasattr(ticket, "__dict__"))
        self.assertNotIn(self.key.encode(), b.path.read_bytes())
        with sqlite3.connect(b.path) as db:
            raw = db.execute("SELECT value FROM ledger WHERE id=1").fetchone()[0]
        db.close()
        state = json.loads(protect(raw, read=True))
        self.assertNotIn(self.key, json.dumps(state))
        self.assertEqual(protect(bytes.fromhex(state["credential"]), read=True).decode(), self.key)
        self.assertRaises(ValueError, b.save_key, "sk-other")
        self.assertRaises(ValueError, b.confirm, USD, confirmed=True)
        b.settle(ticket, 321)
        self.assertFalse(ticket.key)
        self.assertEqual(b.view()["balance"], 500*USD-321)
        b.save_key("sk-replaced")
        state = b.view()
        self.assertTrue(state["enabled"] and state["has_key"])
        self.assertIsNone(state["balance"])
        self.assertEqual(state["spent"], 321)
        self.assertEqual(state["by_kind"], {"text":0, "voice":321})
        self.assertRaises(ValueError, b.reserve, 1)
        b.confirm(USD, confirmed=True)
        b.close()
        self.assertFalse(b.view()["enabled"])
        self.assertIsNone(b.view()["balance"])
        self.assertEqual(b.view()["spent"], 321)

    def test_expiry_restart_and_shared_monthly_cap_across_slots(self):
        b = self.enable()
        self.assertEqual(b.path, self.home / "gpt.sqlite3")
        b.settle(b.reserve(60*USD), 60*USD)
        self.assertTrue(b.view()["warning"])
        self.now += timedelta(seconds=599)
        self.assertEqual(b.view()["expires_in"], 1)
        self.now += timedelta(seconds=1)
        self.assertFalse(b.view()["ready"])
        self.assertIsNone(b.view()["balance"])
        self.assertTrue(b.view()["enabled"])
        b.confirm(100*USD, confirmed=True)
        restored = self.slot("restored")
        self.assertTrue(restored.view()["has_key"])
        self.assertIsNone(restored.view()["balance"])
        self.assertEqual(restored.view()["remaining"], 15*USD)
        self.assertRaises(ValueError, restored.reserve, 1)
        restored.confirm(100*USD, confirmed=True)
        self.assertRaises(ValueError, b.reserve, 1)
        self.assertRaises(ValueError, restored.reserve, 15*USD+1)
        restored.settle(restored.reserve(15*USD), 15*USD)
        b.confirm(500*USD, confirmed=True)
        self.assertEqual(b.view()["remaining"], 0)
        self.assertFalse(b.view()["ready"])

    def test_invalidate_preserves_mode_and_ledger_even_during_storage_outage(self):
        b = self.enable()
        t = b.reserve(USD)
        with patch("gpt_budget.sqlite3.connect", side_effect=AssertionError("锁屏不依赖磁盘")):
            b.invalidate()
        b.settle(t, 123)
        state = b.view()
        self.assertTrue(state["enabled"] and state["has_key"])
        self.assertIsNone(state["balance"])
        self.assertEqual(state["spent"], 123)
        self.assertRaises(ValueError, b.reserve, 1)
        b.confirm(USD, confirmed=True)
        self.assertTrue(b.view()["ready"])

    def test_interruption_no_receipt_and_expired_hold_stay_reserved(self):
        b = self.enable()
        ticket = b.reserve(2*USD)
        b.close()
        self.assertEqual(b.view()["reserved"], 2*USD)
        self.assertFalse(b.view()["enabled"])
        b.settle(ticket, None)
        self.assertEqual(b.view()["uncertain"], 2*USD)
        b.confirm(100*USD, confirmed=True)
        missing = b.reserve(USD, "voice")
        restored = self.slot("restored")
        self.assertRaises(ValueError, restored.confirm, 100*USD, confirmed=True)
        self.now += timedelta(seconds=60)
        view = restored.view()
        self.assertTrue(view["enabled"])
        self.assertFalse(view["ready"])
        self.assertIsNone(view["balance"])
        self.assertEqual(view["uncertain"], 3*USD)
        self.assertEqual(view["spent"], 0)
        self.assertRaises(ValueError, b.settle, missing, 0)
        restored.confirm(500*USD, confirmed=True)
        self.assertRaises(ValueError, restored.reserve, 72*USD + 1)
        self.assertEqual(restored.view()["remaining"], 72*USD)

    def test_bad_receipt_pauses_and_duplicate_never_releases_second_hold(self):
        b = self.enable()
        first = b.reserve(USD)
        b.settle(first, 123)
        for invalid in (True, -1, "1", .01):
            second = b.reserve(10)
            self.assertRaises(ValueError, b.settle, first, 0)
            self.assertEqual(b.view()["spent"], 123)
            self.assertRaises(ValueError, b.settle, second, invalid)
            self.assertIsNone(b.view()["balance"])
            self.assertTrue(b.view()["enabled"])
            self.assertRaises(ValueError, b.reserve, 1)
            b.confirm(100*USD, confirmed=True)
        self.assertEqual(b.view()["uncertain"], 40)
        self.assertRaises(ValueError, b.settle, b.reserve(11), 12)
        self.assertEqual(b.view()["spent"], 135)
        self.assertFalse(b.view()["ready"])

    def test_local_month_first_and_subsequent_limits_last_minute_and_rollback(self):
        self.now = self.now.replace(month=11)
        b = self.b
        b.save_key(self.key)
        self.assertEqual(b.view()["limit"], 0)
        self.assertRaises(ValueError, b.confirm, USD, confirmed=True)
        self.now = self.now.replace(month=12, day=31, hour=23, minute=58, second=59)
        b.confirm(500*USD, confirmed=True)
        self.assertEqual(b.view()["limit"], 75*USD)
        b.settle(b.reserve(USD), USD)
        self.now += timedelta(seconds=1)
        self.assertRaisesRegex(ValueError, "跨月", b.reserve, 1)
        self.now += timedelta(seconds=60)
        new = b.view()
        self.assertEqual(new["month"], "2027-01")
        self.assertEqual(new["remaining"], 150*USD)
        self.assertIsNone(new["balance"])
        self.assertTrue(new["enabled"])
        b.confirm(500*USD, confirmed=True)
        b.settle(b.reserve(USD), USD)
        self.now += timedelta(seconds=120)
        b.view()
        self.now -= timedelta(seconds=1)
        self.assertRaisesRegex(ValueError, "回拨", b.reserve, 1)
        self.assertRaisesRegex(ValueError, "回拨", self.slot().confirm, USD, confirmed=True)
        self.now += timedelta(seconds=1)
        self.assertIsNone(b.view()["balance"])
        self.assertEqual(b.view()["spent"], USD)
        self.now -= timedelta(days=1)
        self.assertRaisesRegex(ValueError, "回拨", b.confirm, USD, confirmed=True)
        self.assertEqual(b.view()["month"], "2027-01")
        self.assertEqual(b.view()["remaining"], 149*USD)
        self.now += timedelta(days=40)
        self.assertEqual(b.view()["limit"], 150*USD)
        self.assertEqual(b.view()["spent"], 0)

    def test_concurrent_slots_and_duplicate_settlements_serialized(self):
        self.enable()
        slots = [self.slot(str(i)) for i in range(8)]
        gate = Barrier(len(slots))

        def race(slot):
            gate.wait(5)
            try:
                slot.confirm(100*USD, confirmed=True)
                return slot.reserve(50*USD)
            except ValueError:
                return None

        with ThreadPoolExecutor(len(slots)) as pool:
            tickets = [t for t in pool.map(race, slots) if t]
        self.assertEqual(len(tickets), 1)
        self.assertEqual(self.b.view()["reserved"], 50*USD)

        def settle(slot):
            try:
                slot.settle(tickets[0], 42*USD)
                return 1
            except ValueError:
                return 0

        with ThreadPoolExecutor(len(slots)) as pool:
            self.assertEqual(sum(pool.map(settle, slots)), 1)
        self.assertEqual(self.b.view()["spent"], 42*USD)
        self.assertEqual(self.b.view()["reserved"], 0)

    def test_corruption_and_failed_write_cannot_release_or_bypass_hold(self):
        b = self.enable()
        hold = b.reserve(9*USD)
        with patch("gpt_budget.protect", side_effect=OSError(self.key)):
            self.assertEqual(b.view()["reason"], UNAVAILABLE)
            with self.assertRaises(ValueError) as exc:
                b.settle(hold, 0)
            self.assertNotIn(self.key, str(exc.exception))
        self.assertEqual(b.view()["reserved"], 9*USD)
        self.assertRaises(ValueError, b.reserve, 1)
        with sqlite3.connect(b.path) as db:
            db.execute("UPDATE ledger SET value=?", (b"corruption",))
        db.close()
        self.assertIsNone(b.view()["spent"])
        self.assertRaises(ValueError, b.save_key, self.key)
        self.assertRaises(ValueError, b.confirm, USD, confirmed=True)
        self.assertRaises(ValueError, b.reserve, 1)
