"""Synthetic PCM, local protocol fixtures and fake TLS only. No network or keys."""
import base64
import io
import json
import socket
import ssl
import struct
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

import gpt_realtime as g

try:
    import websocket as ws_client
except ImportError:
    ws_client = None


KEY = "offline-placeholder-only"
PCM = b"\0\0" * 3200
ANSWER = "本轮演练。"
CHUNK = b"\x00\x01" * 240
USAGE = {
    "total_tokens": 253, "input_tokens": 132, "output_tokens": 121,
    "input_token_details": {"audio_tokens": 13, "text_tokens": 119, "cached_tokens": 64},
    "output_token_details": {"audio_tokens": 91, "text_tokens": 30},
}


def fixture():
    effective = g._session() | {"model": g.MODEL}

    def part(kind, **fields):
        return {"type": "response." + kind, "response_id": "r1", **fields}

    return [
        {"type": "session.created"},
        {"type": "session.updated", "session": effective},
        {"type": "conversation.item.added"},
        {"type": "input_audio_buffer.committed"},
        {"type": "conversation.item.done"},
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "rate_limits.updated"},
        part("output_item.added"),
        part("content_part.added"),
        part("output_audio_transcript.delta", delta=ANSWER[:2]),
        part("output_audio.delta", delta=base64.b64encode(CHUNK).decode()),
        part("output_audio_transcript.delta", delta=ANSWER[2:]),
        part("output_audio.delta", delta=base64.b64encode(CHUNK).decode()),
        part("output_audio.done"),
        part("output_audio_transcript.done", transcript=ANSWER),
        part("content_part.done"),
        part("output_item.done"),
        {"type": "response.done", "response": {"id": "r1", "status": "completed", "usage": USAGE}},
    ]


class Script:
    connected = True
    status = 101

    def __init__(self):
        self.events = fixture()
        self.sent = []
        self.order = []
        self.connections = []

    def connect(self, url, **opts):
        self.connections.append((url, opts))

    def getstatus(self):
        return self.status

    def send(self, payload):
        obj = json.loads(payload)
        self.order.append("send " + obj["type"])
        self.sent.append(obj)

    def recv(self):
        obj = self.events.pop(0)
        self.order.append("recv " + obj["type"])
        return json.dumps(obj)


class RealtimeTests(unittest.TestCase):
    def setUp(self):
        self.ws = Script()
        self.transport = Mock()
        self.cancel = threading.Event()
        self.turn = g.RealtimeTurn(self.cancel)
        self.audio = []
        self.text = []
        self.module = Mock()
        self.module.isEnabledForTrace.return_value = False
        self.module.WebSocket.return_value = self.ws
        # Even if the connection path changes, the tests never resolve or dial.
        self.enterContext(patch.dict(sys.modules, {"websocket": self.module}))
        self.lookup = self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("No DNS")))
        self.socket = self.enterContext(patch("socket.socket", side_effect=AssertionError("No socket")))

        def fake_tls():
            self.turn._track(self.transport)
            return self.transport

        self.tls = self.enterContext(patch.object(self.turn, "_secure_socket", side_effect=fake_tls))

    def execute(self, pcm=PCM, context=None):
        return self.turn.run(KEY, pcm, self.audio.append, on_text=self.text.append, context=context)

    def cancel_midstream(self):
        recv = self.ws.recv
        def interrupt():
            if self.ws.events[0]["type"] == "response.output_audio.delta":
                self.turn.interrupt()
            return recv()
        self.ws.recv = interrupt
        self.ws.events[-1]["response"]["status"] = "cancelled"

    def test_interrupt_once_and_reconcile_usage_even_with_late_audio(self):
        self.cancel_midstream()
        result = self.execute()
        self.assertTrue(result["interrupted"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["cost_micros"], g._meter(USAGE)[1])
        self.assertFalse(self.audio)
        self.assertEqual([e for e in self.ws.sent if e["type"] == "response.cancel"],
                         [{"type": "response.cancel", "response_id": "r1"}])

    def test_realtime_full_checks_session_and_meter(self):
        self.turn.model="gpt-realtime-2.1"
        self.ws.events[1]["session"]["model"]=self.turn.model
        result=self.execute()
        self.assertEqual(result["cost_micros"],13*32+119*4+91*64+30*24)
        self.assertEqual(self.ws.connections[0][0],"wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1")

    def test_no_silent_voice_model_substitution(self):
        self.turn.model="gpt-realtime-2.1"
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertFalse(self.audio)
        self.assertFalse(any(m["type"]=="input_audio_buffer.append" for m in self.ws.sent))

    def test_interrupt_does_not_make_absent_receipt_free(self):
        self.cancel_midstream()
        del self.ws.events[-1]["response"]["usage"]
        with self.assertRaises(g.RealtimeError):
            self.execute()

    def test_voice_proposal_checks_the_finished_call_and_text_only_output_usage(self):
        self.coaching_call(False)

    def test_automatic_scope_survives_realtime_function_events(self):
        self.coaching_call(True)

    def coaching_call(self,automatic):
        self.turn.propose=True
        self.turn.automatic=automatic
        self.ws.events=fixture()[:6]
        self.ws.events[1]["session"]=g._session(True,automatic)|{"model":g.MODEL}
        fields=dict(title="画完海报",until="today",minutes="30",reply="我会找合适的时机问问进展。")
        if automatic:fields["action_scope"]="direct"
        args=json.dumps(fields)
        base=dict(response_id="r1",item_id="fc1",call_id="c1")
        self.ws.events.extend([
            dict(type="response.function_call_arguments.delta",delta=args,**base),
            dict(type="response.function_call_arguments.done",arguments=args,**base),
            dict(type="response.done",response=dict(id="r1",status="completed",
                 usage=USAGE|dict(output_token_details=dict(audio_tokens=0,text_tokens=121)),
                 output=[dict(type="function_call",name="start_coaching",status="completed",
                              id="fc1",call_id="c1",arguments=args)]))])
        result=self.execute()
        self.assertEqual(result["tool"]["name"],"start_coaching")
        self.assertEqual(result["tool"]["args"],fields)
        self.assertGreater(result["cost_micros"],0)
        self.assertFalse(self.audio)

    def test_single_manual_response_history_and_usage(self):
        self.ws.events.insert(1, {"type": "conversation.created"})
        self.ws.events.insert(5, {"type": "conversation.item.created"})
        result = self.execute(context=["丢弃", "甲" * 300, "乙"])
        self.assertEqual(result["text"], ANSWER)
        self.assertEqual(result["audio_ms"], 20)
        self.assertEqual(result["usage"]["input_tokens"], 132)
        self.assertEqual(result["cost_micros"], 2094)
        self.assertEqual(self.audio, [CHUNK, CHUNK])
        self.assertEqual(self.text, [ANSWER[:2], ANSWER[2:]])
        self.transport.close.assert_called_once()
        self.assertEqual(len(self.ws.connections), 1)
        url, opts = self.ws.connections[0]
        self.assertEqual(url, "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1-mini")
        self.assertEqual(opts["header"], {"Authorization": "Bearer " + KEY})
        self.assertEqual(opts["redirect_limit"], 0)
        self.assertEqual(opts["http_no_proxy"], ["api.openai.com"])
        self.assertIs(opts["socket"], self.transport)
        self.assertTrue(opts["suppress_origin"])
        self.assertNotIn(KEY, json.dumps(self.ws.sent))
        self.assertEqual([m["type"] for m in self.ws.sent], [
            "session.update", "conversation.item.create", "conversation.item.create",
            "input_audio_buffer.append", "input_audio_buffer.commit", "response.create",
        ])
        order = self.ws.order
        self.assertLess(order.index("recv session.updated"), order.index("send conversation.item.create"))
        self.assertLess(order.index("recv input_audio_buffer.committed"), order.index("send response.create"))
        settings = self.ws.sent[0]["session"]
        self.assertEqual(settings["output_modalities"], ["audio"])
        self.assertEqual(settings["audio"]["input"], {
            "turn_detection": None, "transcription": None, "format": {"type": "audio/pcm", "rate": 24000},
        })
        self.assertEqual(settings["audio"]["output"]["voice"], "marin")
        self.assertEqual(settings["max_output_tokens"], 512)
        self.assertEqual(settings["truncation"]["token_limits"]["post_instructions"], 3000)
        self.assertEqual(settings["tools"], [])
        self.assertEqual(settings["tool_choice"], "none")
        self.assertEqual(self.ws.sent[-1]["response"]["max_output_tokens"], 512)
        for sent, expected in zip(self.ws.sent[1:3], ("甲" * 240, "乙")):
            self.assertEqual(sent["item"], {"type": "message", "role": "assistant",
                                           "content": [{"type": "output_text", "text": expected}]})
        self.assertEqual(base64.b64decode(self.ws.sent[3]["audio"]), bytes(9600))
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertEqual(len(self.ws.connections), 1)

    def test_tls_verification_single_address_and_no_retry(self):
        self.lookup.side_effect = None
        self.lookup.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.2", 443)),
        ]
        self.socket.side_effect = None
        raw = self.socket.return_value
        with patch("ssl.SSLContext") as factory:
            ctx = factory.return_value
            ctx.wrap_socket.return_value = self.transport
            self.transport.do_handshake.side_effect = ssl.SSLError(KEY)
            self.tls.side_effect = lambda: g.RealtimeTurn._secure_socket(self.turn)
            with self.assertRaises(g.RealtimeError) as err:
                self.execute()
            self.assertNotIn(KEY, str(err.exception))
            factory.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
            self.assertIs(ctx.check_hostname, True)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertGreaterEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
            ctx.load_default_certs.assert_called_once_with(ssl.Purpose.SERVER_AUTH)
            ctx.wrap_socket.assert_called_once_with(raw, server_hostname="api.openai.com",
                                                    do_handshake_on_connect=False)
            self.lookup.assert_called_once_with("api.openai.com", 443, type=socket.SOCK_STREAM)
            raw.connect.assert_called_once_with(("192.0.2.1", 443))
            self.transport.close.assert_called_once()
            self.assertFalse(self.ws.connections)

    @unittest.skipUnless(ws_client, "optional websocket-client unavailable")
    def test_real_websocket_codec_against_in_memory_handshake_and_frames(self):
        # Use the RFC 6455 example challenge and response. No socket is opened.
        sys.modules["websocket"] = ws_client
        self.enterContext(patch.object(ws_client._handshake, "_create_sec_websocket_key",
                                       return_value="dGhlIHNhbXBsZSBub25jZQ=="))
        frames = []
        for event in fixture():
            frame = ws_client.ABNF.create_frame(json.dumps(event), ws_client.ABNF.OPCODE_TEXT)
            frame.mask_value = 0
            frames.append(frame.format())
        incoming = io.BytesIO(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n" + b"".join(frames)
        )
        self.transport.gettimeout.return_value = 8
        self.transport.recv.side_effect = incoming.read
        self.transport.send.side_effect = len
        self.assertEqual(self.execute()["text"], ANSWER)
        header = self.transport.send.call_args_list[0].args[0]
        self.assertTrue(header.startswith(b"GET /v1/realtime?model=gpt-realtime-2.1-mini HTTP/1.1\r\n"))
        self.assertIn(b"Host: api.openai.com\r\n", header)
        self.assertIn(b"Authorization: Bearer " + KEY.encode() + b"\r\n", header)
        self.assertEqual(header.count(KEY.encode()), 1)
        self.assertNotIn(b"OpenAI-Beta", header)
        self.assertEqual(self.audio, [CHUNK, CHUNK])
        self.lookup.assert_not_called()
        self.socket.assert_not_called()

    def test_resample_and_maximum_input(self):
        self.assertEqual(struct.unpack("<6h", g._pcm24(struct.pack("<4h", 0, 300, 600, 900))),
                         (0, 200, 400, 600, 800, 900))
        self.execute(bytes(256000))
        packets = [base64.b64decode(m["audio"]) for m in self.ws.sent if "audio" in m]
        self.assertEqual([len(p) for p in packets], [24000] * 16)

    def test_invalid_input_never_connects(self):
        for pcm in (b"", bytes(6398), bytes(6401), bytes(256002)):
            with self.subTest(samples=len(pcm)), self.assertRaises(g.RealtimeError):
                g.RealtimeTurn(self.cancel).run(KEY, pcm, self.audio.append)
        with self.assertRaises(g.RealtimeError):
            self.turn.run(KEY + "\r\nOrigin: fake", PCM, self.audio.append)
        self.module.WebSocket.assert_not_called()
        self.lookup.assert_not_called()

    def test_no_secret_context_or_header_echo(self):
        self.ws.events[9]["delta"] = "Authorization: Bearer " + KEY
        with self.assertRaises(g.RealtimeError) as err:
            self.execute(context=[KEY, "Authorization: Bearer offline-second"])
        self.assertFalse(self.text)
        self.assertFalse(self.audio)
        self.assertNotIn(KEY, str(err.exception))
        self.assertNotIn("conversation.item.create", json.dumps(self.ws.sent))

    def test_refuse_trace_logging(self):
        self.module.isEnabledForTrace.return_value = True
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.tls.assert_not_called()

    def test_no_redirect(self):
        self.ws.status = 302
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertEqual(len(self.ws.connections), 1)
        self.assertFalse(self.ws.sent)
        self.transport.close.assert_called_once()

    def test_session_rejects_automatic_turn_detection_before_audio(self):
        self.ws.events[1]["session"]["audio"]["input"]["turn_detection"] = {"type": "server_vad"}
        with self.assertRaises(g.RealtimeError):
            self.execute(context=["上一条"])
        self.assertEqual([m["type"] for m in self.ws.sent], ["session.update"])

    def test_session_rejects_separate_transcription_before_audio(self):
        self.ws.events[1]["session"]["audio"]["input"]["transcription"] = {"model": "other"}
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertEqual([m["type"] for m in self.ws.sent], ["session.update"])

    def test_unexpected_response_before_commit_is_not_followed_by_another(self):
        self.ws.events[3] = self.ws.events[5]
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertNotIn("send response.create", self.ws.order)
        self.assertFalse(self.audio)

    def test_error_payload_never_logged_or_returned(self):
        self.ws.events[1] = {"type": "error", "error": {"message": KEY}}
        with self.assertNoLogs(), self.assertRaises(g.RealtimeError) as err:
            self.execute()
        self.assertNotIn(KEY, str(err.exception))
        self.assertIsNone(err.exception.__context__)
        self.assertEqual(len(self.ws.connections), 1)

    def test_response_identity(self):
        self.ws.events[10]["response_id"] = "r2"
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertFalse(self.audio)

    def test_failed_turn_has_no_usage_receipt(self):
        self.ws.events[-1]["response"]["status"] = "failed"
        with self.assertRaises(g.RealtimeError):
            self.execute()

    def test_reject_bad_usage_or_excess_cost(self):
        for delta in ({"total_tokens": 0}, {"input_tokens": True},
                      {"input_tokens": 6000, "total_tokens": 6121},
                      {"output_tokens": 513, "total_tokens": 645}):
            with self.subTest(delta=delta), self.assertRaises(g.RealtimeError):
                g._meter(USAGE | delta)

    def test_oversize_audio_not_forwarded(self):
        self.ws.events[10]["delta"] = base64.b64encode(bytes(720002)).decode()
        with self.assertRaises(g.RealtimeError):
            self.execute()
        self.assertFalse(self.audio)

    def test_timeout_in_blocked_handshake(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.transport.shutdown.side_effect = lambda _: release.set()
        self.ws.recv = lambda: release.wait(3)
        with patch.object(g, "TIMEOUT_SECONDS", 0.15), self.assertRaisesRegex(g.RealtimeError, "超时"):
            self.execute()
        self.assertTrue(release.is_set())
        self.assertFalse(self.audio)

    def interrupt_blocked_receive(self, interrupt):
        blocked, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        self.transport.shutdown.side_effect = lambda _: release.set()

        def receive():
            blocked.set()
            release.wait(4)
            return json.dumps({"type": "session.created"})

        self.ws.recv = receive
        caught = []

        def call():
            try:
                self.execute()
            except InterruptedError:
                caught.append(True)

        runner = threading.Thread(target=call, daemon=True)
        runner.start()
        self.assertTrue(blocked.wait(3))
        started = time.monotonic()
        interrupt()
        runner.join(1.5)
        self.assertFalse(runner.is_alive())
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(caught, [True])
        self.assertTrue(release.is_set())
        self.assertFalse(self.ws.sent)
        self.assertFalse(self.audio)

    def test_close_wakes_blocking_socket(self):
        self.interrupt_blocked_receive(self.turn.close)
        self.assertFalse(self.cancel.is_set())

    def test_cancel_event_also_wakes_blocking_socket(self):
        self.interrupt_blocked_receive(self.cancel.set)

    def test_stop_from_audio_callback(self):
        def stop(chunk):
            self.audio.append(chunk)
            self.turn.close()

        with self.assertRaises(InterruptedError):
            self.turn.run(KEY, PCM, stop)
        self.assertEqual(self.audio, [CHUNK])


if __name__ == "__main__":
    unittest.main()
