"""M0/M1 acceptance at the host boundary. Only a simulated render device is constructed."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import socket
import sqlite3
import ssl
import tempfile
import threading
import unittest
from uuid import uuid4

from host import Host, Server
from house import copy_state
import lan
from pairing import Denied


class LocalVoice:
    phrase, name = "sample text", "offline fixture"
    clips = {"morning": b"sample A", "preview": b"sample B"}


class FakeSink:
    def __init__(self):
        self.dev = dict(id="speaker1", name="Mock", kind="speaker", default=True, volume=53, muted=False)
        self.online, self.ack = True, True
        self.frames = []
        self.gate = threading.Event()
        self.gate.set()

    def devices(self):
        return [self.dev.copy()] if self.online else []

    def play(self, device_id, wav, ref, gain, stop, started):
        self.frames.append((device_id, wav, ref, gain()))
        if self.ack:
            started()
        while not stop.is_set():
            if self.gate.wait(.01):
                return "completed"
            gain()
        return "stopped"


class HostTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="test-morning-api-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.sink = FakeSink()
        self.online = True
        self.boot()
        self.addCleanup(self.shutdown)

    def boot(self):
        self.host = Host(self.folder, "http://127.0.0.1:8765", adapter=self.sink, voice=LocalVoice(),
                         active=lambda: self.online)
        self.pc = self.host.desktop

    def shutdown(self):
        self.host.revoke()
        self.finish()

    def finish(self):
        if self.host.sound.worker:
            self.host.sound.worker.join(2)
            self.assertFalse(self.host.sound.worker.is_alive())

    def call(self, path, data=None, token=None, rid=None, method="POST", epoch=None):
        return self.host.handle(token is None, method, "/v1/" + path, token or self.pc,
                                {} if data is None else data, rid or uuid4().hex,
                                self.host.epoch if epoch is None else epoch)

    def state(self, token=None):
        return self.call("state", method="GET", token=token)

    def select(self, profile="open"):
        return self.call("audio/select", dict(profile=profile, device_id=self.sink.dev["id"], alias="机主自取名"))

    def pair(self):
        code = self.call("pair/start")["pairing"]["code"]
        t = self.call("pair", {"code": code}, token="anonymous")["token"]
        self.assertRaises(Denied, self.call, "pair", {"code": code}, "anonymous")
        self.assertRaises(Denied, self.call, "voice/preview", {"delay": 0}, t)
        challenge = self.state(t)
        self.assertEqual(set(challenge), {"pending", "check"})
        self.call("pair/approve", {"check": challenge["check"]})
        return t

    def audition(self):
        self.select()
        self.call("voice/preview", {"delay": 0})
        self.finish()
        self.call("audio/profiles/open", method="PUT")
        self.call("audio/default", {"profile": "open"})

    def test_A01_pair_play_twice_save_restart_and_restore(self):
        self.assertFalse(self.state()["audio"]["ready"])
        self.assertEqual(self.select()["audio"]["volume"], 3)
        t = self.pair()
        self.assertEqual(set(self.state(t)), {"audio", "epoch", "demo"})
        self.call("audio/volume", {"volume": 6}, t)
        self.assertRaises(ValueError, self.call, "audio/profiles/open", {}, t, None, "PUT")
        for _ in range(2):
            same = uuid4().hex
            self.call("voice/preview", {"delay": 0}, t, same)
            self.finish()
            self.call("voice/preview", {"delay": 0}, t, same)
            self.assertEqual(self.state(t)["audio"]["playback"]["state"], "completed")
        self.assertEqual(self.sink.frames, [("speaker1", b"sample B", 53, 6)] * 2)
        self.call("audio/profiles/open", token=t, method="PUT")
        self.call("audio/default", {"profile": "open"})
        old = self.state()["profiles"]
        self.assertTrue(old["open"]["calibrated_at"])
        self.shutdown()
        self.boot()
        self.assertEqual(self.state()["profiles"], old)
        self.assertEqual(self.state()["audio"]["default_profile"], "open")
        self.assertEqual(self.state()["audio"]["volume"], 6)
        self.assertEqual(self.state()["audio"]["playback"]["state"], "idle")
        self.assertEqual(len(self.sink.frames), 2)
        self.assertRaises(Denied, self.state, t)
        copy_state(self.folder, self.folder / "copy")
        self.assertRaises(FileExistsError, copy_state, self.folder, self.folder / "copy")
        self.assertEqual(Host(self.folder / "copy", "http://localhost", adapter=self.sink,
                              voice=LocalVoice(), active=lambda: True).snapshot("desktop")["profiles"], old)

    def test_A01_queue_stop_late_request_and_no_receipt(self):
        self.select()
        first_epoch = self.host.epoch
        self.call("voice/preview", {"delay": 1})
        self.assertEqual(self.state()["audio"]["playback"]["state"], "queued")
        self.call("playback/stop")
        self.finish()
        self.assertRaises(ValueError, self.call, "voice/preview", {"delay": 0}, epoch=first_epoch)
        self.assertEqual(self.sink.frames, [])
        self.sink.ack = False
        self.call("voice/preview", {"delay": 0})
        self.finish()
        self.assertEqual(self.state()["audio"]["playback"]["state"], "failed")

    def test_A01_gain_during_preview_but_frozen_during_morning(self):
        self.audition()
        t = self.pair()
        self.sink.gate.clear()
        self.call("events", {"kind": "alarm"})
        self.call("events", {"kind": "activity", "speak": True})
        self.assertRaises(ValueError, self.call, "audio/volume", {"volume": 20}, t)
        self.assertRaises(ValueError, self.call, "audio/profiles/open", {}, t, None, "PUT")
        self.call("playback/stop", token=t)
        self.finish()
        self.assertEqual(self.state()["morning"]["outcome"], "stopped")
        self.assertEqual(self.state()["audio"]["volume"], 3)

    def test_A02_disconnect_mute_headphones_voice_and_level_block(self):
        self.audition()
        original = self.sink.dev.copy()
        for delta in ({"kind": "headphones"}, {"kind": "unknown"}, {"default": False},
                      {"id": "headset"}, {"muted": True}, {"volume": 63}, {"volume": 0}):
            with self.subTest(delta=delta):
                self.sink.dev = dict(original, **delta)
                self.assertFalse(self.state()["audio"]["ready"])
                self.assertRaises(ValueError, self.call, "voice/preview", {"delay": 0})
                self.assertEqual(self.sink.dev, dict(original, **delta))
        self.sink.online = False
        self.assertRaises(ValueError, self.call, "voice/preview", {"delay": 0})
        self.sink.online = True
        self.sink.dev = dict(original, volume=61)
        self.call("audio/profiles/open", method="PUT")
        self.assertEqual(self.state()["audio"]["reference"], 53)
        self.sink.dev["volume"] = 69
        self.assertRaises(ValueError, self.call, "audio/profiles/open", {}, None, None, "PUT")
        self.sink.dev = original
        self.host.sound.voice.name = "changed"
        self.assertFalse(self.state()["audio"]["ready"])
        self.assertEqual(self.select()["audio"]["volume"], 3)
        self.assertFalse(self.state()["audio"]["saved"])
        self.assertEqual(len(self.sink.frames), 1)

    def test_A01_four_independent_profiles_and_changed_device(self):
        for i, profile in enumerate(("open", "closed", "night", "desk"), 4):
            self.assertEqual(self.select(profile)["audio"]["volume"], 3)
            self.call("audio/volume", {"volume": i})
            self.call("voice/preview", {"delay": 0})
            self.finish()
            self.call("audio/profiles/" + profile, method="PUT")
        self.shutdown()
        self.boot()
        for i, profile in enumerate(("open", "closed", "night", "desk"), 4):
            self.assertEqual(self.select(profile)["audio"]["volume"], i)
        self.sink.dev["id"] = "another_speaker"
        state = self.select("open")
        self.assertFalse(state["audio"]["saved"])
        self.assertEqual(state["audio"]["volume"], 3)

    def test_without_voice_only_text(self):
        self.host.sound.voice.clips = {}
        self.assertFalse(self.select()["audio"]["ready"])
        self.assertRaises(ValueError, self.call, "voice/preview", {"delay": 0})
        state = self.call("events", {"speak": True, "kind": "awake"})
        self.assertEqual(state["morning"]["outcome"], "text_only")
        self.assertFalse(self.sink.frames)

    def test_A02_queued_route_change_or_lock_never_retries(self):
        self.select()
        self.call("voice/preview", {"delay": 1})
        self.sink.dev["muted"] = True
        self.finish()
        self.sink.dev["muted"] = False
        self.assertEqual(self.state()["audio"]["playback"]["state"], "failed")
        t = self.pair()
        self.call("voice/preview", {"delay": 1})
        self.online = False
        self.host.tick()
        self.finish()
        self.online = True
        self.assertEqual(self.sink.frames, [])
        self.assertRaises(Denied, self.state, t)

    def test_A06_text_fallback_explicit_replay_and_restart(self):
        self.call("events", {"kind": "awake", "speak": True})
        self.assertEqual(self.state()["morning"]["outcome"], "text_only")
        self.assertFalse(self.sink.frames)
        self.audition()
        key = uuid4().hex
        self.call("morning/replay", {"speak": True}, rid=key)
        self.finish()
        self.call("morning/replay", {"speak": True}, rid=key)
        self.shutdown()
        self.boot()
        for kind in ("awake", "late_sync", "nap", "midnight"):
            self.call("events", {"kind": kind, "speak": True})
        self.assertEqual(self.state()["morning"]["outcome"], "completed")
        self.assertEqual([f[1] for f in self.sink.frames], [b"sample B", b"sample A"])

    def test_permissions_audit_revoke_and_expiry(self):
        self.select()
        t = self.pair()
        for action in ("audio/default", "audio/select", "events", "pair/approve", "audio/limit",
                       "tasks", "host/stop", "shell", "delete", "purchase", "send", "publish"):
            self.assertRaises(Denied, self.call, action, {"sensitive": "never log me"}, t)
        for gain in (-1, 21, 100, True, 4.5, "4"):
            self.assertRaises(ValueError, self.call, "audio/volume", {"volume": gain}, t)
        self.assertRaises(ValueError, self.call, "voice/preview", {"delay": 10}, t)
        self.call("pair/revoke")
        self.assertRaises(Denied, self.state, t)
        p = self.host.pair
        now = [500]
        p.clock = lambda: now[0]
        p.issue()
        code = p.code
        now[0] += 121
        self.assertRaises(Denied, p.claim, code)
        p.issue()
        for _ in range(5):
            self.assertRaises(Denied, p.claim, "invalid")
        self.assertFalse(p.code)
        t = self.pair()
        now[0] += 1201
        self.assertRaises(Denied, self.state, t)
        with closing(sqlite3.connect(self.host.store.path)) as db:
            log = str(db.execute("SELECT * FROM audit").fetchall())
        for text in (t, "机主自取名", "never log me", "speaker1", self.host.desktop):
            self.assertNotIn(text, log)

    def test_winui_private_link_consent_scope_and_revoke(self):
        from tray import PrivateLink
        from unittest.mock import patch
        closed = threading.Event()

        class Listener:
            server_port = 8865

            def __init__(self, ip=None, port=None, **opts):
                self.bind = (ip, port, opts.get("subnet"))

            def start(self, host):
                self.host = host

            def end(self):
                closed.set()

        h = self.host
        h.private_link = link = PrivateLink(h, Listener(), self.folder)
        self.addCleanup(link.close)
        ip, subnet = "192.168.50.5", "192.168.50.0/24"
        def run(action, **data):
            return h.handle(True, "POST", "/v1/work/attention", h.desktop,
                            dict(action="lan_"+action,data=data), uuid4().hex, h.epoch)
        with patch.object(lan, "addresses", return_value=[(ip, subnet)]), \
                patch.object(lan, "prepare", return_value=(object(), "root.cer", "digest")) as prepare, \
                patch.object(lan, "qr", return_value="code"):
            self.assertEqual(run("list")["result"]["options"], [dict(ip=ip, subnet=subnet)])
            for bad in (dict(ip=ip, subnet=subnet, confirmed=False),
                        dict(ip=ip, subnet="192.168.0.0/16", confirmed=True)):
                with self.assertRaises(ValueError):
                    run("enable", **bad)
            prepare.assert_not_called()
            info = run("enable", ip=ip, subnet=subnet, confirmed=True)["pairing"]
            self.assertEqual(link.listener.bind, (ip, 9865, subnet))
            self.assertEqual(info["digest"], "digest")
            self.assertEqual(info["url"], "https://"+ip+":9865/phone")
            self.assertNotIn("pairing", h.snapshot("phone"))
            self.assertNotIn("digest", run("disable")["pairing"])
            self.assertTrue(closed.wait(1))
            self.assertFalse(h.pair.approved)

    def test_https_phone_api_loopback_rejects_desktop_and_wrong_origin(self):
        # Only loopback sockets. Validate the simulated private address against the real TLS leaf.
        name = "192.168.31.60"
        ctx, public, _ = lan.prepare(self.folder / "test-tls", name)
        srv = Server(port=0, tls=ctx, subnet="127.0.0.1/32")
        srv.start(self.host)
        self.addCleanup(srv.end)
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.load_verify_locations(cadata=public.read_bytes())

        def tls_req(path, *, token="", body=None, origin=None):
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=3)
            with socket.create_connection(srv.server_address, timeout=3) as raw:
                conn.sock = client.wrap_socket(raw, server_hostname=name)
                with closing(conn):
                    conn.request("GET" if body is None else "POST", path,
                                 None if body is None else json.dumps(body), {
                                     "Authorization": "Bearer " + token,
                                     "Content-Type": "application/json", "Origin": origin or srv.origin,
                                     "X-Request-ID": uuid4().hex, "X-Control-Epoch": self.host.epoch})
                    response = conn.getresponse()
                    return response.status, response.read()
        self.assertEqual(tls_req("/phone")[0], 200)
        self.assertEqual(tls_req("/")[0], 403)
        self.assertEqual(tls_req("/v1/state", token=self.pc)[0], 401)
        self.assertEqual(tls_req("/v1/state", origin="https://other.invalid")[0], 403)
        code = self.call("pair/start")["pairing"]["code"]
        token = json.loads(tls_req("/v1/pair", body={"code": code})[1])["token"]
        check = json.loads(tls_req("/v1/state", token=token)[1])["check"]
        self.call("pair/approve", {"check": check})
        self.assertNotIn("morning", json.loads(tls_req("/v1/state", token=token)[1]))
        self.assertEqual(tls_req("/v1/events", token=token, body={"kind": "awake"})[0], 403)
