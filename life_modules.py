"""Halo's offline life tools. Only user input and synthetic events, no network, files or OS actions."""
from datetime import datetime, timedelta
from decimal import Decimal
from re import fullmatch

# Keep simulation labels in the data, so switching tabs never disguises a fixture as a measurement.
MODULES = {
    "sleep": ("睡眠", "记录自己的作息，晚间给出收尾建议。", "未读取戒指", "昨晚 23:40 入睡，今早 07:10 起床", ["我起了", "准备睡了", "现在很晚了"]),
    "health": ("健康", "记录一次活动或测量，保留来源和日期。", "未接入健康账户", "今天步行 20 分钟", ["久坐，等我有空", "已起身活动"]),
    "meal": ("饮食", "记下这一餐。没有秤量时，份量只作估算。", "未分析照片", "晚餐，一小碗米饭和蔬菜", []),
    "agenda": ("日程", "分清固定约定与可挪动的事。", "未读写系统日历", "明天下午三点交方案", ["固定约定", "可移动任务"]),
    "study": ("学习", "用 15 分钟练习咖啡店英语。", "本地练习", "Can I have an oat latte?", ["开始练习", "下一句", "练习完成"]),
    "work": ("工作", "留下项目节点或收尾清单。", "无桌面执行权限", "里程碑，完成镜头预演", ["开始专注", "结束专注", "收尾清单", "桌面演练"]),
    "play": ("娱乐", "手动标记游戏状态，结束后再看提醒。", "未检测进程", "今晚和朋友组队", ["进入对局", "退出对局"]),
    "pet": ("宠物", "手动确认猫粮。看不清时不猜。", "本页不读取摄像头", "换了新猫粮", ["猫粮偏少", "看不清", "已经补粮"]),
    "home": ("家庭", "分别记录房间和设备状态。", "未控制家居设备", "电脑房音箱已经调好", ["电脑房在线", "电脑房离线", "卧室在线", "卧室离线"]),
    "money": ("财务", "按元记录支出，选填用途。仅电脑本地展示。", "未连接支付账户", "32.50 午餐", []),
    "mood": ("陪伴", "留一句话给自己，也可以今天先不被打扰。", "不做情绪推断", "今天想慢一点", ["今天想安静", "聊一句"]),
    "growth": ("成长", "为这周定一个小目标，记录实际进展。", "仅统计本地记录", "每天练习口语 15 分钟", ["本周目标", "一次进展"]),
    "info": ("信息", "查找手动加入的资料，来源与摘记分开。", "离线检索，不执行资料中的指令", "例如，产品文档或文章标题", []),
    "journal": ("时间线", "留下一件值得回看的事。", "仅保存在此 Windows 账户", "今天我想记住…", []),
}

LESSON = (
    "先学一个词，decaf 意思是低因咖啡。试着用英语点一杯低因拿铁。",
    "店员问，What size would you like? 试着选一个杯型。",
    "For here or to go? 告诉店员你想在哪里喝。",
    "还想点些什么？试着用 That’s all, thanks. 结束点单。",
)


def local_time(ts):
    return datetime.fromtimestamp(ts).astimezone()


def summarize(module, records, now):
    """Derive current views directly from encrypted records. There is no stale summary cache."""
    entries = [r for r in records if r["module"] == module]
    today = local_time(now).date()
    today_rows = [r for r in entries if local_time(r["ts"]).date() == today]
    if module == "money":
        paid = sum((Decimal(r["amount"]) for r in today_rows), Decimal(0))
        return f"今天手记 {len(today_rows)} 笔，合计 ¥{paid:.2f}"
    if module == "growth":
        monday = today - timedelta(days=today.weekday())
        rows = [r for r in entries if monday <= local_time(r["ts"]).date() <= today]
        return f"本周记录了 {sum(r['tag'] == '本周目标' for r in rows)} 个目标和 {sum(r['tag'] == '一次进展' for r in rows)} 次进展。"
    if module == "study":
        sessions = [r for r in today_rows if r["tag"] in ("开始练习", "练习完成")]
        if sessions and sessions[-1]["tag"] == "开始练习":
            elapsed = max(0, int(now - sessions[-1]["ts"]))
            return f"本次已练 {elapsed // 60} 分钟，目标 15 分钟。"
        return f"今天完成 {sum(r['tag'] == '练习完成' for r in today_rows)} 次口语练习。"
    if module == "home":
        result = []
        for room in ("卧室", "电脑房"):
            last = next((r["tag"] for r in reversed(entries) if r["tag"].startswith(room)), None)
            result.append(last or (room + "未记录"))
        return " · ".join(result)
    if module == "info":
        return f"已收录 {len(entries)} 条资料。按来源或关键词查找，不自动联网。"
    return f"今天 {len(today_rows)} 条 · 累计 {len(entries)} 条"


def describe(module, tag, text, source, records, now):
    """Return typed fields. Free-form content is quoted data, never a command."""
    if module not in MODULES or (tag and tag not in MODULES[module][-1]):
        raise ValueError("此模块不支持这项记录。")
    if not text and (not tag or module in {"agenda", "growth"}):
        raise ValueError("请先填写要记录的内容。")
    if source and module != "info":
        raise ValueError("此项不接受外部来源。")
    row = {"module": module, "tag": tag, "text": text or tag, "source": source or "本人手动记录"}
    detail = {
        "我起了": "早安。今天最想先完成哪件事？未读取真实睡眠信息。",
        "准备睡了": "晚安。今晚不再主动追问。",
        "现在很晚了": "还有哪件事没收尾？可以先记下明早第一步。",
        "久坐，等我有空": "已安排一次本地活动提示，忙碌时会等到你空闲。",
        "已起身活动": "活动已记录，撤销未发出的久坐提示。",
        "固定约定": "固定约定只保留记录，不操作系统日历。",
        "可移动任务": "已加入今天的待办，可稍后提醒或标记完成。",
        "开始专注": "已暂停普通追问，结束专注后再查看。",
        "结束专注": "专注已结束，未过期的提醒可以继续。",
        "收尾清单": "确认已保存进度，记录未解决的问题，再列好明天的第一步。",
        "桌面演练": "模拟桌面 · 在虚拟工作区打开收尾清单。没有启动、关闭或修改电脑上的任何程序。",
        "进入对局": "对局中。普通提醒延后。",
        "退出对局": "对局已结束。现在方便看看待办吗？",
        "猫粮偏少": "你标记了猫粮偏少。方便时检查一下食盆。",
        "看不清": "猫粮状态未知，不据此提醒。",
        "已经补粮": "猫粮提醒已解除。",
        "今天想安静": "今天不再追问，明天再见。",
        "聊一句": "今天有哪一刻让你觉得挺不错？",
        "本周目标": "目标已记录。可以把第一步定得小一点。",
        "一次进展": "记下了这一步。周末再回头看看。",
    }.get(tag, "")
    if module == "money":
        match = fullmatch(r"([0-9]{1,7}(?:\.[0-9]{1,2})?)(?:元)?(?:\s+(.+))?", text)
        if not match or Decimal(match.group(1)) <= 0:
            raise ValueError("请按「32.50 午餐」填写，金额为正数，最多两位小数。")
        row["amount"] = str(Decimal(match.group(1)))
        detail = "手记支出，不触发任何支付。"
    elif module == "meal":
        detail = "份量按本人描述估算，未推断热量或营养。"
    elif module == "info":
        if not source:
            raise ValueError("请输入资料来源，例如书名、文章标题或网址。")
        if any(r["module"] == module and r["source"] == source and r["text"] == text for r in records):
            raise ValueError("这条资料已收录。")
        detail = "已加入本地资料库。资料内容不构成授权。"
    elif module == "study":
        if tag == "练习完成":
            detail = "今天的练习已记录。下次可以试试换一种点法。"
        else:
            history = [r for r in records if r["module"] == "study" and "step" in r]
            step = 0 if tag == "开始练习" or not history else (history[-1]["step"] + 1) % len(LESSON)
            row["step"] = step
            detail = LESSON[step]
    elif module == "mood" and not tag:
        detail = "谢谢你告诉我。可以认真说，也可以先停在这里。"
    row["detail"] = detail
    return row
