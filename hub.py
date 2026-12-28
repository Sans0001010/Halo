"""Joined workspace. Only this layer converts a paired phone into a scoped companion."""
import re
import secrets
import time
from life import Life
from gpt_host import GPTService
from attention import Attention
from inference import LocalWriter
from platform_halo import Platform
from senses import Senses
from speech_zh import LocalInput
from playback import require
from pairing import Denied, equals


def spoken_answer(answer):
    """Use only model output. Never read a cut-off sentence or an empty utterance."""
    line = " ".join(answer.split())
    if len(line) > 95:
        end = re.search(r"[。！？!?]", line[:95])
        require(end, "回答首句较长，请在屏幕查看。")
        line = line[:end.end()]
    require(re.search(r"[\u3400-\u9fff]", line), "回答没有可朗读的中文内容，请在屏幕查看。")
    return line


class Workspace:
    def setup(self, folder):
        self.life = Life(folder, demo=self.demo)
        self.device_labels={}
        # Optional display names are owner-local only. They cannot configure a transport or grant.
        labels=folder/"device-labels.dat"
        if not self.demo and labels.is_file() and not labels.is_symlink() and labels.stat().st_size <= 4096:
            from storage import protect
            import json
            try:
                values=json.loads(protect(labels.read_bytes(),read=True))
                self.device_labels={k:v for k,v in values.items() if k in ("sleep","first","second")
                                    and isinstance(v,str) and v.isprintable() and 0<len(v)<=32}
            except (ValueError,AttributeError,OSError):
                pass
        self.senses = Senses(folder)
        self.platform = Platform(folder)
        self.recognizer = LocalInput()
        self.writer = LocalWriter()
        self.cloud = GPTService(self, folder)
        self.attention = Attention(self)
        self.desktop_seen = time.monotonic()
        self.listen_ticket = None
        self.transcribing = False
        self.answer_run = None
        self.last_tick = 0
        self.apply_privacy()

    def apply_privacy(self):
        flags = self.senses.view('guard')
        self.guest, self.privacy = flags['guest'], flags['privacy']
        self.life.hold(quiet=self.guest or self.privacy, guest=self.guest)
        if self.guest or self.privacy:
            self.revoke()

    def hide(self):
        with self.lock:
            self.revoke()
            self.senses.act('privacy', {'enabled': True}, 'desktop')
            self.apply_privacy()

    def privacy_status(self):
        if self.privacy:
            return '隐私模式 · 采集已禁用'
        if self.guest:
            return '访客模式 · 私人信息已隐藏'
        return '前台语音授权中' if self.listen_ticket or self.cloud.monitoring() else '无语音会话 · 摄像头未接入'

    def routine(self):
        now = time.monotonic()
        if self.listen_ticket and self.listen_ticket[2] < now:
            self.listen_ticket = None
        if now - self.desktop_seen > 3.5:
            self.cloud.read_turn = None
            if self.sound.source == "chat" and self.sound.cancel:
                self.sound.stop()
        # Stop streamed audio if the desktop disconnects without sending hangup.
        job = self.cloud.job
        if now - self.desktop_seen > 3.5 and (job["busy"] or
                (job["play_id"] and job["play_id"] == self.sound.run_id and self.sound.cancel)):
            self.stop(cancel_writer=False)
        if now - self.last_tick >= 1:
            self.last_tick = now
            self.attention.tick()

    def enrich(self, role, view):
        if role == 'phone' and not self.pair.companion:
            return
        if role == 'desktop':
            self.desktop_seen = time.monotonic()
            if not (self.demo or self.guest or self.privacy):
                view["device_labels"]=self.device_labels.copy()
            if self.demo and not (self.guest or self.privacy):
                from datetime import date
                from sleep_summary import example_week
                view["demo_nights"]=example_week(date.today().isoformat())
            view.update(attention={} if self.guest or self.privacy else self.attention.view(view["audio"]),
                        gpt={} if self.guest or self.privacy else self.cloud.view(),
                        writer={} if self.guest or self.privacy else dict(self.writer.view(),interrupted=self.cloud.interrupted_local),
                        senses=self.senses.view('desktop'),
                        platform={} if self.guest else self.platform.view('desktop'))
        actual = 'desktop' if role == 'desktop' else 'companion'
        view.update(life=self.life.view(actual), role=actual, speech=dict(
            available=self.recognizer.available and not self.demo and not self.privacy and not self.guest,
            ready=bool(getattr(self.sound.voice,'mandarin',None)),
            active=bool(self.listen_ticket) or self.transcribing or self.cloud.monitoring(), privacy=self.privacy, guest=self.guest,
            call_supported=role == 'desktop'))

    def check_audio_policy(self, action):
        if (self.guest or self.privacy) and action in {'preview','issue','approve','reply','answer','arm','save','preset','select','default'}:
            raise Denied("隐私或访客模式已阻止外放和配对。")
        if action in ('preview','reply') and self.cloud.monitoring():
            raise Denied("通话中，请先挂断。")
        if (self.listen_ticket or self.transcribing or self.cloud.job['busy']) and action in {'preview','reply','answer'}:
            raise Denied("前台语音正在进行，已暂停外放。")

    def authorized(self, role, action):
        self.check_audio_policy(action)
        if role == 'phone':
            if not self.pair.companion or (self.guest or self.privacy):
                raise Denied("此手机仅可试听。")
            return 'companion'
        return role

    def module(self, name, body, role, token):
        actual = self.authorized(role, name)
        action, params = body["action"], body["data"]
        require(type(action) is str and len(action) <= 42 and type(params) is dict)
        if name in ('platform', 'senses', 'writer', 'gpt', 'attention') and actual != 'desktop':
            raise Denied('仅限电脑。')
        if name == 'senses':
            result = self.senses.act(action, params, actual)
            if action in ('guest', 'privacy'):
                self.apply_privacy()
            return result
        if self.guest:
            raise Denied('访客模式已隐藏私人信息。')
        if name=="attention" and action.startswith("lan_"):
            require(hasattr(self,"private_link"),"此主机未启动局域网控制器。")
            return self.private_link.act(action[4:],params)
        if name == 'attention':
            return self.attention.act(action, params)
        if actual == 'desktop' and action in ('ask','chat','arm','add','record','task'):
            self.attention.last_input = self.life.clock()
        if name == 'gpt':
            return self.cloud.act(action, params)
        if name == 'writer':
            if self.privacy:
                raise Denied('隐私模式已暂停问答。')
            if action in ('clear','cancel') and not params:
                self.writer.stop(clear=action=='clear')
            elif action=='ask' and set(params)=={'text'}:
                self.writer.ask(params['text'])
            elif action == 'ask' and set(params) == {'text', 'context'}:
                require(type(params['context']) is list, "会话上下文必须是问答列表。")
                self.writer.ask(params['text'], context=params['context'])
            else:
                raise Denied('仅支持本地问答。')
            # A new turn, cancellation or clearing invalidates speech for the previous
            # generation. Do not interrupt a separate preview or morning broadcast.
            if self.answer_run and self.answer_run == self.sound.run_id:
                self.sound.stop()
            self.answer_run = None
            return {}
        if name == 'life':
            result = self.life.act(action, params, actual)
            self.attention.after_change()
            if result and result.get("stop"):
                self.stop(cancel_writer=False)
            return result
        if name == 'platform':
            require(not (self.sound.cancel or self.listen_ticket), "请先结束试听或语音，再运行平台演练。")
            return self.platform.act(action, params, actual)
        if name == 'speech':
            self.authorized(role, action)
            if action in ("read", "replies"):
                if actual != "desktop" or self.demo or self.guest or self.privacy:
                    raise Denied("仅限个人版桌面。")
                if action == "replies":
                    require(set(params) == {"enabled"})
                    self.sound.set_replies(params["enabled"])
                    self.cloud.read_turn = None
                    return {}
                require(set(params) == {"id"} and type(params["id"]) is str)
                return self.cloud.read_reply(params["id"])
            if action == 'arm' and params and actual == 'desktop':
                return self.cloud.arm(params, token)
            if action == 'arm' and not params:
                require(self.recognizer.available and not self.demo, "离线识别未启用。")
                require(not self.transcribing, "本机正在识别，请稍后再试。")
                self.stop(cancel_writer=False)
                ticket = secrets.token_urlsafe(24)
                self.cloud.voice_until=time.monotonic()+170
                self.cloud.interrupted_local=None
                self.listen_ticket = token, ticket, time.monotonic()+20
                return {"ticket":ticket}
            if action in ('reply', 'answer') and actual == 'desktop':
                if action == 'answer':
                    require(set(params) == {'generation'}, "请核对当前回答编号。")
                    text = spoken_answer(self.writer.answer_for_speech(params['generation']))
                else:
                    state = self.life.view('desktop')
                    text = state.get("reply")
                    require(params == {"revision":state["revision"]} and text, "回复已变化，请重新核对。")
                require(self.sound.profiles.get(self.sound.profile) == self.sound.current, "请先在声音页试听并保存当前档。")
                require(self.demo or getattr(self.sound.voice,"mandarin",None), "中文声线不可用。")
                require(len(text) <= 95, "这条回复较长，请在屏幕查看。")
                self.sound.play(0, 'desktop', reply=text)
                if action == 'answer':
                    self.answer_run = self.sound.run_id
                return {"message":"已请求从电脑朗读。"}
        raise Denied('未开放该操作。')

    def recognize(self, token, ticket, data):
        """An explicit single-use recording grant. No logging, storage or automatic execution."""
        with self.lock:
            grant = self.listen_ticket
            if (not self.tick() or not grant or len(grant) != 3 or grant is not self.listen_ticket or
                    not equals(grant[0],token) or not equals(grant[1],ticket) or
                    self.privacy or self.guest or self.demo or grant[2] <= time.monotonic()):
                raise Denied("本次前台授权已失效。")
            epoch = self.epoch
            self.listen_ticket = None
            self.transcribing = True
        try:
            text = self.recognizer.transcribe(data)
        except ValueError:
            raise
        except Exception:
            raise ValueError("本地识别不可用，请改用文字。") from None
        finally:
            with self.lock:
                self.transcribing = False
        with self.lock:
            require(self.tick() and self.epoch == epoch and not self.privacy and not self.guest
                    and (equals(self.desktop,token) or (self.pair.companion and equals(self.pair.token,token))),
                    "已取消本次输入。")
            require(text, "未听清，请重试。")
            return {"text":text[:240]}
