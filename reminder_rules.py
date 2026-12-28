"""Local intent and calendar math. The only effects here are drafts and Halo tasks."""
from datetime import datetime, timedelta
import re

REMEMBER = re.compile(r"^(?:请|麻烦)?(?:帮我|替我)?(?:记住|长期记住|记一下我的偏好|记下我的偏好)[，,：: ]*(.+?)\s*$")
RECALL = re.compile(r"^(?:请|你)?(?:还)?(?:记得我|记住了什么|记得什么|记住了哪些|有哪些记忆|我的长期记忆|查看记忆|回忆一下|查记忆|搜索记忆|查找记忆|你记得)(.*)")
SECRET = re.compile(r"(?i)sk-[a-z0-9_-]{8,}|密钥|密码|验证码|身份证|银行卡|信用卡|助记词|authorization\s*[:：]|bearer\s+\S+")
TIME = re.compile(r"提醒(?:一下)?我|叫我|喊我|通知我")
LATER_ONLY = re.compile(r"^(?:稍后提醒|十分钟后再叫我|[1-9]\d{0,2}分钟后(?:再)?(?:叫我|提醒我|开始))$")


def assistant_command(text):
    if not isinstance(text, str):
        return False
    text = text.strip()
    if not text:
        return False
    if REMEMBER.fullmatch(text) or RECALL.fullmatch(text):
        return True
    if LATER_ONLY.fullmatch(re.sub(r"[。？！.!?，, ]", "", text)):
        return False
    if text in ("今天别催", "今天别提醒我了", "今天不催", "恢复提醒", "今天有什么安排？"):
        return text == "恢复提醒"
    if not TIME.search(text) or text.startswith(("添加任务", "添加待办", "记个待办")):
        return False
    from reminder_parse import parse_reminder
    return parse_reminder(text, datetime.now().timestamp()) is not None


def next_date(task, after):
    """Preserve the original local wall time for daily/weekday recurrences."""
    repeat = task.get("repeat", "once")
    if repeat == "once":
        return None
    anchor = task["anchor"]
    if repeat == "interval":
        interval = task["interval"]
        return anchor + max(0, int((after-anchor)//interval)+1)*interval
    start = datetime.fromtimestamp(anchor)
    day = max(start.date(), datetime.fromtimestamp(after).date())
    for _ in range(9):
        value = datetime.combine(day, start.time()).timestamp()
        if value > after and (repeat != "weekdays" or day.weekday() < 5):
            return value
        day += timedelta(days=1)
    return None


def roll(task, after):
    due = next_date(task, after)
    if due is None:
        return False
    task.update(due=due, occurrence=due, attempts=0, state="pending", outstanding=None, next_cycle=None,
                reminder="", version=task["version"]+1, done_at=None)
    return True


def summary(plan):
    due = datetime.fromtimestamp(plan["due"])
    stamp = due.strftime("%m 月 %d 日 %H:%M:%S" if due.second else "%m 月 %d 日 %H:%M")
    repeat, seconds = plan.get("repeat", "once"), plan.get("interval", 0)
    if repeat == "interval":
        span = (f"{seconds//3600} 小时" if seconds % 3600 == 0 else
                f"{seconds//60} 分钟" if seconds % 60 == 0 else f"{seconds} 秒")
        stamp += " 起，每隔 " + span
    if repeat in ("daily", "weekdays"):
        stamp = ("每天 " if repeat == "daily" else "周一至周五 ") + due.strftime("%H:%M") + "，首次 " + stamp
    condition = plan.get("condition", "")
    if condition == "game_end":
        stamp = "检测到游戏退到后台或退出，且恢复空闲时"
    elif condition == "idle":
        stamp = "下一次结束忙碌、方便聊天时"
    elif condition == "at_pc":
        stamp += " 如果你仍在电脑前"
    return f"{stamp}，提醒你「{plan['title']}」。"


def create(life, d, plan, now):
    title = plan["title"]
    if SECRET.search(title):
        raise ValueError("提醒不保存密码、密钥或验证码。")
    if plan["condition"] and not d.get("assistant", {}).get("options", {}).get("context"):
        raise ValueError("这条提醒需要在「主动提醒与记忆」中先允许本机状态判断。")
    if plan["repeat"] == "interval" and plan["interval"] < 60:
        raise ValueError("循环提醒至少间隔 1 分钟，避免频繁打扰。")
    task = life._add(d, title, now)
    task.update(plan, anchor=plan["due"], occurrence=plan["due"], desktop_only=True)
    extra = ""
    if re.match(r"^(如果|要是|若)(?:我)?(?:还|仍然)?没", title):
        extra = "我会核对今天在 Halo 标记的完成记录，其他应用里的进度需要你告诉我。"
    if not d.get("assistant",{}).get("options",{}).get("enabled", True):
        extra += "主动联系已关闭，请到「主动提醒与记忆」开启。"
    elif d["quiet"] > now and plan["due"] < d["quiet"]:
        extra += "今天别催已开启。要按时收到提醒，请先说「恢复提醒」。"
    return {"reply": "好，" + summary(plan) + extra, "id": task["id"]}
