"""Small fixed HTTP API. The loopback desktop and TLS phone have separate trust boundaries."""
import ipaddress
import json
from hashlib import sha256
import re
import secrets
import socket
import socketserver
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from audio_adapter import WindowsAudio
from morning import Morning
from pairing import Denied, Pairing, equals
from playback import DemoAudio, PROFILES, Sound, require
from storage import Store, unlocked
from voice import Voice
from hub import Workspace

FILES = {
    **{"/"+k:(k,"text/javascript" if k.endswith(".js") else "text/css")
       for k in ("halo.js","writer.js","halo.css","life.js","life.css","senses.js","senses.css",
                 "platform.js","platform.css","speech.js","offline.js")},
    "/halo.png": ("halo.png", "image/png"),
    "/valley.svg": ("valley.svg", "image/svg+xml"),
    "/manifest.webmanifest": ("manifest.webmanifest","application/manifest+json"),
    "/": ("index.html", "text/html"),
    "/phone": ("phone.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
ROUTES = {
    **{("POST", "/v1/work/" + k):(k,"action data") for k in ("life","senses","platform","speech","writer","gpt","attention")},
    ("POST", "/v1/voice/preset"): ("preset", "name"),
    ("POST", "/v1/voice/preview"): ("preview", "delay"),
    ("POST", "/v1/audio/volume"): ("volume", "volume"),
    ("POST", "/v1/playback/stop"): ("stop", ""),
    **{("PUT", "/v1/audio/profiles/" + p): ("save", "") for p in PROFILES},
    ("POST", "/v1/audio/select"): ("select", "device_id alias profile"),
    ("POST", "/v1/audio/limit"): ("limit", "limit"),
    ("POST", "/v1/audio/default"): ("default", "profile"),
    ("POST", "/v1/events"): ("event", "kind"),
    ("POST", "/v1/morning/replay"): ("replay", ""),
    ("POST", "/v1/pair/start"): ("issue", ""),
    ("POST", "/v1/pair/approve"): ("approve", "check"),
    ("POST", "/v1/pair/revoke"): ("revoke", ""),
}
PHONE = {"preview", "stop", "volume", "save"}


class Host(Workspace):
    def __init__(self, folder, origin, *, demo=False, adapter=None, voice=None, active=unlocked):
        folder.mkdir(parents=True, exist_ok=True)
        self.lock, self.active = threading.RLock(), active
        self.closing = threading.Event()
        self.desktop, self.admin = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.epoch = secrets.token_hex(12)
        self.store = Store(folder / "settings.sqlite3")
        self.morning = Morning(folder / "morning.sqlite3")
        self.demo = demo
        self.sound = Sound(adapter or (DemoAudio() if demo else WindowsAudio()),
                           voice or Voice(), self.store, self.morning, self.lock, demo)
        self.pair = Pairing(origin)
        self.seen = {}
        self.setup(folder)

    def stop(self, *, cancel_writer=True):
        # The tray can signal audio immediately, even during a concurrent device scan.
        if cancel := self.sound.cancel:
            cancel.set()
        with self.lock:
            self.epoch = secrets.token_hex(12)
            self.listen_ticket = None
            self.cloud.voice_until=0
            self.cloud.monitor_seen=0
            self.cloud.interrupted_local=None
            self.cloud.stop()
            self.attention.silence()
            self.sound.stop()
            if cancel_writer:
                self.writer.stop()

    def revoke(self):
        with self.lock:
            self.stop()
            self.pair.clear()
            self.platform.invalidate()
            self.writer.stop(clear=True)
            self.cloud.stop(clear=True)
            self.cloud.budget.invalidate()
            self.attention.revoke()
            self.life.invalidate()

    def tick(self):
        with self.lock:
            if self.pair.expire() and (self.sound.source == "phone" or self.listen_ticket):
                self.stop(cancel_writer=False)
            if not self.active():
                self.revoke()
                return False
            self.routine()
            return not self.closing.is_set()

    def snapshot(self, role):
        devices = self.sound.adapter.devices()
        view = dict(audio=self.sound.view(devices), demo=self.demo, epoch=self.epoch)
        self.enrich(role, view)
        if self.guest or self.privacy:
            view["audio"].update(ready=False, reason="隐私或访客模式已暂停外放。")
        if role == "desktop":
            view.update(presets=list(getattr(self.sound.voice,"presets",{})), morning=self.morning.snapshot(), pairing=self.pair.info(),
                        devices=devices, profiles=self.sound.profiles.copy(),
                        device_id=self.sound.current["device_id"])
            if not self.privacy and not self.guest and hasattr(self,"private_link"):
                view["pairing"].update(self.private_link.details)
            if self.privacy or self.guest:
                view["pairing"].update(enabled=False, reason="隐私或访客模式已暂停配对。")
        return view

    def handle(self, local, method, path, token, body=None, rid="", epoch=""):
        with self.lock:
            if local and method == "POST" and path == "/v1/host/stop" and equals(self.admin, token):
                self.revoke()
                self.closing.set()
                return {"stopping": True}
            if not self.tick():
                raise Denied("电脑已锁定或主机正在退出。请在电脑端核对。", 423)
            if method == "POST" and path == "/v1/pair":
                require(set(body) == {"code"} and type(body["code"]) is str)
                return {"token": self.pair.claim(body["code"])}
            if local and equals(self.desktop, token):
                role = "desktop"
            elif equals(self.pair.token, token):
                if not self.pair.approved:
                    if method == "GET" and path == "/v1/state":
                        return {"pending": True, "check": self.pair.check}
                    raise Denied("请等待电脑端确认。")
                role = "phone"
            else:
                raise Denied(status=401)
            if method == "GET" and path == "/v1/state":
                return self.snapshot(role)
            if method == "GET" and path == "/v1/devices" and role == "desktop":
                return {"devices": self.sound.adapter.devices()}
            action, fields = ROUTES.get((method, path), ("blocked", ""))
            if action == "blocked" or (role == "phone" and action not in PHONE and
                                       not (self.pair.companion and action in ("life","speech"))):
                self.store.audit(role, "blocked", "denied")
                raise Denied("此动作不在本次授权范围内。")
            require(re.fullmatch(r"[a-zA-Z0-9_.:-]{8,100}", rid), "缺少有效重试编号。")
            keys = set(fields.split())
            if action == "approve" and "companion" in body:
                require(type(body["companion"]) is bool)
                keys.add("companion")
            if action in ("event", "replay") and "speak" in body:
                require(type(body["speak"]) is bool)
                keys.add("speak")
            require(keys == set(body))
            key = (token, rid)
            fingerprint = sha256(json.dumps([path,body],sort_keys=True).encode()).digest()
            if key in self.seen:
                require(self.seen[key] == fingerprint, "同一操作编号不可更换参数。")
                return self.snapshot(role)
            if action in ("preview", "preset", "event", "replay", "volume", "save", "limit", "default",
                          "life","senses","platform","speech","writer","gpt","attention"):
                require(equals(self.epoch, epoch), "电脑端状态已变化，请核实后重试。")
            result = None
            try:
                if action in ("life","senses","platform","speech","writer","gpt","attention"):
                    result = self.module(action,body,role,token) or {}
                else:
                    self.check_audio_policy(action)
                    self._apply(role, action, path, body, rid)
            except ValueError:
                self.store.audit(role, action, "rejected")
                raise
            self.seen[key] = fingerprint
            if len(self.seen) > 10000:
                self.seen.pop(next(iter(self.seen)))
            self.store.audit(role, action, "accepted")
            view = self.snapshot(role)
            if result is not None:
                view["result"] = result
            return view

    def _apply(self, role, action, path, b, rid):
        if action == "stop":
            self.stop(cancel_writer=role=="desktop")
        elif action == "preset":
            self.sound.preset(b["name"])
            self.epoch = secrets.token_hex(12)
        elif action == "preview":
            self.sound.play(b["delay"], role)
        elif action in {"volume", "limit"}:
            self.sound.set_level(action, b[action])
            if self.sound.current["volume"] == 0:
                self.stop(cancel_writer=False)
        elif action == "select":
            self.sound.select(**b)
            self.epoch = secrets.token_hex(12)
        elif action == "save":
            self.sound.save(path.rsplit("/", 1)[1])
        elif action == "default":
            self.sound.set_default(b["profile"])
        elif action in {"event", "replay"}:
            if action == "event":
                require(type(b["kind"]) is str)
                result = self.morning.event(b["kind"], rid)
            else:
                result = self.morning.replay()
            self.sound.broadcast(result, b.get("speak", False) and not (
                self.privacy or self.guest or self.listen_ticket or self.transcribing))
        elif action == "issue":
            self.pair.issue()
        elif action == "approve":
            require(type(b["check"]) is str)
            self.pair.approve(b["check"],b.get("companion",False))
        elif action == "revoke":
            self.revoke()
        else:
            raise Denied()


class Request(BaseHTTPRequestHandler):
    server_version = "Halo"
    sys_version = ""

    def log_message(self, *args):
        pass  # No request data, pairing codes, addresses or secrets in logs.

    def reply(self, code, obj, mime="application/json"):
        raw = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        mic = "()" if "HaloTextIOS/1" in self.headers.get("User-Agent","") else "(self)"
        self.send_header("Permissions-Policy", "microphone="+mic+", camera=(), geolocation=()")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; object-src 'none'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(raw)

    def handle_api(self):
        srv = self.server
        if self.headers.get_all("Host") != [srv.authority]:
            raise Denied("地址不匹配。")
        if self.headers.get("Origin", srv.origin) != srv.origin:
            raise Denied("只接受同源请求。")
        if self.command == "GET":
            if self.path in FILES:
                if not srv.local and self.path == "/":
                    raise Denied("手机请打开 /phone。")
                name, mime = FILES[self.path]
                return self.reply(200, (Path(__file__).parent / "web" / name).read_bytes(), mime)
            if self.path == "/v1/health":
                return self.reply(200, {"service": "Halo", "version": "0.6", "ok": True})
            body = None
        else:
            if self.command=="POST" and self.path=="/v1/speech/overlap":
                auth=self.headers.get("Authorization","")
                if (not srv.local or self.headers.get("Origin")!=srv.origin or "Transfer-Encoding" in self.headers
                        or self.headers.get_content_type()!="application/octet-stream" or not auth.startswith("Bearer ")
                        or self.headers.get("Content-Length")!="1920" or not equals(auth[7:],srv.host.desktop)):
                    raise Denied()
                return self.reply(200,srv.host.cloud.overlap(auth[7:],self.headers.get("X-Control-Epoch",""),
                                  self.headers.get("X-Voice-Job",""),self.rfile.read(1920)))
            if self.command == "POST" and self.path in ("/v1/speech/pcm", "/v1/speech/realtime"):
                if (self.headers.get("Origin") != srv.origin or "Transfer-Encoding" in self.headers
                        or self.headers.get_content_type() != "application/octet-stream"):
                    raise Denied("本次输入未授权。")
                length = int(self.headers.get("Content-Length","0"))
                require(6400 <= length <= 320000 and length % 2 == 0)
                auth = self.headers.get("Authorization","")
                require(auth.startswith("Bearer "))
                payload = self.rfile.read(length)
                require(len(payload) == length)
                if self.path == "/v1/speech/realtime":
                    if not srv.local:
                        raise Denied("仅限电脑前台。")
                    return self.reply(200, srv.host.cloud.submit(
                        auth[7:], self.headers.get("X-Voice-Ticket", ""),
                        self.headers.get("X-Control-Epoch", ""), payload))
                return self.reply(200,srv.host.recognize(auth[7:],self.headers.get("X-Voice-Ticket",""),payload))
            if (self.headers.get("Origin") != srv.origin or "Transfer-Encoding" in self.headers
                    or self.headers.get_content_type() != "application/json"):
                raise Denied("请从本机控制台或已配对网页发起。")
            length = int(self.headers.get("Content-Length", "0"))
            # A UTF-8 message and three escaped Q/A pairs may exceed the general body limit.
            dialogue = srv.local and self.command == "POST" and self.path in ("/v1/work/writer", "/v1/work/gpt")
            require(0 < length <= (65536 if dialogue else 16384))
            body = json.loads(self.rfile.read(length))
            require(type(body) is dict)
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        return self.reply(200, srv.host.handle(
            srv.local, self.command, self.path, token, body,
            self.headers.get("X-Request-ID", ""), self.headers.get("X-Control-Epoch", "")))

    def do_GET(self):
        try:
            self.handle_api()
        except Denied as exc:
            self.reply(exc.status, {"error": str(exc)})
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            self.reply(400, {"error": "无法解析请求。"})
        except ValueError as exc:
            msg = str(exc)
            self.reply(400, {"error": msg if not msg.isascii() and len(msg) < 120 else "请求参数无效。"})
        except (ConnectionError, TimeoutError):
            return
        except Exception:
            self.reply(500, {"error": "主机状态异常。请检查存储和本机设备，不会自动重试。"})
    do_POST = do_PUT = do_GET


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    request_queue_size = 16

    def __init__(self, ip="127.0.0.1", port=8865, tls=None, subnet=None):
        self.local = ip == "127.0.0.1" and tls is None
        if not self.local and not (tls and subnet):
            raise ValueError("局域网必须使用 HTTPS 和明确的子网。")
        self.tls, self.network = tls, ipaddress.ip_network(subnet or "127.0.0.1/32")
        self.capacity = threading.BoundedSemaphore(24)
        super().__init__((ip, port), Request)
        self.authority = ip + ":" + str(self.server_port)
        self.origin = ("http://" if self.local else "https://") + self.authority

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def verify_request(self, request, client_address):
        return ipaddress.ip_address(client_address[0]) in self.network and self.capacity.acquire(False)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(6)
            if self.tls:
                request = self.tls.wrap_socket(request, server_side=True)
            super().process_request_thread(request, client_address)
        except (ssl.SSLError, OSError):
            request.close()
        finally:
            self.capacity.release()

    def handle_error(self, request, client_address):
        pass

    def start(self, host):
        self.host = host
        threading.Thread(target=self.serve_forever, args=(.1,), daemon=True).start()

    def end(self):
        self.shutdown()
        self.server_close()
