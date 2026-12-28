"""Real local Host and temporary DPAPI/SQLite. No foreground capture, devices or notifications."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from host import Host
from pairing import Denied
import tray


class AttentionSchedulerTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(prefix="halo-attention-test-"))
        self.folder = Path(temp) / "profile-synthetic"
        self.now = datetime(2027, 3, 1, 9).timestamp()
        self.unlocked = True
        self.sample = self.enterContext(patch("attention_windows.sample_context",
                                              return_value={"kind": "normal", "idle": 10}))
        for dependency in ("attention_windows._context_api", "attention_windows._notice_api",
                           "host.WindowsAudio", "host.Voice", "socket.socket",
                           "socket.getaddrinfo", "socket.create_connection", "tray.open_window"):
            blocked = self.enterContext(patch(dependency, side_effect=AssertionError("Real IO is out of scope")))
            self.addCleanup(blocked.assert_not_called)
        self.enterContext(patch("hub.LocalInput", return_value=SimpleNamespace(available=False)))
        self.make_host()

    def make_host(self):
        self.device = dict(id="fake-speaker", name="合成设备", kind="speaker",
                           default=True, muted=False, volume=50)
        adapter = Mock()
        adapter.devices.return_value = [self.device]
        adapter.play.side_effect = AssertionError("The adapter must never be opened")
        voice = SimpleNamespace(name="测试音色", phrase="模拟", clips={"test": b""}, mandarin=True)
        self.host = Host(self.folder, "http://127.0.0.1:9870", demo=False, adapter=adapter,
                         voice=voice, active=lambda: self.unlocked)
        self.life = self.host.life
        self.life.clock = lambda: self.now
        self.assistant = self.host.attention
        self.assistant.started = self.assistant.last_input = self.now
        self.host.sound.play = Mock(side_effect=self.start_synthetic_playback)

    def start_synthetic_playback(self, delay, source, *, reply, ready, time_allowed):
        sound = self.host.sound
        sound.run_id = "synthetic-run"
        sound.cancel = threading.Event()
        sound.state, sound.source = "playing", source

    def settings(self, **kwargs):
        for key, value in kwargs.items():
            self.assistant.act("set", {"key": key, "value": value})

    def tick(self, seconds=0, *, kind=None, idle=10):
        self.now += seconds
        if kind:
            self.sample.return_value = {"kind": kind, "idle": idle}
        self.assistant.tick()

    def say(self, text="十秒后提醒我核对样例"):
        result = self.assistant.act("say", {"text": text})
        self.assertIn("id", result, result)
        return result["id"]

    def task(self, uid):
        return next(t for t in self.life._state["tasks"] if t["id"] == uid)

    def transition(self, uid, state, role="desktop", version=None):
        payload = {"id": uid, "state": state, "version": version or self.task(uid)["version"]}
        return self.host.module("life", {"action": "task", "data": payload}, role, "local-fixture")

    def inbox(self):
        return self.assistant.view()["inbox"]

    def test_default_local_only_and_unseen_expires_without_followup(self):
        uid = self.say()
        self.tick(9)
        self.assertEqual(self.inbox(), [])
        self.tick(1)
        self.assertEqual(len(self.inbox()), 1)
        self.assertIn("核对样例", self.inbox()[0]["text"])
        self.assertFalse(self.inbox()[0]["seen"])
        self.assertFalse(self.assistant.pending_notice)
        self.assertIsNone(self.assistant.take_notice())
        self.tick(900)
        self.tick(1800)
        self.assertEqual(len(self.inbox()), 1)
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.tick(900)
        self.assertFalse(self.inbox())
        self.assertIsNone(self.task(uid)["due"])
        self.assertIsNone(self.task(uid)["outstanding"])
        self.assertEqual(self.task(uid)["reminder"], "")
        self.sample.assert_not_called()
        self.host.sound.play.assert_not_called()

    def test_seen_multiple_times_and_followups_only_after_delivery(self):
        uid = self.say()
        for seconds, attempt in ((10, 1), (900, 2), (1800, 3)):
            self.tick(seconds - 1)
            self.assertFalse(any(not r["seen"] for r in self.inbox()))
            self.tick(1)
            waiting = [r for r in self.inbox() if not r["seen"]]
            self.assertEqual(len(waiting), 1)
            ref = {"id": waiting[0]["id"]}
            self.assistant.act("seen", ref)
            self.assistant.act("seen", ref)
            self.assertEqual(self.task(uid)["attempts"], attempt)
        self.assertIsNone(self.task(uid)["due"])
        self.tick(3601)
        self.assertFalse(self.inbox())

    def test_simultaneous_claims_only_one_banner_and_no_double_charge_of_attempts(self):
        self.settings(notifications=True)
        uid = self.say()
        self.tick(10)
        self.assertTrue(self.assistant.pending_notice)
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(lambda _: self.assistant.take_notice(), range(8)))
        claimed = [r for r in claims if r]
        self.assertEqual(claimed, [{"id": self.inbox()[0]["id"]}])
        ref = claimed[0]
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assistant.notice_result("unrelated-id", True)
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assistant.notice_result(ref["id"], True)
        self.assistant.notice_result(ref["id"], True)
        self.assertEqual(self.task(uid)["attempts"], 1)
        due = self.task(uid)["due"]
        self.assertEqual(due, self.now + 900)
        self.tick(8)
        self.assistant.act("seen", ref)
        self.assertEqual(self.task(uid)["attempts"], 1)
        self.assertEqual(self.task(uid)["due"], due)
        self.assertIsNone(self.assistant.take_notice())

    def test_unconfirmed_banner_keeps_local_unread_until_seen(self):
        self.settings(notifications=True)
        uid = self.say()
        self.tick(10)
        ref = self.assistant.take_notice()
        self.assistant.notice_result(ref["id"], False)
        self.assistant.notice_result(ref["id"], True)
        self.tick(910)
        self.assertEqual(len(self.inbox()), 1)
        self.assertFalse(self.inbox()[0]["seen"])
        self.assertIsNone(self.assistant.take_notice())
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assistant.act("dismiss", ref)
        self.assertFalse(self.inbox())
        self.assertEqual(self.task(uid)["attempts"], 1)
        self.assertEqual(self.task(uid)["due"], self.now + 900)

    def test_seen_before_tray_poll_or_disabled_never_redisplays(self):
        self.settings(notifications=True)
        uid = self.say()
        self.tick(10)
        self.assistant.act("seen", {"id": self.inbox()[0]["id"]})
        self.assertIsNone(self.assistant.take_notice())
        self.assertEqual(self.task(uid)["attempts"], 1)
        self.tick(900)
        self.settings(notifications=False)
        self.assertIsNone(self.assistant.take_notice())
        self.settings(notifications=True)
        self.tick(1)
        self.assertIsNone(self.assistant.take_notice())
        self.assertTrue(any(not r["seen"] for r in self.inbox()))

    def test_cancel_or_snooze_invalidates_stale_notice(self):
        self.settings(notifications=True)
        uid = self.say()
        self.tick(10)
        first = self.assistant.take_notice()
        self.transition(uid, "later")
        self.assistant.notice_result(first["id"], True)
        self.assertFalse(self.inbox())
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assertEqual(self.task(uid)["due"], self.now + 600)
        self.tick(600)
        second = self.assistant.take_notice()
        self.assertNotEqual(first, second)
        self.transition(uid, "cancel")
        self.assistant.notice_result(second["id"], True)
        self.tick(3601)
        self.assertFalse(self.inbox())
        self.assertEqual(self.task(uid)["state"], "cancel")
        self.assertIsNone(self.task(uid)["due"])

    def test_cross_client_scope_and_completion_closes_regular_reminder_only(self):
        self.settings(notifications=True)
        self.host.pair.companion = True
        self.life.act("add", {"title": "共同任务", "minutes": 1}, "desktop")
        ordinary = self.life.view("companion")["tasks"][0]
        uid = ordinary["id"]
        private = self.say("两分钟后提醒我检查私人草稿")
        self.assertEqual([t["id"] for t in self.life.view("companion")["tasks"]], [uid])
        with self.assertRaises(ValueError):
            self.transition(private, "done", role="phone")
        with self.assertRaises(Denied):
            self.host.module("attention", {"action": "test_notice", "data": {}}, "phone", "fixture")
        self.tick(60)
        self.assertNotIn("attention", self.host.snapshot("phone"))
        self.transition(uid, "done", role="phone")
        with self.assertRaises(ValueError):
            self.transition(uid, "later", version=ordinary["version"])
        self.assertIsNone(self.assistant.take_notice())
        self.assertFalse(self.inbox())
        self.tick(60)
        self.assertEqual([r["task"] for r in self.inbox()], [private])
        self.assertFalse(self.task(uid)["reminder"])

    def test_restart_persists_task_and_inbox_but_never_replays_claimed_notice(self):
        self.settings(notifications=True)
        uid = self.say()
        self.make_host()
        self.tick(10)
        ref = self.assistant.take_notice()
        self.make_host()
        self.tick(1)
        self.assertIsNone(self.assistant.take_notice())
        self.assistant.notice_result(ref["id"], True)
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assertEqual([r["id"] for r in self.inbox()], [ref["id"]])
        self.assistant.act("seen", ref)
        self.assertEqual(self.task(uid)["attempts"], 1)

    def test_quiet_clears_todays_reminders_and_tomorrow_is_preserved(self):
        self.settings(notifications=True)
        first = self.say()
        second = self.say("一小时后提醒我整理资料")
        tomorrow = self.say("明天上午九点提醒我打开书本")
        self.tick(10)
        self.assistant.quiet_today()
        self.assertFalse(self.inbox())
        self.assertIsNone(self.assistant.take_notice())
        self.assertTrue(self.life.view("desktop")["day_quiet"])
        self.make_host()
        self.tick(86400 - 10)
        self.assertFalse(self.life.view("desktop")["day_quiet"])
        self.assertEqual([r["task"] for r in self.inbox()], [tomorrow])
        self.assertIsNone(self.task(first)["due"])
        self.assertIsNone(self.task(second)["due"])

    def test_game_end_requires_authorization_actual_transition_and_cooldown(self):
        with self.assertRaises(ValueError):
            self.assistant.act("say", {"text": "游戏结束后提醒我站起来"})
        self.settings(context=True)
        uid = self.say("游戏结束后提醒我站起来")
        self.tick(60, kind="normal")
        self.assertFalse(self.inbox())
        self.tick(5, kind="game")
        self.tick(60, kind="unknown", idle=0)
        self.tick(1, kind="normal")
        self.tick(50)
        self.assertFalse(self.inbox())
        self.tick(10, kind="game")
        self.tick(30, kind="normal")
        self.tick(19)
        self.assertFalse(self.inbox())
        self.tick(1)
        self.assertEqual([r["task"] for r in self.inbox()], [uid])
        self.tick(30)
        self.assertEqual(len(self.inbox()), 1)
        self.settings(context=False)
        self.sample.reset_mock()
        self.tick()
        self.sample.assert_not_called()

    def test_foreground_busy_then_release_and_excessively_late_skip(self):
        self.settings(context=True)
        uid = self.say()
        for kind in ("work", "meeting", "fullscreen", "game"):
            self.tick(20, kind=kind)
            self.assertFalse(self.inbox())
        self.tick(30, kind="normal")
        self.tick(19)
        self.assertFalse(self.inbox())
        self.tick(1)
        self.assertEqual([r["task"] for r in self.inbox()], [uid])
        self.transition(uid, "done")
        late = self.say()
        self.tick(20, kind="meeting")
        self.tick(3600, kind="normal")
        self.tick(30)
        self.assertIsNone(self.task(late)["due"])
        self.assertFalse(self.inbox())

    def test_host_busy_focus_and_resume(self):
        uid = self.say()
        self.host.transcribing = True
        self.tick(10)
        self.assertFalse(self.inbox())
        self.host.transcribing = False
        self.host.cloud.running = object()
        self.tick(10)
        self.assertFalse(self.inbox())
        self.host.cloud.running = None
        self.life.act("chat", {"text": "开始专注"}, "desktop")
        self.tick(10)
        self.assertFalse(self.inbox())
        self.life.act("chat", {"text": "结束专注"}, "desktop")
        self.tick(1)
        self.assertEqual([r["task"] for r in self.inbox()], [uid])

    def test_idle_and_at_pc_conditions(self):
        self.settings(context=True)
        idle_uid = self.say("空闲时提醒我喝水")
        active_uid = self.say("十分钟后如果我还在电脑前提醒我画图")
        self.tick(0, kind="normal", idle=5)
        self.tick(29)
        self.assertFalse(self.inbox())
        self.tick(1)
        self.assertEqual([r["task"] for r in self.inbox()], [idle_uid])
        self.transition(idle_uid, "done")
        self.tick(570, kind="normal", idle=320)
        self.assertFalse(self.inbox())
        self.tick(1, kind="normal", idle=2)
        self.assertEqual([r["task"] for r in self.inbox()], [active_uid])

    def test_recurring_completion_preserves_anchor_and_cancel_stops_future_cycles(self):
        uid = self.say("每隔十分钟提醒我收拾桌面")
        anchor = self.now
        self.tick(600)
        self.assertEqual(len(self.inbox()), 1)
        self.tick(25)
        self.transition(uid, "done")
        self.assertEqual(self.task(uid)["due"], anchor + 1200)
        self.tick(574)
        self.assertFalse(self.inbox())
        self.tick(1)
        self.assertEqual([r["task"] for r in self.inbox()], [uid])
        self.transition(uid, "cancel")
        self.tick(1200)
        self.assertFalse(self.inbox())
        self.assertIsNone(self.task(uid)["due"])

    def test_unread_recurrence_replaces_previous_without_skipping_or_stacking(self):
        uid = self.say("每隔十分钟提醒我收拾桌面")
        ids = set()
        for cycle in range(4):
            with self.subTest(cycle=cycle):
                self.tick(600)
                self.tick()
                self.assertEqual([r["task"] for r in self.inbox()], [uid])
                row = self.inbox()[0]
                self.assertFalse(row["seen"])
                self.assertNotIn(row["id"], ids)
                ids.add(row["id"])
                self.assertEqual(self.task(uid)["due"], self.now + 600)
                self.assertEqual(self.task(uid)["attempts"], 0)

    def test_stop_or_revocation_does_not_reissue_previous_notice(self):
        self.settings(notifications=True)
        for stop in (self.host.stop, self.host.revoke):
            with self.subTest(action=stop.__name__):
                uid = self.say()
                self.tick(10)
                self.assertTrue(self.assistant.pending_notice)
                stop()
                self.tick(11)
                self.assertIsNone(self.assistant.take_notice())
                self.assertEqual(self.task(uid)["attempts"], 0)
                self.assertEqual([r["task"] for r in self.inbox()], [uid])
                self.transition(uid, "cancel")

    def test_completion_or_cancellation_after_claim_revokes_display(self):
        self.settings(notifications=True)
        for change in ("done", "cancel", "later"):
            with self.subTest(change=change):
                uid = self.say()
                self.tick(10)
                claim = self.assistant.take_notice()["id"]
                self.assertTrue(self.assistant.notice_allowed(claim))
                self.transition(uid, change)
                self.assertFalse(self.assistant.notice_allowed(claim))
                self.assistant.notice_result(claim, False)
                self.assertEqual(self.task(uid)["attempts"], 0)

    def test_real_tray_worker_rechecks_when_companion_completes_during_handshake(self):
        self.settings(notifications=True)
        self.host.pair.companion = True
        self.life.act("add", {"title": "同步演练", "minutes": 1}, "desktop")
        uid = self.life.view("companion")["tasks"][0]["id"]
        self.tick(60)
        claimed, resume = threading.Event(), threading.Event()
        observed = []

        def synthetic_display(image, allowed, report, clicked):
            observed.append(allowed())
            claimed.set()
            resume.wait(5)
            observed.append(allowed())
            if observed[-1]:
                report(True)
                clicked()

        relay = tray._TrayAttention(self.host, None)
        with patch("tray._display", side_effect=synthetic_display):
            relay.refresh()
            try:
                self.assertTrue(claimed.wait(3))
                self.transition(uid, "done", role="phone")
            finally:
                resume.set()
                relay.worker.join(3)
        self.assertFalse(relay.worker.is_alive())
        self.assertEqual(observed, [True, False])
        self.assertFalse(relay.clicked.is_set())
        self.assertFalse(self.assistant.notified)
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assertFalse(self.inbox())

    def test_close_and_disable_during_claim_prevent_submission(self):
        self.settings(notifications=True)
        self.say()
        self.tick(10)
        ref = self.assistant.take_notice()["id"]
        self.settings(notifications=False)
        self.assertFalse(self.assistant.notice_allowed(ref))
        self.assistant.notice_result(ref, False)
        self.settings(notifications=True)
        self.tick(11)
        self.assertFalse(self.assistant.notice_allowed(ref))
        self.say()
        self.tick(10)
        second = self.assistant.take_notice()["id"]
        self.host.closing.set()
        self.assertFalse(self.assistant.notice_allowed(second))
        self.assertIsNone(self.assistant.take_notice())

    def test_seen_during_notification_claim_prevents_another_banner(self):
        self.settings(notifications=True)
        uid = self.say()
        self.tick(10)
        ref = self.assistant.take_notice()
        self.assertTrue(self.assistant.notice_allowed(ref["id"]))
        self.assistant.act("seen", ref)
        self.assertFalse(self.assistant.notice_allowed(ref["id"]))
        self.assistant.notice_result(ref["id"], False)
        self.assertEqual(self.task(uid)["attempts"], 1)
        self.assertIsNone(self.assistant.take_notice())

    def test_demo_and_test_banner_never_create_tasks_or_sound(self):
        self.settings(notifications=True)
        self.assistant.act("test_notice", {})
        with self.assertRaises(ValueError):
            self.assistant.act("test_notice", {})
        ref = self.assistant.take_notice()["id"]
        self.assertTrue(self.assistant.notice_allowed(ref))
        self.assistant.notice_result(ref, True)
        self.assertTrue(self.assistant.notice_allowed(ref))
        self.tick(36)
        self.assertFalse(self.assistant.notice_allowed(ref))
        self.assistant.act("test_notice", {})
        self.tick(12)
        self.assertIsNone(self.assistant.take_notice())
        self.assertFalse(self.life.view("desktop")["tasks"])
        self.assertFalse(self.inbox())
        self.host.sound.play.assert_not_called()
        self.host.demo = True
        with self.assertRaises(ValueError):
            self.assistant.act("test_notice", {})
        self.assertIsNone(self.assistant.take_notice())
        self.sample.assert_not_called()

    def test_stale_banner_not_submitted_but_local_item_survives(self):
        self.settings(notifications=True)
        uid = self.say()
        self.tick(10)
        self.tick(61)
        self.assertIsNone(self.assistant.take_notice())
        self.assertEqual([r["task"] for r in self.inbox()], [uid])
        self.assertEqual(self.task(uid)["attempts"], 0)

    def test_proactive_checkins_require_opt_in_and_are_limited(self):
        self.settings(context=True)
        self.tick()
        self.tick(900)
        self.assertFalse(self.inbox())
        self.settings(checkins=True)
        self.tick(1, kind="work")
        self.tick(2, kind="normal")
        self.tick(44)
        self.assertFalse(self.inbox())
        self.tick(1)
        first = self.inbox()[0]
        self.assertEqual(first["kind"], "chat")
        self.assertFalse(first["task"])
        self.assertIsNone(self.assistant.take_notice())
        self.assistant.act("seen", {"id": first["id"]})
        self.tick(4 * 3600 - 1)
        self.assertFalse(self.inbox())
        self.tick(1)
        second = self.inbox()[0]
        self.assertNotEqual(second["id"], first["id"])
        self.tick(4 * 3600)
        self.assertFalse(self.inbox())
        self.settings(context=False)
        self.assertFalse(self.assistant.options["checkins"])

    def test_return_suggestion_does_not_schedule_or_complete_unscheduled_task(self):
        self.settings(context=True, checkins=True)
        self.life.act("add", {"title": "整理演练资料", "minutes": 0}, "desktop")
        uid = self.life.view("desktop")["tasks"][0]["id"]
        self.tick(200, kind="normal", idle=360)
        self.tick(1, kind="normal", idle=8)
        self.tick(44)
        self.assertFalse(self.inbox())
        self.tick(1)
        self.assertEqual(len(self.inbox()), 1)
        item = self.inbox()[0]
        self.assertEqual((item["kind"], item["task"]), ("chat", uid))
        self.assistant.act("seen", {"id": item["id"]})
        self.assertIsNone(self.task(uid)["due"])
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assertEqual(self.task(uid)["state"], "pending")

    def test_successful_synthetic_audio_and_notice_count_one_delivery(self):
        self.settings(context=True, voice=True, notifications=True)
        uid = self.say()
        sound = self.host.sound
        sound.current.update(device_id="fake-speaker", reference=50, volume=3)
        sound.profiles[sound.profile] = sound.current.copy()
        self.tick(10)
        sound.play.assert_called_once()
        sound.cancel = None
        sound.state = "completed"
        self.tick(1)
        self.assertEqual(self.task(uid)["attempts"], 1)
        ref = self.assistant.take_notice()
        if ref:
            self.assistant.notice_result(ref["id"], True)
        self.assistant.act("seen", {"id": self.inbox()[0]["id"]})
        self.assertEqual(self.task(uid)["attempts"], 1)
        self.assertEqual(self.task(uid)["due"], self.now + 900)
        sound.adapter.play.assert_not_called()

    def test_inactive_session_privacy_and_disabled_suppress_system_delivery(self):
        self.settings(context=True, notifications=True)
        self.say()
        self.tick(10)
        self.unlocked = False
        self.assertIsNone(self.assistant.take_notice())
        self.assertFalse(self.host.tick())
        self.unlocked = True
        self.host.privacy = True
        self.sample.reset_mock()
        self.tick(20)
        self.assertIsNone(self.assistant.take_notice())
        self.host.privacy = False
        self.settings(enabled=False)
        self.tick(10)
        self.assertIsNone(self.assistant.take_notice())
        self.assertFalse(self.inbox())
        self.sample.assert_not_called()

    def test_synthetic_speaker_requires_safe_saved_route_and_stops_on_focus_change(self):
        self.settings(context=True, voice=True)
        uid = self.say()
        sound = self.host.sound
        sound.current.update(device_id="fake-speaker", reference=50, volume=3)
        sound.profiles[sound.profile] = sound.current.copy()
        self.tick(10)
        sound.play.assert_called_once()
        self.assertNotIn("核对样例", str(sound.play.call_args))
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.tick(1, kind="game")
        self.assertIsNone(sound.cancel)
        self.assertEqual(self.task(uid)["attempts"], 0)
        self.assertEqual(len(self.inbox()), 1)
        self.assertEqual(self.device["volume"], 50)
        sound.adapter.play.assert_not_called()

    def test_private_reminder_never_echoes_to_companion_history(self):
        self.say("十分钟后提醒我看蓝色纸条")
        self.life.act("chat", {"text":"今天第一件事是什么"}, "desktop")
        self.assertIn("蓝色纸条", self.life.view("desktop")["reply"])
        view = self.life.view("companion")
        self.assertNotIn("蓝色纸条", str(view))

    def test_night_boundary_rechecked_after_synthesis_and_during_audio(self):
        self.settings(context=True, voice=True)
        self.now = datetime(2027,3,1,22,59,49).timestamp()
        self.say()
        sound = self.host.sound
        sound.current.update(device_id="fake-speaker", reference=50, volume=3)
        sound.profiles[sound.profile] = sound.current.copy()
        self.tick(10)
        sound.play.assert_called_once()
        guards = sound.play.call_args.kwargs
        self.assertTrue(guards["ready"]())
        self.now += 2
        self.assertFalse(guards["ready"]())
        self.assertFalse(guards["time_allowed"]())
        self.tick()
        self.assertIsNone(sound.cancel)
        sound.adapter.play.assert_not_called()

    def test_muted_or_headphones_never_start_audio(self):
        self.settings(context=True, voice=True)
        sound = self.host.sound
        sound.current.update(device_id="fake-speaker", reference=50, volume=3)
        sound.profiles[sound.profile] = sound.current.copy()
        for muted, kind in ((True, "speaker"), (False, "headphones"), (False, "unknown")):
            with self.subTest(muted=muted, kind=kind):
                self.device.update(muted=muted, kind=kind)
                uid = self.say()
                self.tick(70)
                self.assertEqual([r["task"] for r in self.inbox()], [uid])
                sound.play.assert_not_called()
                self.transition(uid, "done")
        sound.adapter.play.assert_not_called()


if __name__ == "__main__":
    unittest.main()
