"""Offline Chinese reminder grammar. It returns data, never executes the title."""
from datetime import datetime, timedelta
import re
import unicodedata


_NUM = r"(?:[0-9]{1,6}|[零〇一二两三四五六七八九十百千]{1,8})"
_DIGITS = dict(zip("零一二三四五六七八九", range(10)), 两=2, 〇=0)
_UNITS = {"十":10, "百":100, "千":1000}
_TRIM = " \t\r\n，,。.!！?？;；:："
_ASK_TIME = "希望什么时候提醒？可以说「十分钟后」或「明天下午三点」。"
_ASK_ONE = "请只给一个明确的提醒时间，例如「明天 15:00」。"
_ASK_ITEM = "需要提醒你做什么？请把时间和事项一起告诉我。"
_EXPIRED = "这个时间已经过了。请再给一个将来的日期和时间。"

_MARK = re.compile(r"提醒(?:一下)?我(?:一下)?|叫我|喊我|通知我")
_LEGACY = re.compile(r"(?:[1-9][0-9]{0,2}分钟后(?:再)?(?:叫我|提醒我)|十分钟后再叫我|今天别提醒我了)")
_REQUEST = re.compile(r"^(?:(?:请|麻烦|能不能|帮我|帮忙|记得|到时候|给我|你)(?:你|帮我)?[，, ]*){1,3}")
_GAME = re.compile(r"(?:等(?:到)?|在)?(?:我)?(?:打完(?:这|本|当前)一?[局把盘](?:游戏)?|"
                   r"(?:这|本|当前)一?[局把盘](?:游戏)?(?:打完|结束)|游戏结束|退出游戏)(?:以后|之后|后|时)?")
_IDLE = re.compile(r"(?:等(?:到)?|在)?(?:我|电脑)?(?:空闲(?:下来)?|有空|忙完|闲下来)(?:了|的时候|之后|时|后)?")
_PC = re.compile(r"(?:如果|要是|若)?(?:我)?(?:还|仍然|仍)?(?:在(?:用|使用|玩)电脑|在电脑前|没关电脑)(?:的话|时)?")
_DURATION = (rf"(?:半个?小时|{_NUM}(?:个)?半小时|{_NUM}(?:个)?(?:小时|钟头)(?:半|{_NUM}分钟)?|"
             rf"{_NUM}(?:分钟|秒钟?|刻钟|天))")
_REL = re.compile(rf"(?:(?P<every>每隔|每)(?P<period>{_DURATION}|小时|分钟)|"
                  rf"(?:再)?(?P<delay>{_DURATION})(?:之后|以后|过后|后)|过(?P<in>{_DURATION}))")
_DAY = (r"(?:大后天|后天|明天|今天|(?:本|这|下)?(?:周|星期)[一二三四五六日天]|"
        r"(?:[0-9]{4}年)?[0-9]{1,2}月[0-9]{1,2}[日号]|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2})")
_PART = r"(?:凌晨|清晨|早晨|早上|上午|中午|下午|傍晚|晚上|夜里|深夜|早|晚)"
_CLOCK = re.compile(
    rf"(?P<repeat>每个工作日|工作日|周一(?:到|至)周五|每天|每日|天天)?"
    rf"(?:(?P<day>{_DAY})(?P<part>{_PART})?|(?P<short>[今明][早晚])|(?P<only>{_PART}))?"
    rf"(?P<h>{_NUM})(?:(?:点钟?|时)(?P<m>三刻|一刻|半|{_NUM}分?)?|:(?P<digital>[0-9]{{2}}))")
_PARTIAL = re.compile(rf"(?:每天|每个工作日|工作日|每日|天天|{_DAY}|[今明][早晚]|{_PART}|"
                      rf"待会儿?|一会儿?|过会儿?|晚点|稍后|有时间|{_DURATION})")
_ENDING = re.compile(r"^(?:之前|以前|的时候|整|准时|再|就|吧|都|请|帮我|记得|到时|[，, ])+")
_AMBIGUOUS = re.compile(r"^(?:左右|前后|以前|以后|之后|或者|还是|或|之前|以内|多钟|[:.0-9]|"
                       r"(?:到|至|和|、)(?=[早晚中上下午凌天今明后0-9零一二两三四五六七八九十]))")


def _number(word):
    if word.isascii():
        return int(word)
    if not any(c in _UNITS for c in word):
        return int("".join(str(_DIGITS[c]) for c in word))
    total, current, place = 0, None, 10000
    for c in word:
        if c in _DIGITS:
            if current not in (None, 0):
                raise ValueError()
            current = _DIGITS[c]
        else:
            unit = _UNITS[c]
            if unit >= place or (current is None and (total or unit != 10)):
                raise ValueError()
            total += (1 if current is None else current) * unit
            current, place = None, unit
    return total + (current or 0)


def _seconds(span):
    span = span.replace("个", "").replace("钟头", "小时")
    if span in ("小时", "分钟"):
        return 3600 if span == "小时" else 60
    if "小时" in span:
        hours, tail = span.split("小时")
        half = hours.endswith("半") or tail == "半"
        hours = hours.removesuffix("半")
        minutes = 30 if half else _number(tail[:-2]) if tail else 0
        return (_number(hours) if hours else 0)*3600 + minutes*60
    for unit, scale in (("分钟",60), ("秒钟",1), ("秒",1), ("刻钟",900), ("天",86400)):
        if span.endswith(unit):
            return _number(span[:-len(unit)])*scale
    raise ValueError()


def _plan(due, repeat="once", interval=0, condition=""):
    return dict(due=float(due), repeat=repeat, interval=interval, condition=condition)


def _date(day, now):
    if not day:
        return now
    offsets = {"今天":0, "明天":1, "后天":2, "大后天":3}
    if day in offsets:
        return now + timedelta(days=offsets[day])
    if "周" in day or "星期" in day:
        delta = "一二三四五六日".index(day[-1].replace("天", "日")) - now.weekday()
        if day.startswith("下") or (delta < 0 and not day.startswith(("本", "这"))):
            delta += 7
        return now + timedelta(days=delta)
    numbers = [int(n) for n in re.findall(r"[0-9]+", day)]
    return now.replace(year=numbers[0] if len(numbers) == 3 else now.year,
                       month=numbers[-2], day=numbers[-1])


def _clock(match, now):
    current = datetime.fromtimestamp(now)
    day = match["day"]
    part = match["part"] or match["only"]
    if match["short"]:
        day, part = match["short"][0]+"天", match["short"][1]
    repeat = "once"
    if match["repeat"]:
        if day:
            return {"clarify":_ASK_ONE}
        repeat = "daily" if match["repeat"] in ("每天","每日","天天") else "weekdays"
    hour = _number(match["h"])
    m = match["m"]
    if m in ("半","一刻","三刻"):
        minute = {"半":30,"一刻":15,"三刻":45}[m]
    else:
        minute = _number(m.removesuffix("分")) if m else int(match["digital"] or 0)
    if not (0 <= minute <= 59 and 0 <= hour <= 23):
        return {"clarify":"时间无效。请按 24 小时制重新填写，例如「明天 15:30」。"}
    date = _date(day, current)
    if part in ("下午","晚上","夜里","傍晚","深夜","晚"):
        if hour == 12 and part in ("晚上","夜里","深夜","晚"):
            date += timedelta(days=1)
            hour = 0
        elif 1 <= hour < 12:
            hour += 12
        elif hour < 12:
            return {"clarify":_ASK_ONE}
    elif part == "中午":
        if hour in (1,2):
            hour += 12
        if not 11 <= hour <= 14:
            return {"clarify":_ASK_ONE}
    elif part:
        if part == "凌晨" and hour == 12:
            hour = 0
        elif hour >= 12:
            return {"clarify":_ASK_ONE}
    elif not match["digital"] and 1 <= hour <= 12:
        return {"clarify":"是上午还是下午？请补充时段，或用 24 小时制表示。"}
    due = date.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if repeat != "once" or (not day and hour == 0 and part == "凌晨"):
        while due <= current or (repeat == "weekdays" and due.weekday() >= 5):
            due += timedelta(days=1)
    if due <= current:
        return {"clarify":_EXPIRED}
    # Never let the OS normalize a skipped clock time into a different reminder.
    if (datetime.fromtimestamp(due.timestamp()) != due or
            due.replace(fold=0).timestamp() != due.replace(fold=1).timestamp()):
        return {"clarify":"该时间遇到本地时钟切换，请换一个时间。"}
    return _plan(due.timestamp(), repeat)


def _input(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 512:
        return ""
    return unicodedata.normalize("NFKC", text).strip(_TRIM)


def _tail(text):
    return _ENDING.sub("", text).strip(_TRIM)


def _more_time(text):
    compact = "".join(text.split())
    return _CLOCK.match(compact) or _REL.match(compact)


def _read_when(text, now):
    """Consume one time phrase, keeping spaces inside a subsequent task title."""
    source = re.sub(r"^(?:在|等到|到)(?=.+)", "", text.strip(_TRIM))
    positions = [i for i, c in enumerate(source) if not c.isspace()]
    compact = "".join(source[i] for i in positions)
    try:
        if m := _GAME.match(compact):
            result = _plan(now, condition="game_end")
        elif m := _IDLE.match(compact):
            result = _plan(now, condition="idle")
        elif m := _REL.match(compact):
            seconds = _seconds(m["period"] or m["delay"] or m["in"])
            if not seconds:
                result = {"clarify":"请给出大于零的提醒间隔。"}
            elif m["every"]:
                result = _plan(now+seconds, "interval", seconds)
            else:
                result = _plan(now+seconds)
        elif m := _CLOCK.match(compact):
            result = _clock(m, now)
        elif m := _PARTIAL.match(compact):
            result = {"clarify":_ASK_TIME}
        else:
            return None, text
    except (OverflowError, OSError, ValueError):
        result = {"clarify":"日期或时间无效，请重新核对。"}
    rest = _tail(source[positions[m.end()-1]+1:])
    if "due" in result and not result["condition"]:
        for pattern, condition in ((_PC,"at_pc"), (_GAME,"game_end"), (_IDLE,"idle")):
            if extra := pattern.match(rest):
                result["condition"] = condition
                rest = _tail(rest[extra.end():])
                break
    return result, rest


def parse_when(text: str, now: float) -> dict | None:
    """A time-only follow-up for a previously named task. No conversation state."""
    source = _input(text)
    if source in ("稍后", "晚点", "过会儿", "今天别催"):
        return None
    result, rest = _read_when(source, now)
    if not rest:
        return result
    if result and (_AMBIGUOUS.match(rest) or _more_time(rest)):
        return {"clarify":_ASK_ONE}
    return None


def parse_reminder(text: str, now: float) -> dict | None:
    """Recognize explicit reminders only. Other commands stay with the Life router."""
    msg = _input(text)
    if not msg or _LEGACY.fullmatch(re.sub(r"[\s,，。.!?！？]", "", msg)):
        return None
    marker = _MARK.search(msg)
    if not marker:
        return None
    before = _REQUEST.sub("", msg[:marker.start()].strip(_TRIM))
    after = msg[marker.end():].strip(_TRIM)
    if re.search(r"别|不要|取消|不必|不用|无需|不再|不要再", before):
        return None
    if _MARK.search(after):
        return {"clarify":_ASK_ONE}
    if before:
        plan, rest = _read_when(before, now)
        if plan is None:
            if not re.match(r"每|下周|周末|早些|明年|下午|晚上|今晚|明天|等我|[0-9]", before):
                return None
            plan, rest = {"clarify":_ASK_TIME}, ""
        title = after
        if _more_time(after):
            return {"clarify":_ASK_ONE}
        if rest and re.fullmatch(r"(?:如果|若|要是)(?:我)?(?:还|仍然)?没(?:有)?[^,，]+", rest):
            # This qualifier is reminder text only. No claim of sensing the activity.
            title = rest + ("，" + after if after else "")
        elif rest:
            plan = {"clarify":_ASK_ONE}
    else:
        plan, title = _read_when(after, now)
        if plan is None:
            if marker.group() in ("叫我", "喊我"):
                return None
            plan = {"clarify":_ASK_TIME}
        elif _AMBIGUOUS.match(title) or _more_time(title):
            return {"clarify":_ASK_ONE}
    title = title.strip(_TRIM)
    if not title or title in ("一下","一下吧","什么","干什么","做什么","吧","好吗","可以吗"):
        if "due" in plan:
            return {"clarify":"需要提醒你做什么？", "waiting_for_item":plan}
        return {"clarify":_ASK_ITEM}
    if len(title) > 100 or not title.isprintable():
        return {"clarify":"请把提醒事项写成一行，最多 100 个字。"}
    return {"title":title, **plan}
