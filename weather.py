"""Manual desktop weather requests. Location, data validation and HTTPS live in Rust."""
from uuid import uuid4
import threading
import time

import gpt_text
import halo_core
from playback import require


class Lookup:
    def close(self):
        # The caller invalidates the result. A blocking WinRT lookup has a short timeout.
        pass


def from_gpt(tool,body,host):
    import dialogue, re
    lines=dialogue.user_lines(body)
    args=dialogue.validated(tool["name"],tool["args"],lines)["args"]
    city="" if args["city"]=="local" else args["city"]
    # Location and city disclosure still require the user's weather scope.
    require(host.attention.options["weather"] and args["day"] in ("0","1","2"))
    require(not city or re.fullmatch(r"[\u3400-\u9fffA-Za-z ·-]{1,36}",city))
    require(any(re.search("天气|气温|温度|雨|晴|降水|下雪|风力|带伞|预报|穿什么|冷不冷|热不热|weather",s,re.I) for s in lines))
    require(city or host.attention.options["location"])
    return dict(city=city,day=int(args["day"]))


def start(service,p,*,approved=None,existing=None):
    host=service.host
    opt=host.attention.options
    require(opt["weather"] and not host.demo,"请在设置中允许在线天气。")
    require(approved is not None or set(p)=={"text","last","waiting","follow","day"} and type(p["text"]) is str and
            0<len(p["text"])<=160 and type(p["last"]) is str and len(p["last"])<=36
            and type(p["waiting"]) is bool and type(p["follow"]) is bool
            and type(p["day"]) is int and 0<=p["day"]<=2)
    plan=approved or halo_core.call("weather_intent",**p)
    require(plan and "city" in plan,"请说明城市和天气问题。")
    cancel=threading.Event()
    uid=existing["id"] if existing else uuid4().hex
    work=existing if existing is not None else {}
    work.update(id=uid,text="",error="",busy=True,play_id="",weather=True,city=plan["city"],day=plan["day"])
    service.chat=work
    running=service.running=(work,cancel,Lookup())
    epoch=host.epoch
    use_gpt=service.budget.view()["enabled"]

    def valid():
        current=host.attention.options
        return (not cancel.is_set() and service.running is running and epoch==host.epoch
                and not host.closing.is_set() and host.active() and not host.guest and not host.privacy
                and current["weather"] and (plan["city"] or current["location"]==opt["location"]))

    def run():
        facts,issue,card="","",None
        try:
            with host.lock:
                if not valid():
                    raise InterruptedError()
            data=halo_core.call("weather",city=plan["city"],day=plan["day"],location=opt["location"])
            facts,card=data["facts"],data["card"]
        except halo_core.CoreError as e:
            issue=str(e)
        except Exception:
            issue="天气查询中断。"
        with host.lock:
            approved=valid()
            if service.running is not running:
                return
            service.running=None
            if not approved:
                work.update(busy=False,error="已停止查询。",text="")
                service.record_reply(work)
                return
            if issue:
                work.update(text=issue,busy=False,waiting_city="城市" in issue)
                service.record_reply(work)
                return
            work.update(text=facts,busy=False,forecast=facts,card=card)
            if (use_gpt and time.monotonic()-host.desktop_seen<3.5 and service.view()["text_ready"]):
                # This single question goes to GPT. Do not add transcript, coordinates or memories.
                try:
                    prompt=("只根据以下 Open-Meteo 实况与预报回答这个人的天气问题。界面另附原始数据和来源，"
                            "给一两句自然、具体的生活建议即可。不要重复数据表、猜位置、编造逐小时信息或执行任何操作。"
                            "\n天气数据 "+facts+"\n问题 "+p["text"])
                    service._start(gpt_text.payload(prompt,[]),forecast=work)
                except ValueError:
                    work.update(text=facts,busy=False)
            service.record_reply(work)
    try:
        threading.Thread(target=run,name="HaloWeather",daemon=True).start()
    except RuntimeError:
        service.running=None
        work.update(busy=False,error="暂时无法查询天气。")
        raise ValueError("暂时无法查询天气。") from None
    return {"id":uid}
