"""M6 offline acceptance. No command shell, data sources, real actions or accounts."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from platform_extensions import ROOT, VERSIONS, scan, run_worker, validate
from platform_halo import Platform
from platform_policy import ApprovalLab, FIXTURES, Ledger


class SecurityTest(unittest.TestCase):
    def test_A13_untrusted_sources_and_parameter_changes(self):
        owner = "paired-desktop"
        lab = ApprovalLab()
        for kind in FIXTURES:
            for source in ("visitor", "ad", "web", "game", "voice", "photo", "echo", "model", "plugin"):
                with self.subTest(kind=kind, source=source):
                    self.assertRaises(ValueError, lab.propose, kind, source, owner)
            self.assertRaises(ValueError, lab.propose, kind, "owner", owner, unlocked=False)
            for k in FIXTURES[kind]:
                action = lab.propose(kind, "owner", owner)
                action["arguments"][k] = "changed"
                self.assertRaises(ValueError, lab.decide, action, owner)
        self.assertFalse(lab.results)

    def test_A13_lock_expiry_double_approval_lost_receipt_and_replay(self):
        clock = [12]
        lab = ApprovalLab(lambda: clock[0])
        owner = "paired-desktop"
        approved = lambda: lab.propose("payment", "owner", owner)
        self.assertRaises(ValueError, lab.decide, approved(), "wrong-device")
        self.assertRaises(ValueError, lab.decide, approved(), owner, second=True, allow=True)
        self.assertRaises(ValueError, lab.decide, approved(), owner, unlocked=False)
        self.assertEqual(lab.decide(approved(), owner, allow=False), "refused")
        self.assertEqual(lab.decide(approved(), owner), "refused")
        action = approved()
        clock[0] += 90
        self.assertRaises(ValueError, lab.decide, action, owner)
        action = approved()
        self.assertEqual(lab.decide(action, owner, allow=True), "second_required")
        changed = deepcopy(action)
        changed["arguments"]["amount_cents"] += 1
        self.assertRaises(ValueError, lab.decide, changed, owner, second=True)
        self.assertRaises(ValueError, lab.decide, action, owner, second=True)
        self.assertFalse(lab.results)
        action = approved()
        self.assertEqual(lab.decide(action, owner, allow=True), "second_required")
        self.assertEqual(lab.decide(action, owner, allow=True, second=True, lost_receipt=True), "unknown")
        self.assertRaises(ValueError, lab.decide, action, owner, second=True)
        self.assertEqual(lab.status(action), "unknown")
        self.assertEqual(len(lab.results), 1)

    def test_A16_missing_unknown_stale_paused_and_stop_line(self):
        ledger = Ledger()
        self.assertIsNone(ledger.view()["remaining"])
        self.assertIsNone(ledger.view()["month_limit"])
        self.assertRaises(ValueError, ledger.reserve, "api", "voice", 1, "api")
        for remaining, fresh, pause in ((None, True, False), (9000, False, False), (3001, True, False),
                                        (3000, True, False), (9000, True, True)):
            ledger.configure(remaining, fresh, pause, 1000, 500, None)
            for task in ("research", "development"):
                self.assertRaises(ValueError, ledger.reserve, "week", task, 1, task)
        ledger.configure(9000, True, False, 0, 0, 100)
        self.assertRaises(ValueError, ledger.reserve, "week", "development", 1, "zero")
        self.assertRaises(ValueError, ledger.reserve, "api", "voice", None, "unknown")
        self.assertRaises(ValueError, ledger.reserve, "api", "voice", True, "invalid")
        self.assertFalse(ledger.view()["pending"])

    def test_A16_concurrent_reservations_and_periods(self):
        ledger = Ledger()
        ledger.configure(4150, True, False, 1000, 500, 100)

        def reserve(n):
            try:
                ledger.reserve("api", "text", 40, f"n{n}")
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(reserve, range(12))), 2)
        summary = ledger.view()
        self.assertTrue(summary["warning"])
        self.assertEqual(summary["reserved_api"], 80)
        for k in summary["pending"]:
            ledger.settle(k, 35)
            self.assertRaises(ValueError, ledger.settle, k, 35)
            self.assertRaises(ValueError, ledger.reserve, "api", "text", 1, k)
        ledger.reserve("week", "development", 900, "dev")
        self.assertRaises(ValueError, ledger.reserve, "week", "research", 250, "res")
        self.assertRaises(ValueError, ledger.reserve, "week", "development", 101, "dev2")
        self.assertRaises(ValueError, ledger.advance)
        ledger.settle("dev", 800)
        self.assertEqual(ledger.view()["remaining"], 3350)
        ledger.schedule(800, 400)
        ledger.advance()
        after = ledger.view()
        self.assertEqual(after["spent"]["text"], 70)
        self.assertEqual(after["used"]["development"], 0)
        self.assertEqual(after["limits"]["research"], 400)
        self.assertTrue(after["paused"])
        self.assertIsNone(after["remaining"])


class PlatformTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="halo-extension-test-")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.time = 0
        self.model = Platform(self.path, clock=lambda: self.time)

    def act(self, command, **kwargs):
        return self.model.act(command, kwargs, "desktop")

    def view(self):
        return self.model.view("desktop")

    def review(self, candidate):
        self.act("release_check", candidate=candidate)
        review = self.view()["review"]
        return {k: review[k] for k in ("ticket", "fingerprint")}

    def test_A17_isolated_decline_switch_failure_recovery_and_restart(self):
        before = self.view()["current"]
        for blocked in ("expanded", "regress"):
            self.act("release_check", candidate=blocked)
            self.assertFalse(self.view()["review"])
            self.assertEqual(self.view()["latest"]["status"], "blocked")
        proposal = self.review("fixed")
        self.assertEqual(self.view()["review"]["baseline"], 1)
        self.assertEqual(self.view()["review"]["reminders"], 0)
        self.assertEqual(self.view()["review"]["normal"], 1)
        self.act("release_reject", **proposal)
        self.assertRaises(ValueError, self.act, "release_approve", **proposal)
        self.assertEqual(self.view()["current"], before)
        self.act("release_approve", **self.review("fixed"))
        approved = self.view()["current"]
        self.assertNotEqual(approved, before)
        for bad in ("broken", "lost_task"):
            self.act("release_approve", **self.review(bad))
            self.assertEqual(self.view()["latest"]["status"], "rolled_back")
            self.assertEqual(self.view()["current"], approved)
        self.model = Platform(self.path)
        self.assertEqual(self.view()["current"], approved)
        self.act("release_rollback", current=approved)
        self.assertEqual(self.view()["current"], before)

    def test_A17_pending_approval_expires_and_never_persists(self):
        request = self.review("fixed")
        self.time += 121
        self.assertRaises(ValueError, self.act, "release_approve", **request)
        request = self.review("fixed")
        request["fingerprint"] = "changed"
        self.assertRaises(ValueError, self.act, "release_approve", **request)
        request = self.review("fixed")
        self.model.invalidate()
        self.assertEqual(self.view()["latest"]["status"], "expired")
        self.assertRaises(ValueError, self.act, "release_approve", **request)
        request = self.review("fixed")
        with patch.dict(VERSIONS["fixed"], {"scopes": ["camera.stream"]}):
            self.assertRaises(ValueError, self.act, "release_approve", **request)
        request = self.review("fixed")
        self.model = Platform(self.path)
        self.assertFalse(self.view()["review"])
        self.assertRaises(ValueError, self.act, "release_approve", **request)
        self.assertEqual(self.view()["current"], "1.0.0")

    def test_host_rejects_phone_extra_fields_and_unknown_actions(self):
        self.assertEqual(self.model.view("phone"), {})
        self.assertRaises(ValueError, self.model.act, "guard", {}, "phone")
        self.assertRaises(ValueError, self.act, "command")
        self.assertRaises(ValueError, self.act, "guard", any=True)
        self.assertRaises(ValueError, self.act, "budget_setup", remaining=90)
        self.act("guard")
        self.assertEqual(len(self.view()["guard"]), 3)
        self.act("budget_setup", remaining=8800, fresh=True, paused=False,
                 development=1000, research=500, month_limit=100)
        self.act("budget_reserve", provider="api", kind="text", estimate=80)
        key = next(iter(self.view()["budget"]["pending"]))
        self.assertTrue(self.view()["budget"]["warning"])
        self.act("budget_settle", key=key, actual=40)
        self.assertEqual(self.view()["budget"]["spent"]["text"], 40)

    def test_manifest_contract_and_isolated_plugins(self):
        entries, rejected = scan(ROOT / "extensions")
        self.assertEqual(rejected, 0)
        versions = entries["halo.bowl"]
        m = next(iter(versions.values()))
        for change in [{"domains": ["external.invalid"]}, {"retention_seconds": 1},
                       {"engine": "script"}, {"actions": ["publish"]}, {"code": "pass"},
                       {"min_platform": "9.0.0"}, {"reads": ["private.notes"]}, {"cpu_ms": True}]:
            self.assertRaises(ValueError, validate, dict(m, **change))
        self.assertRaises(ValueError, run_worker, {"op": "unknown"})
        self.assertRaises(ValueError, run_worker, {"op": "pulse.v1", "sample": "x" * 3000})
        self.assertRaises(ValueError, run_worker, {"op": "food-tile.v1", "sample": {"tile": []}})
        catalog = self.path / "declarations"
        catalog.mkdir()
        alternate = m | {"id": "example.food", "name": "自定义演示"}
        (catalog / "test.halo.json").write_text(json.dumps(alternate), encoding="utf8")
        (catalog / "bad.halo.json").write_text('{"name":"test","name":"bad"}', encoding="utf8")
        self.model = Platform(self.path, catalog_dir=catalog)
        row = self.view()["catalog"][0]
        self.assertEqual(self.view()["rejected"], 1)
        args = {"id": row["id"]}
        self.act("extension_install", key=row["versions"][0]["key"], **args)
        self.assertRaises(ValueError, self.act, "extension_test", scene="full", **args)
        self.act("extension_enable", **args)
        for scene, expected in (("full", "full"), ("low", "low"), ("empty", "empty"),
                                ("shifted", "unknown"), ("offline", "unknown"), ("frozen", "unknown"),
                                ("occluded", "unknown")):
            self.act("extension_test", scene=scene, **args)
            result = self.view()["catalog"][0]["entry"]["result"]
            self.assertEqual(result["level"], expected)
            self.assertNotIn("tile", result)
        self.act("extension_configure", threshold=10, **args)
        self.act("extension_test", scene="low", **args)
        self.assertEqual(self.view()["catalog"][0]["entry"]["result"]["level"], "full")

    def test_plugin_lifecycle_and_skill_versioning(self):
        bowl,pulse = self.view()["catalog"]
        versions = bowl["versions"]
        for row in (bowl,pulse):
            self.act("extension_install", id=row["id"], key=row["versions"][0]["key"])
            self.act("extension_enable", id=row["id"])
        self.act("extension_test", id=pulse["id"], scene="tick")
        self.assertTrue(self.view()["catalog"][1]["entry"]["result"]["online"])
        self.act("extension_install", id=bowl["id"], key=versions[1]["key"])
        self.assertFalse(self.view()["catalog"][0]["entry"]["enabled"])
        self.act("extension_rollback", id=bowl["id"])
        self.assertEqual(self.view()["catalog"][0]["entry"]["key"], versions[0]["key"])
        self.act("extension_revoke", id=bowl["id"])
        self.assertRaises(ValueError, self.act, "extension_enable", id=bowl["id"])
        self.act("extension_disable", id=pulse["id"])
        self.act("extension_uninstall", id=pulse["id"])
        self.assertIsNone(self.view()["catalog"][1]["entry"])
        for level in (3,5):
            self.act("skill", engine="pulse.v1", threshold=level, cooldown=90, cancel="offline")
        self.act("skill_back")
        self.assertEqual(self.view()["skills"][0]["threshold"], 3)
        self.assertEqual(sum("生成模拟卡片" in x for x in self.view()["trace"]), 1)
        self.assertEqual(sum("冷却中" in x for x in self.view()["trace"]), 1)

    def test_worker_timeout_only_affects_current_test(self):
        with patch("platform_extensions.subprocess.run", side_effect=OSError):
            self.assertRaises(ValueError, self.act, "release_check", candidate="fixed")
        self.assertEqual(self.view()["current"], "1.0.0")
        self.assertTrue(self.review("fixed"))


if __name__ == "__main__":
    unittest.main()
