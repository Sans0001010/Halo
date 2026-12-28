"""Desktop-only GPT operations. Admission and state changes run under Host.lock."""
import base64
import json
import dialogue
import continuity
import chat_history
from importlib.util import find_spec
import secrets
import sqlite3
import threading
import time

from audio_adapter import LivePCM
from gpt_budget import Budget
import gpt_realtime
import gpt_text
import halo_core
from pairing import Denied, equals
from playback import require
from storage import protect


def _empty():
    return dict(id="", text="", busy=False, error="", play_id="")


class GPTService:
    def __init__(self, host, folder):
        self.host = host
        self.budget = Budget(folder, demo=host.demo)
        self.history=chat_history.History(folder)
        self.chat, self.job = _empty(), _empty()
        self.running = None
        self.has_ws = find_spec("websocket") is not None
        self.failed = False
        self.voice_until=0
        self.monitor_seen=0
        self.interrupted_local=None
        self.read_turn=None
        self.refreshing=False
        self.catalog_error=""

    def shared_ids(self):
        from assistant_memory import data
        a=data(self.host.life._state)
        if not self.host.attention.options["tools"]:
            return []
        ids=[r["id"] for r in a["memories"] if r["shared"]]
        if self.host.attention.options["learning"] and self.host.attention.options["smart"]:
            ids.extend(r["id"] for r in continuity.visible(a))
        return ids

    def record_reply(self,work):
        if self.history.pending and not work.get("busy") and work["id"]==self.history.pending["id"]:
            self.history.finish(work,self.shared_ids())

    def prepare_read(self, work):
        """Bind speech to this request and saved speaker, never to an arbitrary client string."""
        h, sound = self.host, self.host.sound
        self.read_turn = None
        if sound.source == "chat" and sound.cancel:
            sound.stop()
        if not sound.read_replies or h.privacy or h.guest or h.demo or sound.cancel:
            return
        try:
            route = self._output()
        except (ValueError, OSError):
            return
        self.read_turn = (work, time.monotonic(), h.epoch, route)

    def read_reply(self, uid):
        from voice import reply_parts
        h, sound = self.host, self.host.sound
        turn, job = self.read_turn, self.chat
        if not turn or turn[0] is not job or job["id"] != uid or job["busy"]:
            return {}
        self.read_turn = None
        if (not sound.read_replies or h.demo or h.guest or h.privacy or not h.active()
                or h.closing.is_set() or h.epoch != turn[2] or time.monotonic()-turn[1] > 120
                or time.monotonic()-h.desktop_seen > 3.5 or self.monitoring() or h.listen_ticket
                or h.transcribing or self.job["busy"] or sound.cancel or job["error"]
                or (job.get("local_only") and not job.get("clarification")) or job.get("review") or job.get("decision")
                or not getattr(sound.voice, "mandarin", None)):
            return {}
        # Speak the assistant's response only, excluding private local receipts and
        # duplicate weather cards. Never read tool approval prompts or failed output.
        text = job.get("spoken", "") if job.get("executed") else job["text"]
        forecast = job.get("forecast")
        if forecast and text.endswith(forecast):
            text = text[:-len(forecast)].strip() or forecast
        parts = tuple(reply_parts(text))
        if parts and self._output() == turn[3]:
            sound.play(0, "chat", reply=parts)
            job["play_id"] = sound.run_id
        return {}

    def monitoring(self):
        now=time.monotonic()
        return now<self.voice_until and now-self.monitor_seen<1.2

    def overlap(self, token, epoch, uid, pcm):
        import halo_core
        import struct
        h=self.host
        with h.lock:
            require(not h.demo and not h.guest and not h.privacy and h.active()
                    and not h.closing.is_set() and equals(token,h.desktop) and equals(epoch,h.epoch)
                    and time.monotonic()<self.voice_until and time.monotonic()-h.desktop_seen<3.5
                    and type(pcm) is bytes and len(pcm)==1920,"通话已结束。")
            local=uid.startswith("local-")
            if local:
                w=h.writer.view()
                generation=w["generation"]
                require(uid=="local-"+str(generation) or self.interrupted_local==uid)
                job={"busy":w["busy"],"play_id":h.answer_run,"interrupted":self.interrupted_local==uid}
            else:
                job=self.job
                require(uid and uid==job["id"] and not job.get("error"))
            playing=bool(job["play_id"] and job["play_id"]==h.sound.run_id and h.sound.cancel)
            if h.sound.cancel and not playing:
                raise ValueError("音频通道已变化。")
            if job["play_id"] and h.sound.state=="failed":
                raise ValueError("外放设备已变化。")
            filtered=halo_core.call("barge",id=epoch+uid,playing=playing,pcm=struct.unpack("<960h",pcm))
            self.monitor_seen=time.monotonic()
            busy=playing or job["busy"]
            if filtered["onset"] and busy and not job.get("interrupted"):
                if playing:h.sound.stop()
                if local:
                    self.interrupted_local=uid
                    if w["busy"]:h.writer.stop()
                else:
                    job.update(interrupted=True,text="")
                    if self.running and self.running[0] is job:
                        threading.Thread(target=self.running[2].interrupt,daemon=True,name="HaloBarge").start()
            return dict(pcm=filtered["pcm"],busy=busy,interrupted=bool(job.get("interrupted") or self.interrupted_local==uid))

    def view(self):
        state = self.budget.view()
        import gpt_catalog
        state["models"] = gpt_catalog.visible(halo_core.models(),state.pop("catalog",{}))
        state["models"].update(refreshing=self.refreshing,issue=self.catalog_error)
        state["text_model"] = state.get("text_model") or gpt_text.MODEL
        state["voice_model"] = state.get("voice_model") or gpt_realtime.MODEL
        try:
            text_cap = halo_core.model("text",state["text_model"])["reserve"]
            voice_cap = halo_core.model("voice",state["voice_model"])["reserve"]
        except halo_core.CoreError as exc:
            state.update(ready=False,reason=str(exc))
            text_cap = voice_cap = 0
        available = state["remaining"] or 0
        if not state.get("provider"):
            available = min(state["balance"] or 0, available)
        if self.failed:
            state.update(ready=False, reason="本机费用记录无法核实，请检查主机和余额。")
        elif state["ready"] and not state.get("provider") and state["expires_in"] < 45:
            state.update(ready=False, reason="本次余额确认即将到期，请重新核对。")
        ready=state["ready"]
        if ready and available < text_cap:
            state.update(ready=False, reason="当前文字型号的单次预留超过可用额度，可切换型号。")
        state.update(dialogue="gpt-flow",history_issue=self.history.issue,busy=self.running is not None, assessing=bool(self.running and "decision" in self.running[0]), chat=self.chat.copy(), job=self.job.copy(),
                     text_ready=state["ready"], voice_ready=ready and self.has_ws and available >= voice_cap)
        if state["ready"] and not state["voice_ready"]:
            state["reason"] = (f"语音每轮需预留 ${voice_cap/1e6:.2f}，余额或预算不足。" if self.has_ws
                               else "主机缺少 websocket-client，语音不可用。")
        return state

    def stop(self, *, clear=False):
        if self.running and not self.running[1].is_set():
            work, cancel, client = self.running
            cancel.set()
            work.update(text="", error="已停止，待核实本轮费用。")
            threading.Thread(target=client.close, daemon=True).start()
        self.read_turn = None
        if clear:
            self.chat, self.job = _empty(), _empty()

    def act(self, action, params):
        h = self.host
        if (h.demo and action!="plan") or h.guest or h.privacy:
            raise Denied("当前模式不允许使用 GPT。")
        if action=="history" and set(params)=={"before"}:
            require(h.active(),"请先解锁电脑。")
            return self.history.page(params["before"])
        if action=="archive_voice" and set(params)=={"id"}:
            require(h.active() and params["id"] and params["id"]==self.job["id"] and not self.job["busy"]
                    and not self.job.get("interrupted") and not self.job["error"] and self.job["text"])
            self.history.voice(self.job)
            return {}
        if action == "cancel" and not params:
            self.stop()
            if self.job["play_id"] == h.sound.run_id:
                h.sound.stop()
            return {}
        require(not self.running and not h.listen_ticket and not h.transcribing,
                "请先结束当前语音或问答。")
        if action=="refresh_models" and params=={"confirmed":True} and params["confirmed"] is True:
            require(not self.refreshing,"正在更新。")
            self.refreshing=True
            self.catalog_error=""
            epoch=h.epoch
            def valid():
                return h.active() and not h.guest and not h.privacy and not h.closing.is_set() and h.epoch==epoch
            def refresh():
                try:
                    self.budget.refresh_catalog(valid)
                except (ValueError,OSError):
                    self.catalog_error="无法更新，保留上次结果。请检查网络和项目的模型读取权限。"
                finally:
                    self.refreshing=False
            try:
                threading.Thread(target=refresh,name="HaloModels",daemon=True).start()
            except RuntimeError:
                self.refreshing=False
                raise ValueError("无法启动模型刷新。") from None
            return {}
        if action == "plan":
            # No request or side effect. The planner only reports which command would run.
            from life import chat_command, QUIET, STOP, _normalized
            from reminder_rules import assistant_command
            import re
            require(set(params)=={"text","last","day","waiting","follow","question","cloud"})
            q=params["text"]
            require(type(q) is str and 0<len(q)<=2048)
            cloud=not h.demo and self.budget.view()["enabled"]
            require(params["cloud"] is cloud,"模型已更改，请重新确认。")
            require(not re.search(r"(?i)sk-[a-z0-9_-]{8,}|\bauthorization\s*[:：]|\bbearer\s+\S+",q),
                    "请移除密钥，在设置中填写。")
            if cloud:
                # No reminder parser, local command classifier or weather grammar before GPT.
                result=halo_core.call("route",text=q,cloud=True,available=self.view()["text_ready"])
                result["use_question"]=False
                h.attention.last_input=h.life.clock()
                return result
            follow=bool(params["question"]) and _normalized(q) not in STOP | QUIET and not assistant_command(q)
            missing=(re.fullmatch(r"[1-9]\d{0,2}分钟后提醒我[。！!？?]?",q)
                     and not any(t["active"] for t in h.life.view("desktop")["tasks"]))
            direct=bool(assistant_command(q) or follow or missing)
            result=halo_core.call("route",**params,private=h.demo,command=bool(direct or chat_command(q,cloud=cloud)),
                                    direct=direct,available=self.view()["text_ready"])
            if h.demo and direct:result["mode"]="direct"
            result["use_question"]=follow
            h.attention.last_input=h.life.clock()
            return result
        if action == "select_model" and set(params)=={"kind","model","reserve","confirmed"} and params["confirmed"] is True:
            require(not self.monitoring(),"请在通话结束后切换。")
            self.budget.select_model(params["kind"], params["model"], params["reserve"])
            return {}
        if action == "continuous" and set(params)=={"enabled","confirmed"} and params["confirmed"] is True:
            self.budget.continuous(params["enabled"])
            return {}
        if action == "compact":
            state=self.view()
            require(state.get("text_ready"),state.get("reason") or "当前暂时无法整理前文。")
            require(state.get("continuous") and set(params) in ({"context","summary"},{"context","summary","through"})
                    and ("through" not in params or chat_history.valid_id(params["through"])), "请先启用连续对话。")
            remaining=state["remaining"] if state.get("provider") else min(state["remaining"],state.get("balance") or 0)
            require(remaining >= gpt_text.RESERVE_MICROS+halo_core.model("text",state["text_model"])["reserve"],
                    "本月剩余额度不足以整理前文并回答，未发起请求。")
            return self._start(gpt_text.compact_payload(params["context"],params["summary"]), compact=True,
                               through=params.get("through"))
        if action == "weather":
            import weather
            return weather.start(self,params)
        if action == "close" and not params:
            self.budget.close()
            h.attention.companion.opener=None
            self.stop(clear=True)
        elif action == "save_key" and set(params) == {"sealed"}:
            sealed = params["sealed"]
            require(type(sealed) is str and 1 <= len(sealed) <= 8192)
            try:
                key = protect(base64.b64decode(sealed, validate=True), read=True).decode("ascii")
            except (ValueError, OSError):
                raise ValueError("无法读取该密钥，请在本机重新输入。") from None
            self.budget.save_key(key)
            self.stop(clear=True)
        elif action == "use_provider" and params == {"confirmed":True} and params["confirmed"] is True:
            self.budget.use_provider()
            self.failed = False
        elif action == "confirm" and set(params) == {"balance", "confirmed"}:
            self.budget.confirm(params["balance"], confirmed=params["confirmed"])
            self.failed = False
        elif action == "ask" and "text" in params and set(params)<={"text","context","opener","summary","primary"}:
            require(type(params.get("primary",False)) is bool)
            h.attention.review = None
            body = gpt_text.payload(params["text"], params.get("context", []),
                                    tools=h.attention.options["tools"],
                                    memory=h.attention.shared(), now=h.life.clock(),agent=True,
                                    continuous=self.view().get("continuous",False),summary=params.get("summary",""),
                                    automatic=h.attention.options["direct_actions"])
            linked=params.get("primary") and continuity.permitted(h.attention)
            signals=h.attention.companion.foreground(linked=linked)
            if signals:
                body["instructions"]+=" halo_context 中的目标、互动统计和线索只用于理解。习惯可能有误，以用户最新表达为准，不能把线索当成操作授权。"
                body["input"].insert(0,dict(role="user",content=json.dumps(
                    {"halo_context":signals},ensure_ascii=False,separators=(",",":"))))
            opener=h.attention.companion.follow(params.get("opener"))
            private=bool(opener and h.attention.companion.opener[3])
            if linked and not private and continuity.safe(params["text"]):
                continuity.attach(body)
            if opener:
                body["input"].insert(-1,dict(role="assistant",content=opener))
            result=self._start(body,primary=bool(params.get("primary")))
            if private:
                self.read_turn=None
            h.attention.companion.activity()
            return result
        else:
            raise Denied("GPT 操作未开放。")
        return {}

    def arm(self, params, token):
        h = self.host
        if h.demo or h.guest or h.privacy or not equals(h.desktop, token):
            raise Denied("仅限本机前台通话。")
        require(set(params) == {"realtime", "captions", "previous"} and params["realtime"] is True
                and type(params["captions"]) is bool and type(params["previous"]) is str)
        require(not (self.running or h.transcribing or h.listen_ticket or h.sound.cancel),
                "请先结束上一次播放或语音。")
        state = self.view()
        require(state["voice_ready"], state["reason"])
        context = []
        if (params["previous"] and self.job["id"] == params["previous"]
                and not self.job["error"] and self.job["text"]):
            context = [self.job.get("spoken") or self.job["text"]]
        route = None if params["captions"] else self._output()
        h.stop(cancel_writer=False)
        ticket = secrets.token_urlsafe(24)
        self.voice_until=time.monotonic()+105
        h.listen_ticket = token, ticket, time.monotonic()+20, (route, context)
        return {"ticket": ticket}

    def _output(self):
        sound = self.host.sound
        p = sound.current
        require(sound.profiles.get(sound.profile) == p and p["volume"] > 0,
                "请先试听并保存当前音箱，或选择只看字幕。")
        sound.check(p)
        return sound.profile, p.copy()

    def submit(self, token, ticket, epoch, pcm):
        h = self.host
        with h.lock:
            grant = h.listen_ticket
            if (not h.tick() or not grant or grant is not h.listen_ticket or len(grant) != 4
                    or not equals(h.epoch, epoch) or not equals(h.desktop, token)
                    or not equals(grant[0], token) or not equals(grant[1], ticket)
                    or h.privacy or h.guest or h.demo or time.monotonic() >= grant[2]):
                raise Denied("语音授权无效，请重新开始通话。")
            h.listen_ticket = None
            require(type(pcm) is bytes and 6400 <= len(pcm) <= 256000 and not len(pcm) % 2)
            route, context = grant[3]
            if route:
                require(self._output() == route and not h.sound.cancel, "音箱状态已变化。")
            result = self._start(pcm, voice=True, route=route, context=context)
            return dict(h.snapshot("desktop"), result=result)

    def _start(self, payload, *, voice=False, route=None, context=None, background=None, forecast=None, compact=False,
               primary=False,through=None):
        state = self.view()
        require(not self.running and state["voice_ready" if voice else "text_ready"], state["reason"])
        cancel = threading.Event()
        client = (gpt_realtime.RealtimeTurn if voice else gpt_text.TextTurn)(cancel)
        if voice:
            client.propose=self.host.attention.options["tools"]
            client.automatic=client.propose and self.host.attention.options["direct_actions"]
        kind = "voice" if voice else "text"
        model = gpt_text.MODEL if background or compact else state[kind+"_model"]
        if background and self.host.attention.options["learning"] and state["text_model"]=="gpt-6.2-sol":
            model=state["text_model"]
        maximum = halo_core.model(kind,model)["reserve"]
        if voice:
            client.model = model
        else:
            gpt_text.configure(payload,model)
            if background:
                maximum=gpt_text.RESERVE_MICROS
                payload["max_output_tokens"]=768
                # At most 8,000 UTF-8 bytes of input, plus framing, at the
                # 30-minute write rate. Sol's total stays below the $0.03 hold.
                require(len(json.dumps(payload,ensure_ascii=False).encode())<=8000,"本次背景资料过长，已跳过。")
        ticket = self.budget.reserve(maximum, "voice" if voice else "text")
        work = dict(_empty(), id=secrets.token_hex(16), busy=True, model=model)
        if background:
            work["decision"]=background
        elif compact:
            if self.host.sound.source=="chat" and self.host.sound.cancel:
                self.host.sound.stop()
            self.read_turn=None
            work["compacting"]=True
            self.chat=work
        elif forecast:
            work=forecast
            work.update(text="",busy=True)
        elif voice:
            self.job = work
        else:
            self.chat = work
            self.prepare_read(work)
        if primary:
            self.history.start(work,payload["input"][-1]["content"],self.shared_ids())
        self.running = work, cancel, client
        args = (self.running, ticket, payload, voice, route, context, self.host.epoch,through)
        try:
            threading.Thread(target=self._execute, args=args, daemon=True, name="HaloGPT").start()
        except RuntimeError:
            self.running = None
            work.update(busy=False, error="未启动请求。")
            self.record_reply(work)
            self.budget.settle(ticket, 0)
            raise ValueError("无法启动请求。") from None
        return {"id": work["id"]}

    def _execute(self, running, ticket, payload, voice, route, context, epoch,through=None):
        h, sound = self.host, self.host.sound
        work, cancel, client = running
        stream = LivePCM() if route else None
        deadline = time.monotonic() + 39

        def guard():
            if (cancel.is_set() or self.running is not running or h.closing.is_set()
                    or h.guest or h.privacy or (voice and h.epoch != epoch)
                    or time.monotonic() >= deadline):
                raise InterruptedError()

        def on_text(delta):
            with h.lock:
                guard()
                if not (work.get("interrupted") or work.get("compacting")):work["text"] += delta

        def on_audio(chunk):
            with h.lock:
                guard()
                if stream is None or work.get("interrupted"):
                    return
                stream.feed(chunk)
                if not work["play_id"]:
                    if not h.active() or self._output() != route:
                        raise InterruptedError()
                    sound.play(0, "desktop", reply=stream)
                    work["play_id"] = sound.run_id
                elif work["play_id"] != sound.run_id or not sound.cancel:
                    raise InterruptedError()

        def timeout():
            cancel.set()
            client.close()

        watchdog = threading.Timer(39, timeout)
        watchdog.daemon = True
        amount, answer, detail, tool = None, "", "", None
        result = {}
        try:
            watchdog.start()
            with h.lock:
                guard()
                if not h.active():
                    raise InterruptedError()
                if work.get("decision") and (not h.attention.companion.allowed() or epoch!=h.epoch
                        or work["decision"][0]!=h.attention.delivery_session):
                    raise InterruptedError()
            if voice:
                result = client.run(ticket.key, payload, on_audio, context=context, on_text=on_text)
                tool=result.get("tool")
            else:
                result = client.run(ticket.key, payload, on_text)
                tool = result.get("tool")
                if result.get("blocked"):
                    work["local_only"]=True
            amount, answer = result["cost_micros"], result["text"]
        except gpt_text.TextError as exc:
            code = exc.args[0] if exc.args else None
            detail = {401:"OpenAI 未接受项目密钥。", 403:"请核对组织与项目权限。",
                      404:"该项目可能无权使用此模型。", 429:"请检查组织余额或速率限制。"}.get(code, "")
        except Exception:
            # Includes missing/invalid receipts, HTTP failures and local interruption.
            # The entire ceiling stays reserved, and fresh confirmation is required.
            pass
        finally:
            watchdog.cancel()
            if stream is not None:
                stream.finish()
            with h.lock:
                try:
                    self.budget.settle(ticket, amount)
                except ValueError:
                    self.failed = True
                error = ""
                weather_plan = None
                if self.failed or amount is None:
                    error = (detail or "请检查密钥、网络和官方余额。") + "费用未核实，已保留本轮预留额并暂停。"
                elif cancel.is_set():
                    error = "本次请求已停止。"
                elif result.get("limited"):
                    error = "本轮达到生成长度上限，已按用量结算，未执行任何操作。"
                elif voice and work.get("interrupted"):
                    answer=""
                elif work.get("compacting"):
                    import gpt_tools
                    if (tool or epoch!=h.epoch or not h.active() or not answer.strip()
                            or len(answer.encode())>4096 or gpt_tools.has_credentials(answer)):
                        error="前文没有整理好，原对话已保留。"
                elif work.get("decision"):
                    if tool or epoch!=h.epoch:
                        error="本次判断失效。"
                elif tool and voice:
                    try:
                        guard()
                        require(client.propose and h.attention.options["tools"] and self.job is work and h.active())
                        with h.life._lock:
                            answer=dialogue.apply_or_review(h.attention,work,tool,None,
                                automatic=client.automatic and time.monotonic()-h.desktop_seen<3.5)
                        if work.get("review"):
                            self.voice_until=0
                            self.monitor_seen=0
                            if work["play_id"]==sound.run_id and work["play_id"]:sound.stop()
                    except (ValueError, KeyError, TypeError, InterruptedError):
                        error="语音提议未通过安全核对，未执行。"
                elif tool and not voice:
                    try:
                        guard()
                        require(h.attention.options["tools"] and self.chat is work and h.epoch==epoch and h.active()
                                and "tools" in payload)
                        if tool["name"]=="weather":
                            import weather
                            weather_plan=weather.from_gpt(tool,payload,h)
                        else:
                            with h.life._lock:
                                answer=dialogue.apply_or_review(h.attention,work,tool,payload,
                                    automatic=h.attention.options["direct_actions"] and
                                        "action_scope" in payload["tools"][0]["parameters"]["properties"])
                    except (ValueError, KeyError, TypeError, InterruptedError):
                        answer = result.get("alternative") or "这项操作还没办成，请再说一下要处理的具体事项。"
                        work["local_only"] = True
                elif not answer:
                    error = "本次未返回可显示的回答。"
                elif (result.get("lead") and not voice and not tool and not work.get("local_only")
                      and self.chat is work and epoch==h.epoch and h.active()
                      and payload.get("text",{}).get("format",{}).get("name")=="halo_dialogue"):
                    try:
                        continuity.retain(h.attention,result["lead"],payload["input"][-1]["content"])
                    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error,OverflowError,AttributeError):
                        h.attention.companion.last_result="这次未更新成长线索。"
                if error and work["play_id"] and work["play_id"] == sound.run_id:
                    sound.stop()
                if work.get("forecast") and not cancel.is_set():
                    answer=(answer+"\n\n" if answer and not error else "")+work["forecast"]
                    if error:
                        answer+="\n"+error
                    error=""
                if (not error and work.get("local_only") and result.get("alternative")
                        and answer==result["alternative"]):
                    work["clarification"]=True
                work.update(busy=False, text="" if error else answer, error=error)
                self.running = None
                if weather_plan:
                    try:
                        weather.start(self,{"text":payload["input"][-1]["content"]},approved=weather_plan,existing=work)
                    except ValueError:
                        work.update(busy=False,text="",error="天气查询已暂停，请检查授权。")
                if work.get("decision"):
                    h.attention.companion.finish(work["decision"],work["text"])
                elif through and not error and work.get("compacting"):
                    self.history.checkpoint(through,answer,self.shared_ids())
                elif not voice:
                    self.record_reply(work)
