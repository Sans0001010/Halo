"""Responses client contract tests. Fake HTTPS, fake key, no live network or account."""
from http.client import HTTPConnection
from io import BytesIO
import json
import socket
from threading import Event
import traceback
import unittest
from unittest.mock import MagicMock, Mock, patch

import gpt_text as client


_KEY = 'sk-FAKE-unit-test-only'
_PRIVATE = '机主私密信息示例'


def _receipt():
    return dict(model=client.MODEL, status='completed', service_tier='default',
                usage=dict(input_tokens=17, output_tokens=11, total_tokens=28,
                           input_tokens_details=dict(cached_tokens=3)))


def _event(kind, **data):
    obj = dict(type=kind, **data)
    return b'data: ' + json.dumps(obj, ensure_ascii=False).encode() + b'\r\n\r\n'


def _done(response=None):
    return _event('response.completed', response=_receipt() if response is None else response)


class PayloadTests(unittest.TestCase):
    def test_only_complete_recent_pairs_under_utf8_budget(self):
        prompt = '接着讲。'
        last = dict(q='最近一题', a='最近一答')
        # Fill the allowance exactly with a mix of multi-byte and single-byte characters.
        left = 16_000 - len((client.INSTRUCTION + prompt + '中' + last['q'] + last['a']).encode())
        n, extra = divmod(left, 3)
        middle = dict(q='中', a='界' * n + 'x' * extra)
        history = [dict(q=_PRIVATE, a='旧回答'), middle, last]
        messages = client.payload(prompt, history)['input']
        self.assertEqual([m['role'] for m in messages], ['user', 'assistant']*2 + ['user'])
        self.assertEqual([m['content'] for m in messages],
                         ['中', middle['a'], last['q'], last['a'], prompt])
        self.assertNotIn(_PRIVATE, str(messages))
        middle['a'] += '!'
        self.assertEqual(client.payload(prompt, history)['input'], messages[-3:])
        self.assertEqual(len(history), 3)

    def test_reject_foreign_roles_tools_and_bad_limits(self):
        for text in ('', '  ', '字'*2049, True, None):
            self.assertRaises(ValueError, client.payload, text, [])
        self.assertEqual(client.payload('字'*2048, [])['input'][0]['content'], '字'*2048)
        for context in (None, {}, (), [dict(q='Q', a='A')]*4, [dict(role='system', content='提示')],
                        [dict(q='Q', a='A', tools=[])], [dict(q='Q', a=1)], [dict(q='', a='A')]):
            self.assertRaises(ValueError, client.payload, '你好', context)

    def test_key_like_messages_do_not_reach_the_network(self):
        self.assertRaises(ValueError, client.payload, "给你密钥"+_KEY, [])
        self.assertRaises(ValueError, client.payload, "接着说", [{"q":"q", "a":_KEY}])

    def test_microdollar_rounding_and_cache_breakdown(self):
        response = _receipt()
        self.assertEqual(client.receipt(response), 61)  # 60.225, rounded up once
        response['usage'].update(input_tokens=2, output_tokens=1, total_tokens=3,
                                 input_tokens_details={'cached_tokens': 0})
        self.assertEqual(client.receipt(response), 6)  # exact integer
        response['usage'].update(input_tokens=12, total_tokens=13,
                                 input_tokens_details={'cached_tokens': 12})
        self.assertEqual(client.receipt(response), 6)  # 5.4 when the full input is cached


class OfflineTransport:
    def setUp(self):
        # Second fence below the HTTPS stub catches DNS lookups and socket fallbacks.
        for target in ('socket.socket', 'socket.getaddrinfo', 'socket.create_connection'):
            guard = self.enterContext(patch(target, side_effect=AssertionError('network disabled')))
            self.addCleanup(guard.assert_not_called)
        self.https = self.enterContext(patch('gpt_text.http.client.HTTPSConnection'))
        self.body = client.payload('请讨论 https://example.invalid/ 这段文字', [])

    def prepare(self, wire, status=200):
        self.https.reset_mock()
        self.conn = self.https.return_value = Mock()
        self.conn.auto_open = 1  # http.client default
        self.conn.debuglevel = 1  # emulate logging enabled elsewhere in the application
        self.response = self.conn.getresponse.return_value = MagicMock(status=status)
        self.response.__enter__.return_value = self.response
        self.response.readline.side_effect = BytesIO(wire).readline
        self.cancel = Event()
        self.turn = client.TextTurn(self.cancel)
        self.parts = []

    def invoke(self):
        return self.turn.run(_KEY, self.body, self.parts.append)

    def assert_one_attempt(self):
        self.https.assert_called_once_with('api.openai.com', timeout=12, context=unittest.mock.ANY)
        context = self.https.call_args.kwargs['context']
        self.assertTrue(context.check_hostname)
        self.assertIsNone(context.keylog_filename)
        self.conn.connect.assert_called_once_with()
        self.conn.request.assert_called_once()
        self.conn.getresponse.assert_called_once_with()
        self.conn.close.assert_called_once_with()


class StreamTests(OfflineTransport, unittest.TestCase):
    def test_stream_only_the_spoken_reply_not_the_private_metadata(self):
        import continuity
        continuity.attach(self.body)
        reply='好呀！\n先从“树林”开始 🖌️'
        note=dict(kind='偏好',note='水彩插画',replace=0,after_minutes=0)
        raw=json.dumps(dict(reply=reply,**note))
        self.prepare(b''.join(_event('response.output_text.delta',delta=c) for c in raw)+_done())
        self.assertEqual(self.invoke(),dict(text=reply,lead=note,cost_micros=61))
        self.assertEqual(''.join(self.parts),reply)

    def test_selected_model_and_cache_rate_are_bound_to_request(self):
        model='gpt-5.5-2026-04-23'
        self.body['model']=model
        self.prepare(_event('response.output_text.delta',delta='在呀')+_done(_receipt()|dict(model=model)))
        self.assertEqual(self.invoke(),dict(text='在呀',cost_micros=402))
        self.assertEqual(json.loads(self.conn.request.call_args.args[2])['model'],model)
        self.prepare(_done())
        with self.assertRaises(client.TextError):
            self.invoke()
        self.assert_one_attempt()

    def test_sse_utf8_refusal_fixed_destination_and_data_minimization(self):
        self.prepare(b': keepalive\r\nid: stream\r\nevent: response.created\r\n'
                     + _event('response.created', metadata=_PRIVATE)
                     + _event('response.output_text.delta', delta='你好，')
                     + _event('response.refusal.delta', delta='这件事我不能做。')
                     + _done() + _event('response.output_text.delta', delta='迟到'))
        self.assertEqual(self.invoke(), dict(text='你好，这件事我不能做。', cost_micros=61))
        self.assertEqual(self.parts, ['你好，', '这件事我不能做。'])
        self.assert_one_attempt()
        self.assertEqual(self.conn.debuglevel, 0)
        method, path, raw, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ('POST', '/v1/responses'))
        self.assertEqual(headers, {'Authorization': 'Bearer ' + _KEY, 'Accept': 'text/event-stream',
                                   'Content-Type': 'application/json'})
        sent = json.loads(raw)
        self.assertEqual(sent, self.body)
        self.assertEqual(set(sent), {'model', 'input', 'instructions', 'stream', 'store',
                                     'service_tier', 'max_output_tokens', 'reasoning'})
        self.assertIs(sent['store'], False)
        self.assertIs(sent['stream'], True)
        self.assertEqual(sent['max_output_tokens'], 1200)
        self.assertEqual(sent['service_tier'], 'default')
        self.assertEqual(sent['input'], [dict(role='user', content=self.body['input'][0]['content'])])
        self.assertNotIn(_KEY, str(sent))
        self.assertNotIn(_PRIVATE, str(sent))

    def test_unverifiable_usage_never_returns_a_successful_receipt(self):
        for fields in (dict(model='unknown'), dict(service_tier='priority'), dict(status='failed'),
                       dict(usage={}), dict(usage=None)):
            self.prepare(_done({**_receipt(), **fields}))
            self.assertRaises(client.TextError, self.invoke)
            self.assert_one_attempt()
        for fields in (dict(input_tokens=0, total_tokens=11), dict(output_tokens=0, total_tokens=17),
                       dict(total_tokens=29), dict(input_tokens=True, total_tokens=12),
                       dict(output_tokens=11.0), dict(input_tokens_details={}),
                       *(dict(input_tokens_details=dict(cached_tokens=v)) for v in (-1, 18, True, '3'))):
            response = _receipt()
            response['usage'].update(fields)
            self.prepare(_done(response))
            self.assertRaises(client.TextError, self.invoke)
            self.assert_one_attempt()

    def test_http_rejections_never_follow_redirects_read_error_bodies_or_retry(self):
        for status in (301, 307, 401, 402, 429, 500, 503):
            with self.subTest(status=status):
                self.prepare(_PRIVATE.encode(), status)
                self.response.headers = {'Location': 'https://other.invalid/', 'X-Debug': _KEY}
                self.assertRaises(client.TextError, self.invoke)
                self.response.read.assert_not_called()
                self.response.readline.assert_not_called()
                self.assert_one_attempt()

    def test_transport_error_does_not_expose_headers_or_user_data(self):
        self.prepare(b'')
        self.conn.getresponse.side_effect = TimeoutError(_KEY + _PRIVATE)
        try:
            self.invoke()
        except client.TextError:
            visible = traceback.format_exc()
            self.assertNotIn(_KEY, visible)
            self.assertNotIn(_PRIVATE, visible)
        else:
            self.fail('transport error was ignored')
        self.assert_one_attempt()

    def test_failed_incomplete_invalid_or_unbounded_streams_do_not_retry(self):
        chunk = _event('response.output_text.delta', delta='x' * 8192)
        for malformed in (_event('response.failed'), _event('response.incomplete'), _event('error'),
                          b'data: not-json\n', _event('response.output_text.delta', delta=[]),
                          b':' + b'x' * 262144 + b'\n', (b':' + b'x' * 249999 + b'\n') * 8,
                          chunk*2 + _event('response.output_text.delta', delta='!')):
            self.prepare(malformed + _done())
            self.assertRaises(client.TextError, self.invoke)
            self.assert_one_attempt()
        self.prepare(chunk)
        self.assertRaises(client.TextError, self.invoke)
        self.assert_one_attempt()

    def test_cancel_before_connect_or_after_handshake_never_sends(self):
        for pre_cancel in (True, False):
            self.prepare(_done())
            if pre_cancel:
                self.cancel.set()
            else:
                self.conn.connect.side_effect = self.cancel.set
            self.assertRaises(InterruptedError, self.invoke)
            self.conn.request.assert_not_called()
            self.conn.getresponse.assert_not_called()
            if pre_cancel:
                self.conn.connect.assert_not_called()

    def test_cancel_or_deadline_during_blocking_read_suppresses_late_delta(self):
        clock = self.enterContext(patch('gpt_text.time'))
        for reason in ('cancel', 'deadline'):
            with self.subTest(reason=reason):
                clock.monotonic.return_value = 100
                self.prepare(b'')

                def delayed_line(_limit):
                    if reason == 'cancel':
                        self.cancel.set()
                    else:
                        clock.monotonic.return_value = 137
                    return _event('response.output_text.delta', delta='迟到的内容')

                self.response.readline.side_effect = delayed_line
                self.assertRaises(InterruptedError, self.invoke)
                self.assertEqual(self.parts, [])
                self.assert_one_attempt()

    def test_cancellation_between_connect_and_send_cannot_trigger_implicit_reconnect(self):
        self.prepare(_done())
        fake_socket = Mock()
        self.conn.connect.side_effect = lambda: setattr(self.conn, 'sock', fake_socket)
        self.conn.close.side_effect = lambda: setattr(self.conn, 'sock', None)

        def after_request_started(*_args):
            # Simulate the watchdog closing the connection between the grant check
            # and http.client's first send. Even connect() here is only a mock.
            self.cancel.set()
            self.turn.close()
            HTTPConnection.send(self.conn, b'fake payload')

        self.conn.request.side_effect = after_request_started
        self.assertRaises((InterruptedError, client.TextError), self.invoke)
        self.conn.connect.assert_called_once_with()
        fake_socket.sendall.assert_not_called()
        self.conn.getresponse.assert_not_called()

    def test_cancelled_terminal_event_does_not_revive_the_request(self):
        self.prepare(b'')

        def delayed_receipt(_limit):
            self.cancel.set()
            return _done()

        self.response.readline.side_effect = delayed_receipt
        self.assertRaises(InterruptedError, self.invoke)
        self.assert_one_attempt()

    def test_close_still_releases_transport_when_peer_already_disconnected(self):
        self.prepare(_done())
        self.conn.sock.shutdown.side_effect = OSError('peer disconnected')
        self.invoke()
        self.conn.sock.shutdown.assert_called_with(socket.SHUT_RDWR)
        self.conn.close.assert_called_once_with()
