"""Offline clock, isolated encrypted profile and stub Oura. No live user data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

import device_links
import oura_link as api
import oura_watch as watch
from storage import Store


class Watch(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.db = Store(self.folder/"device-links.sqlite3")
        self.account = dict(access="fake-token", refresh="fake-refresh", client="client", secret="secret",
                            expires=2**40, mode="full", scopes=["daily", "personal"])
        self.db.save(dict(oura=self.account))
        self.host = SimpleNamespace(active=lambda: True, demo=False, closing=Event(), privacy=False,
                                    epoch="A", guest=False)
        self.now = datetime.fromisoformat("2026-12-02T07:28:30+08:00")
        self.observer = watch.Observer(self.host, self.folder, lambda: self.now)
        self.api = self.enterContext(patch.object(api, "request", return_value=dict(data=[])))
        self.enterContext(patch.object(watch, "local_now", side_effect=lambda: self.now))

    def call(self, op="wake_status", **params):
        response = {}
        device_links.run(dict(action=op, approved=True, **params), self.db, response.update)
        return response.get("wake", response)

    def doc(self, age=30, ident="not-a-public-id", **extra):
        end = self.now-timedelta(seconds=age)
        return dict(dict(id=ident, type="long_sleep", bedtime_start=(end-timedelta(hours=8)).isoformat(),
                         bedtime_end=end.isoformat(), total_sleep_duration=25000, heart_rate=["sensitive"]), **extra)

    def tick(self, seconds=0, *records):
        self.now += timedelta(seconds=seconds)
        self.api.return_value = dict(data=list(records))
        self.observer.step()
        return self.call()

    def start(self):
        self.call("wake_start")
        self.tick()

    def candidate(self):
        self.start()
        self.now += timedelta(seconds=120)
        return self.tick(0, self.doc(74))

    def test_opt_in_requires_daily_and_explicit_approval(self):
        self.tick()
        with self.assertRaises(api.LinkError):
            device_links.run(dict(action="wake_start"), self.db)
        self.db.save(dict(oura=dict(self.account, scopes=["personal"])))
        with self.assertRaises(api.LinkError):
            self.call("wake_start")
        self.tick()
        self.api.assert_not_called()
        self.assertNotIn("wake", self.db.load()["oura"])

    def test_first_records_baseline_and_minimal_single_route(self):
        self.call("wake_start")
        before = self.call()
        self.assertFalse(before["checked"])
        result = self.tick(0, self.doc(5))
        self.assertEqual(result["samples"], 0)
        self.assertEqual(result["rows"], [])
        self.assertTrue(result["checked"])
        url = urlsplit(self.api.call_args.args[0])
        self.assertEqual(url.path, api.SLEEP)
        args = parse_qs(url.query)
        self.assertEqual(args["fields"], ["id,type,bedtime_start,bedtime_end,total_sleep_duration"])
        self.assertEqual(args["start_date"], ["2026-12-01"])
        self.assertEqual(args["end_date"], [self.now.isoformat()])
        self.assertNotIn("wake", self.call("status"))
        self.assertNotIn("fake-token", json.dumps(result))
        for term in ("not-a-public-id", "sensitive", "bedtime_start", "total_sleep_duration"):
            self.assertNotIn(term, str(self.db.load()))

    def test_end_to_first_seen_and_repeated_cross_midnight_record(self):
        result = self.candidate()
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["reviewed"], 0)
        self.assertEqual(result["rows"][0]["delay"], 74)
        self.assertEqual(result["rows"][0]["kind"], "possible")
        self.assertEqual(self.tick(120, self.doc(74))["rows"], result["rows"])
        self.observer = watch.Observer(self.host, self.folder, lambda: self.now)
        self.assertEqual(self.tick(2, self.doc(194))["rows"], result["rows"])
        self.assertEqual(self.api.call_count, 3)
        self.assertEqual(self.tick(118, self.doc(192))["rows"], result["rows"])

    def test_owner_review_reversible_not_automatic_or_a_command(self):
        event = self.candidate()["rows"][0]
        with self.assertRaises(api.LinkError):
            self.call("wake_no", profile="unrelated")
        for op, count, wrong in [("wake_no", 1, 1), ("wake_yes", 1, 0), ("wake_clear", 0, 0)]:
            result = self.call(op, profile=event["key"])
            self.assertEqual((result["reviewed"], result["falseCount"]), (count, wrong))
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(set(self.db.load()), {"oura"})
        for file in self.folder.iterdir():
            content = file.read_bytes()
            for literal in [event["key"], "possible", "fake-token", "2026-12-02"]:
                self.assertNotIn(literal.encode(), content)

    def test_revision_flags_original_does_not_double_count_or_infer_error(self):
        event = self.candidate()["rows"][0]
        update = self.tick(120, self.doc(0))
        self.assertEqual(update["samples"], 1)
        self.assertEqual(update["rows"][0]["key"], event["key"])
        self.assertTrue(update["rows"][0]["revised"])
        self.assertEqual(update["reviewed"], 0)
        self.assertEqual(update["falseCount"], 0)

    def test_nap_missing_end_and_future_never_infer(self):
        self.start()
        self.now += timedelta(seconds=120)
        result = self.tick(0, self.doc(type="late_nap"), self.doc(-25), self.doc(bedtime_end=None))
        self.assertEqual(result["rows"], [])
        self.assertFalse(result["issue"])

    def test_late_sync_counted_as_delay_only(self):
        self.start()
        for _ in range(5):
            self.tick(120)
        self.now += timedelta(seconds=120)
        result = self.tick(0, self.doc(601))
        row = result["rows"][0]
        self.assertEqual(row["kind"], "late")
        self.assertEqual(row["delay"], 601)
        self.assertEqual(result["samples"], 1)
        with self.assertRaises(api.LinkError):
            self.call("wake_yes", profile=row["key"])

    def test_outside_window_not_a_morning_candidate_and_fast_transition(self):
        self.now = self.now.replace(hour=5, minute=59, second=0)
        self.start()
        self.tick(59)
        self.assertEqual(self.api.call_count, 1)
        result = self.tick(1, self.doc(age=10))
        self.assertEqual(result["rows"][0]["kind"], "outside")
        self.tick(119)
        self.assertEqual(self.api.call_count, 2)
        self.tick(1)
        self.assertEqual(self.api.call_count, 3)
        self.assertEqual(watch.interval(self.now.replace(hour=14)), 1800)

    def test_gap_resume_no_backfill(self):
        self.start()
        result = self.tick(700, self.doc(-630))
        self.assertEqual(result["rows"][0]["kind"], "gap")
        self.assertEqual(result["samples"], 0)

    def test_pause_survives_restart_and_resume_is_a_gap(self):
        self.start()
        self.call("wake_pause")
        self.observer = watch.Observer(self.host, self.folder, lambda: self.now)
        self.tick(3600)
        self.assertEqual(self.api.call_count, 1)
        self.call("wake_start")
        self.assertEqual(self.tick(0, self.doc())["rows"][0]["kind"], "gap")

    def test_privacy_guest_lock_demo_and_shutdown(self):
        self.call("wake_start")
        for flag in ("privacy", "guest", "demo"):
            setattr(self.host, flag, True)
            self.tick(120)
            setattr(self.host, flag, False)
        self.host.active = lambda: False
        self.tick(120)
        self.host.active = lambda: True
        self.host.closing.set()
        self.tick(120)
        self.api.assert_not_called()

    def test_privacy_changes_during_request_no_commit_and_no_more_pages(self):
        self.start()
        def switch(*args, **kwargs):
            self.host.epoch = "B"
            return dict(data=[self.doc()], next_token="second")
        self.api.side_effect = switch
        self.assertEqual(self.tick(120)["rows"], [])
        self.assertEqual(self.api.call_count, 2)

    def test_pause_mid_request_does_not_resurrect_state(self):
        self.start()
        def pause(*args, **kwargs):
            self.call("wake_pause")
            return dict(data=[self.doc()])
        self.api.side_effect = pause
        result = self.tick(120)
        self.assertFalse(result["enabled"])
        self.assertEqual(result["rows"], [])

    def test_disconnect_while_polling_does_not_resurrect_grant(self):
        self.start()
        def forget(*args, **kwargs):
            self.call("forget_oura", confirmed=True)
            return dict(data=[self.doc()])
        self.api.side_effect = forget
        self.tick(120)
        self.assertEqual(self.db.load(), {})

    def test_error_backoff_no_secrets_or_delay_on_retry(self):
        self.start()
        self.api.side_effect = api.RateLimited("sensitive")
        result = self.tick(120)
        self.assertIn("限流", result["issue"])
        self.assertNotIn("sensitive", str(result))
        self.api.side_effect = None
        self.tick(1799)
        self.assertEqual(self.api.call_count, 2)
        result = self.tick(1, self.doc())
        self.assertFalse(result["issue"])
        self.assertEqual(result["rows"][0]["kind"], "gap")

    def test_partial_bad_page_or_invalid_time_not_success(self):
        self.start()
        good = self.call()["checked"]
        self.api.side_effect = [dict(data=[self.doc()], next_token="page2"), dict(data="invalid")]
        result = self.tick(120)
        self.assertEqual(result["checked"], good)
        self.assertFalse(result["rows"])
        self.api.side_effect = None
        result = self.tick(120, self.doc(bedtime_end="2026-12-02T07:30:00"))
        self.assertTrue(result["issue"])
        self.assertEqual(result["samples"], 0)

    def test_one_refresh_token_across_host_and_window_keeps_feedback(self):
        event = self.candidate()["rows"][0]
        self.call("wake_no", profile=event["key"])
        with self.db.edit() as data:
            data["oura"]["expires"] = 0
            data["camera"] = {"marker": "unchanged"}
        def issue(*args, **kwargs):
            time.sleep(.06)
            return dict(self.account, refresh="next")
        with patch.object(api, "issue", side_effect=issue) as mock, ThreadPoolExecutor(2) as pool:
            results = list(pool.map(api.current, [Store(self.db.path), Store(self.db.path)]))
            mock.assert_called_once()
            self.assertEqual([a["refresh"] for a in results], ["next", "next"])
        self.assertEqual(self.db.load()["camera"], {"marker": "unchanged"})
        self.assertEqual(self.call()["falseCount"], 1)

    def test_real_worker_loop_without_ui_or_morning_objects(self):
        self.call("wake_start")
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(self.observer.run)
            try:
                deadline = time.monotonic()+4
                while not self.call()["checked"] and time.monotonic()<deadline:
                    time.sleep(.02)
                self.assertTrue(self.call()["checked"])
            finally:
                self.host.closing.set()
            worker.result(timeout=2)
        self.api.assert_called_once()

    def test_late_publication_after_coverage_gap_is_not_a_latency_sample(self):
        self.start()
        self.host.active = lambda: False
        self.tick(180)
        self.host.active = lambda: True
        self.tick()
        self.assertEqual(self.tick(120, self.doc(60))["rows"][0]["kind"], "gap")

    def test_normalization_multiple_pages_and_a_second_timezone(self):
        self.start()
        self.now += timedelta(seconds=120)
        doc = self.doc(45)
        for key in ("bedtime_end", "bedtime_start"):
            doc[key] = datetime.fromisoformat(doc[key]).astimezone(
                datetime.fromisoformat("2026-12-01T00:00:00Z").tzinfo).isoformat()
        self.api.side_effect = [dict(data=[self.doc(30, "short", total_sleep_duration=600)], next_token="next"),
                                dict(data=[doc, doc])]
        result = self.tick()
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["rows"][0]["delay"], 45)
        self.assertEqual(result["rows"][0]["day"], "12/02")

    def test_reconnect_replaces_observations_without_reusing_consent(self):
        self.candidate()
        with patch.object(api,"connect",return_value=dict(self.account,access="other")):
            result = self.call("reconnect_oura", confirmed=True, mode="full")
        self.assertFalse(result["enabled"])
        self.assertEqual(result["rows"], [])
        self.api.reset_mock()
        self.tick(180)
        self.api.assert_not_called()

    def test_rolling_retention_including_while_paused(self):
        self.candidate()
        self.call("wake_pause")
        self.now += timedelta(days=14)
        self.tick()
        self.assertEqual(self.db.load()["oura"]["wake"]["events"], [])
