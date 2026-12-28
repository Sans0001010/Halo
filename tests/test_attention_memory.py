"""Real Host.handle, encrypted temporary profiles and simulated upstream SSE only."""
import base64
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from host import Host
from house import copy_state
from pairing import Denied
from playback import DemoAudio
from storage import protect

if __package__:
    from .test_gpt_tools import events, wire
    from .test_gpt_text import _event, _done
else:
    from test_gpt_tools import events, wire
    from test_gpt_text import _event, _done


class AttentionMemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory(prefix='halo-test-attention-'))
        self.root = Path(tmp) / 'local'
        self.original = self.root / 'profile-1'
        self.clock = datetime(2026, 12, 29, 10, 15)
        for target in ('socket.socket', 'socket.getaddrinfo', 'socket.create_connection',
                       'attention_windows.sample_context', 'gpt_realtime.RealtimeTurn.run',
                       'host.WindowsAudio', 'host.Voice', 'playback.DemoAudio.play'):
            guard = self.enterContext(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(guard.assert_not_called)
        self.enterContext(patch('hub.LocalInput', return_value=SimpleNamespace(available=False)))
        writer = self.enterContext(patch('hub.LocalWriter'))
        writer.return_value.view.return_value = dict(busy=False, available=False)
        self.https = self.enterContext(patch('gpt_text.http.client.HTTPSConnection'))
        self.h = self.make_host(self.original)

    def make_host(self, folder):
        h = Host(folder, 'http://127.0.0.1:1', demo=False, active=lambda: True,
                 adapter=DemoAudio(), voice=SimpleNamespace(name='fake', clips={}, phrase='test'))
        self.addCleanup(h.revoke)
        h.life.clock = self.clock.timestamp
        h.cloud.budget._clock = lambda: self.clock
        self.assertFalse(h.demo)
        return h

    def state(self, h=None):
        h = h or self.h
        return h.handle(True, 'GET', '/v1/state', h.desktop)

    def act(self, action, data=None, *, area='attention', rid=None):
        h = self.h
        return h.handle(True, 'POST', '/v1/work/'+area, h.desktop, dict(action=action, data=data or {}),
                        rid or uuid4().hex, h.epoch)

    def say(self, text):
        return self.act('say', {'text': text})

    def sample(self, text):
        row = self.say('请记住' + text)['attention']['memories'][0]
        self.assertEqual(row['text'], text)
        self.assertFalse(row['shared'])
        return dict(id=row['id'], version=row['version'])

    def preview(self, row):
        result = self.act('preview', row)['result']
        return dict(row, ticket=result['ticket'], confirmed=True)

    def enable(self):
        sample = b'sk-FAKE-integration-offline-only'
        sealed = base64.b64encode(protect(sample)).decode('ascii')
        self.act('save_key', dict(sealed=sealed), area='gpt')
        ready = self.act('confirm', dict(balance=100_000_000, confirmed=True), area='gpt')
        self.assertTrue(ready['gpt']['ready'])
        self.https.assert_not_called()

    def ask(self, question, proposal=None):
        # Real TextTurn, local fake transport. Never call a function on the provider.
        if proposal:
            from dialogue import FIELDS
            from gpt_tools import schemas
            name,args=proposal
            fields=dict(args,reply="把这个安排核对一下。")
            if name=="create_reminder":fields["message"]="出去走一走吧。"
            records=events(name,fields)
            records[-1]["response"]["tools"]=schemas(FIELDS)
            stream=wire(records)
        else:
            stream=_event('response.output_text.delta', delta='收到。') + _done()
        res = MagicMock(status=200)
        res.__enter__.return_value = res
        res.readline.side_effect = BytesIO(stream).readline
        conn = self.https.return_value
        conn.getresponse.return_value = res
        count = self.https.call_count
        request_id = self.act('ask', {'text': question}, area='gpt')['result']['id']
        until = time.monotonic() + 5
        while self.state()['gpt']['busy']:
            if time.monotonic() >= until:
                self.fail('isolated model response timed out')
            time.sleep(.01)
        chat = self.state()['gpt']['chat']
        self.assertEqual(chat['id'], request_id)
        self.assertFalse(chat['error'], chat['error'])
        self.assertEqual(self.https.call_count, count + 1)
        self.assertEqual(conn.request.call_count, count + 1)
        return chat, json.loads(conn.request.call_args.args[2])

    def test_explicit_local_memory_private_by_default_secret_rejected(self):
        self.sample('我喜欢桂花乌龙')
        self.say('我喜欢咖啡')
        self.say('记住我喜欢桂花乌龙')
        self.assertIn('我喜欢桂花乌龙', self.say('查记忆桂花')['result']['reply'])
        self.assertNotIn('咖啡', self.say('你还记得我喜欢什么？')['result']['reply'])
        for text in ('记住我的密码是测试', '记住验证码是测试', '记住密钥是测试'):
            self.assertRaises(ValueError, self.say, text)
        self.assertEqual(len(self.state()['attention']['memories']), 1)
        reopened = self.make_host(self.original)
        self.assertEqual(self.state(reopened)['attention']['memories'][0]['text'], '我喜欢桂花乌龙')
        self.https.assert_not_called()

    def test_preview_binds_version_content_expiry_confirmation_and_epoch(self):
        first = self.sample('偏好淡茶')
        second = self.sample('喜欢短句')
        for changed in (dict(confirmed=1), dict(confirmed=False), dict(ticket='tampered'), second,
                        dict(version=99), dict(text='换成另一条')):
            proof = self.preview(first)
            self.assertRaises(ValueError, self.act, 'forget', {**proof, **changed})
        with patch('assistant_memory.time') as fake:
            fake.monotonic.return_value = 100
            proof = self.preview(first)
            fake.monotonic.return_value = 161
            self.assertRaises(ValueError, self.act, 'forget', proof)
        proof = self.preview(first)
        self.h.handle(True, 'POST', '/v1/playback/stop', self.h.desktop, {}, uuid4().hex, self.h.epoch)
        self.assertRaises(ValueError, self.act, 'forget', proof)
        proof = self.preview(first)
        self.act('share', dict(first, enabled=True))
        self.assertRaises(ValueError, self.act, 'forget', proof)
        self.assertEqual(len(self.state()['attention']['memories']), 2)
        self.https.assert_not_called()

    def test_expunged_sample_does_not_return_after_real_backup_restore(self):
        target = self.sample('样本薄荷柠檬')
        self.sample('保留样本桂花乌龙')
        backup = self.root / 'backup-sample'
        restored = self.root / 'profile-restored'
        copy_state(self.original, backup)
        proof = self.preview(target)
        remaining = self.act('forget', proof)['attention']['memories']
        self.assertEqual([r['text'] for r in remaining], ['保留样本桂花乌龙'])
        self.assertRaises(ValueError, self.act, 'forget', proof)
        copy_state(backup, restored)
        self.h = self.make_host(restored)
        self.assertEqual(self.state()['attention']['memories'], remaining)
        self.assertNotIn('样本薄荷柠檬', self.say('查记忆薄荷')['result']['reply'])
        self.assertEqual(self.state(self.make_host(restored))['attention']['memories'], remaining)
        self.https.assert_not_called()

    def test_only_chosen_memory_enters_gpt_and_revocation_takes_effect(self):
        private = '我喜欢海边散步'
        chosen = '我喜欢桂花香'
        self.sample(private)
        selected = self.sample(chosen)
        sensitive = self.sample('健康记录留在本地')
        self.assertRaises(ValueError, self.act, 'share', dict(sensitive, enabled=True))
        self.enable()
        _, sent = self.ask('给一点建议')
        self.assertNotIn('halo_memory_data', str(sent))
        self.assertNotIn(chosen, str(sent))
        self.assertNotIn(private, str(sent))
        self.act('share', dict(selected, enabled=True))
        _, sent = self.ask('推荐一个饮品')
        self.assertEqual(json.loads(sent['input'][-2]['content']), {'halo_memory_data': [chosen]})
        self.assertNotIn(private, str(sent))
        self.assertNotIn('健康记录', str(sent))
        self.assertRaises(ValueError, self.act, 'share', dict(selected, enabled=False))
        self.act('share', dict(selected, version=selected['version']+1, enabled=False))
        _, sent = self.ask('接着聊')
        self.assertNotIn(chosen, str(sent))
        self.assertNotIn('halo_memory_data', str(sent))

    def test_companion_phone_cannot_read_memory_or_approve(self):
        h = self.h
        sample = '淡茶偏好样本'
        row = self.sample(sample)
        proof = self.preview(row)
        issued = h.handle(True, 'POST', '/v1/pair/start', h.desktop, {}, uuid4().hex, h.epoch)
        token = h.handle(False, 'POST', '/v1/pair', '', {'code': issued['pairing']['code']})['token']
        h.handle(True, 'POST', '/v1/pair/approve', h.desktop,
                 dict(check=self.state()['pairing']['check'], companion=True), uuid4().hex, h.epoch)
        phone = h.handle(False, 'GET', '/v1/state', token)
        self.assertEqual(phone['role'], 'companion')
        for forbidden in ('attention', 'gpt', sample, row['id'], proof['ticket']):
            self.assertNotIn(forbidden, str(phone))
        for action, data in (('say', dict(text='查记忆淡茶')), ('share', dict(row, enabled=True)),
                             ('forget', proof), ('resolve', dict(id='fake', allow=True))):
            with self.assertRaises(Denied):
                h.handle(False, 'POST', '/v1/work/attention', token,
                         dict(action=action, data=data), uuid4().hex, h.epoch)
        self.assertEqual(len(self.state()['attention']['memories']), 1)
        self.https.assert_not_called()

    def test_model_proposal_requires_local_confirmation_and_cannot_replay(self):
        self.enable()
        chat, sent = self.ask('帮我安排半小时后散步', ('create_reminder', dict(title='散步', when='半小时后')))
        self.assertEqual({s["name"] for s in sent["tools"]},
                         {"create_reminder","remember","recall","list_tasks","add_task",
                          "start_coaching","change_task","quiet","weather"})
        review = chat['review']
        self.assertIn('散步', review['preview'])
        self.assertFalse(self.state()['life']['tasks'])
        approval = dict(id=review['id'], allow=True)
        for mutation in (dict(allow=1), dict(id='wrong-id'), dict(title='替换原文')):
            self.assertRaises(ValueError, self.act, 'resolve', dict(approval, **mutation))
        rid = uuid4().hex
        task = self.act('resolve', approval, rid=rid)['life']['tasks'][0]
        self.assertEqual(task['title'], '散步')
        self.assertEqual(datetime.fromisoformat(task['due']).timestamp(), self.clock.timestamp()+1800)
        self.assertRaises(ValueError, self.act, 'resolve', approval)
        self.assertEqual(len(self.act('resolve', approval, rid=rid)['life']['tasks']), 1)
        self.assertEqual(self.state(self.make_host(self.original))['life']['tasks'][0]['id'], task['id'])
        self.https.assert_called_once()

    def test_model_memory_is_local_only_even_after_confirmed_recall(self):
        self.enable()
        fact = '我喜欢浅焙咖啡'
        chat, _ = self.ask('请记住'+fact, ('remember', dict(text=fact)))
        self.assertFalse(self.state()['attention']['memories'])
        accepted = self.act('resolve', dict(id=chat['review']['id'], allow=True))
        self.assertFalse(accepted['attention']['memories'][0]['shared'])
        chat, sent = self.ask('你还记得我喜欢什么咖啡吗？', ('recall', dict(query='咖啡')))
        self.assertNotIn(fact, str(sent))
        self.assertNotIn(fact, str(chat))
        result = self.act('resolve', dict(id=chat['review']['id'], allow=True))
        self.assertIn(fact, result['result']['reply'])
        self.assertNotIn(fact, str(result['gpt']))
        self.assertEqual(self.https.call_count, 2)

    def test_expiry_decline_and_disabling_tools_invalidate_pending_review(self):
        self.enable()
        for outcome in ('expired', 'declined', 'disabled'):
            with self.subTest(outcome=outcome):
                chat, _ = self.ask('记住我喜欢蓝色', ('remember', dict(text='我喜欢蓝色')))
                approval = dict(id=chat['review']['id'], allow=True)
                if outcome == 'expired':
                    with patch('assistant_memory.time') as fake:
                        fake.monotonic.return_value = time.monotonic()+91
                        self.assertRaises(ValueError, self.act, 'resolve', approval)
                else:
                    if outcome == 'declined':
                        self.act('resolve', dict(approval, allow=False))
                    else:
                        self.act('set', dict(key='tools', value=False))
                    self.assertRaises(ValueError, self.act, 'resolve', approval)
                self.assertFalse(self.state()['attention']['memories'])
        _, sent = self.ask('你好')
        self.assertNotIn('tools', sent)
