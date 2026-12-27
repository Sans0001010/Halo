"""Isolated observation and frame tests. Never instantiate a real input device."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import tempfile
import unittest

from senses import Senses
from senses_signals import fixture, normalize
from senses_vision import BOWL, MASK, GrayFrame, calibrate, fixture as chart, measure


class ObservationLab(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="halo-observe-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.lab = Senses(self.path)

    def view(self):
        return self.lab.view("desktop")

    def act(self, action, **data):
        self.lab.act(action, data, "desktop")
        return self.view()

    def case(self, *steps):
        for name in steps:
            result = self.act("signal", kind=name)
            self.assertFalse(result["output"])
            self.assertFalse(result["capture"])
        return result

    def frame(self, sample, slot="B"):
        return self.act("sample", slot=slot, sample=sample)["cameras"][slot]

    def test_A05_alarm_and_natural_wake_once_after_restart(self):
        state = self.case("alarm", "activity")
        self.assertEqual(state["observations"], 1)
        first = state["delivery"]
        self.assertEqual(first["evidence"], ["持续离床两分钟", "闹钟停止"])
        self.assertEqual(first["channel"], "observation")
        self.lab = Senses(self.path)
        again = self.case("activity", "awake", "nap", "late_sync", "midnight")
        self.assertEqual(again["delivery"], first)
        other = self.case("next", "activity", "interaction")
        self.assertEqual(other["observations"], 2)
        self.assertIn("本人操作电脑", other["delivery"]["evidence"])
        self.assertNotEqual(first["id"], other["delivery"]["id"])
        self.assertEqual(self.case("next", "interaction", "activity")["observations"], 3)

    def test_A05_negative_signals_unknown_identity_expiry_and_duplicate_inputs(self):
        for events in (("alarm", "snooze", "activity"), ("activity", "returned", "alarm"),
                       ("activity", "unlock", "pet"), ("late_sync", "activity"),
                       ("alarm", "advance", "activity"), ("skip", "awake"),
                       ("nap", "alarm", "activity"), ("alarm", "alarm", "interaction")):
            with self.subTest(events=events):
                self.assertIsNone(self.case("next", *events)["delivery"])
        duplicate = self.case("next", "sleep_end", "health_copy")
        self.assertEqual(len(duplicate["events"]), 1)
        self.assertIsNone(duplicate["delivery"])
        self.assertIsNotNone(self.case("activity")["delivery"])
        for where in ("unknown", "away"):
            self.act("home", value=where)
            self.assertIsNone(self.case("next", "alarm", "activity")["delivery"])
            self.assertIsNone(self.act("home", value="home")["delivery"])

    def test_A05_over_midnight_window_and_quiet_day(self):
        self.act("window", start="23:00", end="03:00", late="22:30", schedule="daily")
        self.assertIsNone(self.case("awake")["delivery"])
        self.assertIsNotNone(self.case("midnight", "alarm", "activity")["delivery"])
        self.assertTrue(self.case("night")["late_note"])
        self.assertEqual(self.case("night")["observations"], 1)
        with self.assertRaises(ValueError):
            self.act("window", start="23:70", end="04:00", late="23:00", schedule="daily")

    def test_A08_work_meeting_and_game_defer_until_idle_or_expiration(self):
        for scene in ("meeting", "work", "game", "quiet"):
            with self.subTest(scene=scene):
                self.act("scene", value=scene)
                state = self.case("next", "alarm", "activity", "reminder")
                self.assertEqual(state["route"], "defer")
                self.assertEqual(state["reminder"]["route"], "defer")
                self.assertIsNone(state["delivery"])
                self.case("advance")
                state = self.act("scene", value="idle")
                self.assertEqual(state["reminder"]["route"], "expired")
                self.assertIsNone(state["delivery"])
        self.act("scene", value="meeting")
        self.case("alarm", "activity", "reminder")
        state = self.act("scene", value="idle")
        self.assertEqual(state["reminder"]["route"], "observe")
        self.assertEqual(state["observations"], 1)
        self.act("scene", value="visitor")
        state = self.case("next", "reminder", "awake", "calendar", "sleep_end")
        self.assertIsNone(state["delivery"])
        self.assertIsNone(state["calendar"])
        self.assertEqual(state["history"], [])
        self.assertEqual(state["reminder"]["route"], "private")

    def test_A09_locked_switch_sign_out_sleep_and_boot_do_not_reuse_session(self):
        for scene in ("locked", "switched", "logged_out", "sleep", "boot"):
            self.case("next", "alarm")
            self.act("scene", value=scene)
            with self.assertRaises(ValueError):
                self.case("awake")
            state = self.case("reminder")
            self.assertEqual(state["route"], "blocked")
            self.case("advance")
            self.act("scene", value="idle")
            self.assertIsNone(self.case("activity")["delivery"])
            self.assertEqual(self.view()["reminder"]["route"], "expired")

    def test_A10_omit_old_weather_and_stale_oura_when_offline(self):
        report = self.case("weather", "calendar", "awake")["delivery"]["text"]
        self.assertIn("19 °C", report)
        self.assertIn("项目讨论", report)
        self.assertNotIn("19 °C", self.case("next", "old_weather", "awake")["delivery"]["text"])
        self.case("next", "weather", "calendar", "network_loss")
        with self.assertRaises(ValueError):
            self.case("sleep_end")
        report = self.case("alarm", "activity")["delivery"]["text"]
        self.assertNotIn("19 °C", report)
        self.assertNotIn("项目讨论", report)

    def test_A11_channels_independent_per_fault_and_pause(self):
        for trouble in ("offline", "covered", "glare", "move", "freeze", "switch"):
            for bad, good in (("A", "B"), ("B", "A")):
                with self.subTest(trouble=trouble, bad=bad):
                    self.frame("low", bad)
                    other = self.frame("full", good)
                    broken = self.frame(trouble, bad)
                    self.assertEqual(broken["result"], "未知")
                    self.assertEqual(broken["streak"], 0)
                    self.assertEqual(self.view()["cameras"][good], other)
                    self.assertEqual(self.view()["home"], "home")
        self.act("channel", slot="A", enabled=False)
        with self.assertRaises(ValueError):
            self.frame("low", "A")
        self.assertEqual(self.frame("low")["status"], "在线")

    def test_A11_configuration_mask_and_day_night_recalibration(self):
        self.act("zone", slot="A", area=BOWL, mask=BOWL)
        self.assertEqual(self.frame("low", "A")["result"], "未知")
        with self.assertRaises(ValueError):
            self.act("calibrate", slot="A", light="day")
        self.act("zone", slot="A", area=BOWL, mask=MASK)
        self.assertEqual(self.frame("full", "A")["result"], "未知")
        self.act("calibrate", slot="A", light="day")
        self.assertEqual(self.frame("full", "A")["result"], "足量")
        self.act("light", slot="A", light="night")
        self.assertEqual(self.frame("empty", "A")["result"], "未知")
        self.act("calibrate", slot="A", light="night")
        self.assertEqual(self.frame("empty", "A")["result"], "空碗")
        with self.assertRaises(ValueError):
            self.act("zone", slot="A", area=[50, 20, 51, 60], mask=MASK)
        with self.assertRaises(ValueError):
            self.act("zone", slot="A", area=[True, 20, 51, 60], mask=MASK)

    def test_A05_A11_room_transition_bridges_to_observation_and_disconnect_invalidates(self):
        self.case("alarm")
        for sample in ("person", "clear"):
            result = self.act("room", slot="A", sample=sample)
            self.assertEqual(result["observations"], 0)
            self.assertEqual(result["home"], "home")
        result = self.act("room", slot="A", sample="bed_exit")
        self.assertEqual(result["observations"], 1)
        self.case("next")
        self.act("room", slot="A", sample="bed_exit")
        self.frame("offline", "A")
        self.assertIsNone(self.case("interaction")["delivery"])
        self.assertEqual(self.view()["cameras"]["A"]["activity"], "未知")
        self.case("next")
        self.act("room", slot="A", sample="bed_exit")
        self.frame("offline", "B")
        self.assertEqual(self.case("interaction")["observations"], 2)
        self.case("next")
        before = self.view()["cameras"]["B"]["room_area"]
        self.act("zone", slot="A", area=BOWL, mask=MASK, room_area=[0, 0, 15, 100])
        self.act("room", slot="A", sample="bed_exit")
        self.assertIsNone(self.case("interaction")["delivery"])
        self.assertEqual(self.view()["cameras"]["B"]["room_area"], before)

    def test_A12_three_low_once_two_full_clear(self):
        for sample in ("low", "empty", "covered", "low", "empty"):
            self.assertFalse(self.frame(sample)["alert"])
        self.assertTrue(self.frame("low")["alert"])
        self.lab = Senses(self.path)
        for sample in ("low", "empty", "freeze", "full", "glare", "full"):
            cam = self.frame(sample)
            self.assertTrue(cam["alert"])
            self.assertEqual(cam["notices"], 1)
        self.assertFalse(self.frame("full")["alert"])
        for sample in ("low", "low", "low"):
            cam = self.frame(sample)
        self.assertEqual(cam["notices"], 2)
        self.assertNotIn("fingerprint", json.dumps(self.view()))

    def test_A14_persistent_privacy_and_guest_no_plugin_reenable(self):
        self.frame("low")
        self.case("alarm", "weather", "calendar", "sleep_end")
        self.act("privacy", enabled=True)
        self.lab = Senses(self.path)
        state = self.view()
        self.assertTrue(state["privacy"])
        self.assertEqual(state["events"], [])
        self.assertIsNone(state["calendar"])
        self.assertFalse(self.lab._marks)
        self.assertTrue(all(c["status"] == "已停止" for c in state["cameras"].values()))
        for via in ("phone", "plugin", "voice"):
            with self.assertRaises(ValueError):
                self.lab.act("privacy", {"enabled": False}, via)
            self.assertEqual(set(self.lab.view(via)), {"privacy", "guest"})
        with self.assertRaises(ValueError):
            self.frame("full")
        self.act("guest", enabled=True)
        self.act("privacy", enabled=False)
        with self.assertRaises(ValueError):
            self.case("awake")
        self.act("guest", enabled=False)
        self.assertIsNone(self.case("activity")["delivery"])
        self.assertFalse(self.view()["capture"])


class AdapterChecks(unittest.TestCase):
    def test_minimal_event_fields_date_and_independence(self):
        now = datetime(2026, 12, 28, 7, tzinfo=timezone(timedelta(hours=8)))
        alarm = {"kind":"alarm", "observed_at":now.isoformat(), "id":"signal-001"}
        for extra in ({"secret":"not accepted"}, {"observed_at":"2026-12-28"},
                      {"observed_at":(now+timedelta(seconds=30)).isoformat()}, {"kind":"untrusted"}):
            with self.assertRaises(ValueError):
                normalize("shortcut", dict(alarm, **extra), now)
        self.assertEqual(normalize("shortcut", alarm, now)["kind"], "alarm")
        motion = normalize("room", dict(alarm, kind="activity", duration_s=119), now)
        self.assertEqual(motion["kind"], "brief")
        self.assertEqual(fixture("sleep_end", now, 1)["event_id"], fixture("health_copy", now, 2)["event_id"])
        with self.assertRaises(ValueError):
            normalize("shortcut", alarm, now.replace(tzinfo=None))

    def test_A11_repeat_frame_detected_only_inside_crop(self):
        refs = {"day":calibrate(BOWL, MASK, "day")}
        sample = chart("full", "day", 5)
        value = measure(sample, BOWL, MASK, refs)
        self.assertEqual(value.level, "full")
        outside = GrayFrame(bytes([0]) + sample.pixels[1:], sample.width, sample.height, "day")
        repeated = measure(outside, BOWL, MASK, refs, value.fingerprint)
        self.assertEqual(repeated.reason, "freeze")
        bad = GrayFrame(b"", 1920, 1080, "day")
        self.assertEqual(measure(bad, BOWL, MASK, refs).reason, "invalid")
