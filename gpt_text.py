"""Single-attempt Responses API streaming with optional local action proposals."""
import http.client
import json
import socket
import ssl
import time

import gpt_tools

MODEL = "gpt-5.4-mini-2026-03-17"
RESERVE_MICROS = 30_000
MAX_OUTPUT = 1200
INSTRUCTION = (
    "你是 Halo，用户的个人 AI 管家。用自然、简洁的中文对话，必要时再分点。"
    "没有工具、文件、账户或设备访问权。禁止声称已经执行操作、发消息、开通服务或付款。"
    "不要索取密钥或密码。"
)


class TextError(Exception):
    pass


def payload(text, context, *, tools=False, memory=None, now=None, agent=False, automatic=False):
    if not isinstance(text, str) or not text.strip() or len(text) > 2048:
        raise ValueError("请输入 1 至 2048 个字。")
    if type(context) is not list or len(context) > 3:
        raise ValueError("只接受当前 GPT 对话最近三轮。")
    if type(tools) is not bool:
        raise ValueError("必须明确选择是否启用工具建议。")
    import dialogue
    instructions = (dialogue.INSTRUCTIONS if agent else gpt_tools.INSTRUCTIONS) if tools else INSTRUCTION
    messages = [{"role": "user", "content": text}]
    if tools and agent and automatic:
        instructions=dialogue.DIRECT
    if now is not None:
        instructions += "本机当前时间为 " + gpt_tools.local_clock(now) + "。"
    if selected := gpt_tools.memory_message(memory):
        instructions += gpt_tools.MEMORY_RULE
        messages.insert(0, selected)
    size = len(instructions.encode()) + sum(len(m["content"].encode()) for m in messages)
    for pair in reversed(context):
        if (type(pair) is not dict or set(pair) != {"q", "a"}
                or any(type(v) is not str or not v for v in pair.values())):
            raise ValueError("对话内容格式有误。")
        size += len((pair["q"] + pair["a"]).encode())
        if size > 16_000:
            break
        messages[0:0] = [{"role": "user", "content": pair["q"]},
                         {"role": "assistant", "content": pair["a"]}]
    if any(gpt_tools.has_credentials(m["content"]) for m in messages):
        raise ValueError("对话疑似包含凭据，已阻止发送。请新建不含密钥的对话。")
    body = dict(model=MODEL, input=messages, instructions=instructions, stream=True,
                store=False, service_tier="default", max_output_tokens=MAX_OUTPUT, reasoning={"effort": "none"})
    if tools:
        body.update(tools=gpt_tools.schemas((dialogue.DIRECT_FIELDS if automatic else dialogue.FIELDS) if agent else None), tool_choice="auto", parallel_tool_calls=False)
    return body


def receipt(response):
    if (response.get("model") != MODEL or response.get("service_tier") != "default"
            or response.get("status") != "completed" or response.get("error")
            or response.get("incomplete_details") or response.get("max_output_tokens", MAX_OUTPUT) != MAX_OUTPUT):
        raise TextError()
    u = response["usage"]
    incoming, outgoing = u["input_tokens"], u["output_tokens"]
    cached = u["input_tokens_details"]["cached_tokens"]
    total = u["total_tokens"]
    if (any(type(x) is not int for x in (incoming, outgoing, cached, total))
            or not 0 <= cached <= incoming or incoming < 1 or not 1 <= outgoing <= MAX_OUTPUT
            or total != incoming + outgoing):
        raise TextError()
    import halo_core
    try:
        cost = halo_core.call("quote", kind="text", usage=u)
    except halo_core.CoreError:
        raise TextError() from None
    if cost > RESERVE_MICROS:
        raise TextError()
    return cost


class TextTurn:
    def __init__(self, cancel):
        self.cancel = cancel
        self.conn = None

    def close(self):
        conn = self.conn
        if conn:
            try:
                if conn.sock:
                    conn.sock.shutdown(socket.SHUT_RDWR)
            except (AttributeError, OSError):
                pass
            try:
                conn.close()
            except (AttributeError, OSError):
                pass

    def run(self, key, body, on_text):
        deadline = time.monotonic() + 36
        try:
            proposals = gpt_tools.ProposalStream(body)
        except (ValueError, KeyError, TypeError, IndexError):
            raise TextError() from None

        def check():
            if self.cancel.is_set() or time.monotonic() >= deadline:
                raise InterruptedError()

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_default_certs(ssl.Purpose.SERVER_AUTH)
        conn = self.conn = http.client.HTTPSConnection("api.openai.com", timeout=12, context=ctx)
        conn.auto_open = 0  # A concurrent close must never trigger an implicit reconnect.
        conn.debuglevel = 0
        try:
            check()
            conn.connect()
            check()
            conn.request("POST", "/v1/responses", json.dumps(body).encode(),
                         {"Authorization": "Bearer "+key, "Content-Type": "application/json",
                          "Accept": "text/event-stream"})
            with conn.getresponse() as res:
                check()
                if res.status != 200:
                    raise TextError(res.status)
                count = 0
                answer = ""
                while True:
                    check()
                    line = res.readline(262145)
                    check()
                    count += len(line)
                    if not line or len(line) > 262144 or count > 2_000_000:
                        raise TextError()
                    if not line.startswith(b"data:"):
                        continue
                    event = gpt_tools.loads(line[5:])
                    kind = event["type"]
                    proposals.observe(event)
                    if kind in ("response.output_text.delta", "response.refusal.delta"):
                        part = event["delta"]
                        if type(part) is not str or len(answer) + len(part) > 16384:
                            raise TextError()
                        answer += part
                        on_text(part)
                    elif kind == "response.completed":
                        response = event["response"]
                        result = dict(text=answer.strip(), cost_micros=receipt(response))
                        try:
                            tool = proposals.finish(response)
                        except gpt_tools.NotRequested:
                            # The usage is known even if a valid call was not requested.
                            result["text"] = ("未通过本机安全核对，未执行。" if proposals.agent else
                                              "本轮建议未通过本机核对。请明确说明一件要做的事。")
                            result["blocked"] = True
                        else:
                            if tool:
                                result.update(tool=tool, text=tool["args"].get("reply","以下是待确认的建议，尚未执行。"))
                        check()
                        return result
                    elif kind in ("response.failed", "response.incomplete", "error"):
                        raise TextError()
        except (TextError, InterruptedError):
            raise
        except Exception:
            # Never copy HTTP error bodies or headers into a visible error.
            raise TextError() from None
        finally:
            self.close()
