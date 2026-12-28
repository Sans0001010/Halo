"""Deterministic reminders, no host, model, hardware or real time."""
from datetime import datetime
import unittest

from reminder_parse import parse_reminder, parse_when


def at(day=28, hour=12, minute=0, second=0):
    return datetime(2026, 12, day, hour, minute, second).timestamp()


class ReminderParseTests(unittest.TestCase):
    now = at(second=7)

    def check(self, sentence, title, due, repeat="once", interval=0, condition=""):
        self.assertEqual(parse_reminder(sentence, self.now),
                         dict(title=title, due=due, repeat=repeat, interval=interval, condition=condition),
                         sentence)

    def test_task_first_or_time_first_and_titles_are_inert(self):
        self.check("提醒我10分钟后喝水", "喝水", self.now+600)
        self.check("半小时之后提醒我关掉烤箱", "关掉烤箱", self.now+1800)
        self.check("请在 ２０ 分钟后，提醒我看 Halo UI。", "看 Halo UI", self.now+1200)
        self.check("一个半小时后提醒我送快递", "送快递", self.now+5400)
        self.check("一小时二十五分钟后提醒我散步", "散步", self.now+5100)
        self.check("提醒我过一刻钟站起来", "站起来", self.now+900)
        self.check("提醒我十分钟后前往会议室", "前往会议室", self.now+600)
        self.check("半小时后喊我休息", "休息", self.now+1800)
        self.check("明天下午四点通知我收快递", "收快递", at(29,16))
        self.check("明天下午三点提醒我去拿快递", "去拿快递", at(29,15))
        self.check("今天晚上十点之前如果我还没练英语，提醒我一下", "如果我还没练英语", at(hour=22))
        self.check("明天15：00提醒我核对文件", "核对文件", at(29,15))

    def test_interval_rhythm_and_weekdays_skip_weekends(self):
        self.check("每隔两个小时提醒我起来活动一下", "起来活动一下", self.now+7200, "interval", 7200)
        self.check("提醒我每半小时走走", "走走", self.now+1800, "interval", 1800)
        self.check("每隔1小时30分钟提醒我伸展", "伸展", self.now+5400, "interval", 5400)
        self.check("每天早上八点半提醒我打卡", "打卡", at(29,8,30), "daily")
        self.check("每天晚上九点一刻提醒我读书", "读书", at(hour=21,minute=15), "daily")
        self.check("工作日 14:05 提醒我看日程", "看日程", at(hour=14,minute=5), "weekdays")
        for now in (at(25,18), at(26), at(27), at(28,8)):
            plan = parse_when("每个工作日早上九点", now)
            self.assertEqual(plan, dict(due=at(28,9), repeat="weekdays", interval=0, condition=""))

    def test_conditions_and_midnight(self):
        self.check("等我打完这局提醒我练英语", "练英语", self.now, condition="game_end")
        self.check("这把游戏结束后，提醒我喝水", "喝水", self.now, condition="game_end")
        self.check("等我有空提醒我整理材料", "整理材料", self.now, condition="idle")
        self.check("凌晨十二点还在用电脑提醒我睡觉", "睡觉", at(29,0), condition="at_pc")
        self.check("今晚十一点如果我还在电脑前提醒我休息", "休息", at(hour=23), condition="at_pc")
        self.check("今晚十二点提醒我睡觉", "睡觉", at(29,0))
        self.check("明天凌晨十二点半提醒我关灯", "关灯", at(29,0,30))

    def test_time_only_follow_up_and_local_calendar(self):
        prompt = parse_reminder("提醒我 数学作业", self.now)
        self.assertEqual(prompt["title"], "数学作业")
        self.assertIn("clarify", prompt)
        for text, due in (("10分钟以后", self.now+600), ("明早七点", at(29,7)),
                          ("今天下午三点三刻", at(hour=15,minute=45)), ("明晚九点", at(29,21)),
                          ("下周一 09:30", datetime(2027,1,4,9,30).timestamp()),
                          ("2027年1月1日 14:30", datetime(2027,1,1,14,30).timestamp())):
            self.assertEqual(parse_when(text, self.now),
                             dict(due=due, repeat="once", interval=0, condition=""), text)
            self.assertIsNone(parse_reminder(text, self.now))
        self.assertEqual(parse_when("等我打完这局", self.now)["condition"], "game_end")
        self.assertIsNone(parse_when("今天有什么安排", self.now))

    def test_no_silent_reschedule_or_ambiguous_time(self):
        for text in ("提醒我", "提醒我一下", "工作日提醒我喝水", "明天提醒我买水",
                     "今天上午九点提醒我喝水", "明天三点提醒我看书", "提醒我明天 24:00 起床",
                     "今天下午三点提醒我明天 15:00 取快递", "提醒我晚上八点和九点散步",
                     "提醒我晚上九点或十点看书", "今天 12:00 提醒我吃饭", "0分钟后提醒我站起来",
                     "凌晨十二点之前提醒我一下", "每天提醒我看书", "2027年2月29日 12:30 提醒我看书",
                     "明天 15:61 提醒我取件", "十分钟后提醒我看书再提醒我写字",
                     "明天 12:00 提醒我" + "人"*101):
            result = parse_reminder(text, self.now)
            self.assertIsNotNone(result, text)
            self.assertIn("clarify", result, text)
            self.assertNotIn("due", result)
        self.assertIn("clarify", parse_when("今天早上八点", self.now))
        self.assertIn("clarify", parse_when("三点", self.now))

    def test_existing_commands_and_ordinary_conversation_pass_through(self):
        for text in (None, "", "今天别催", "今天别提醒我了", "稍后", "稍后提醒",
                     "10分钟后再叫我", "十分钟后再叫我", "5 分钟后再提醒我！", "20分钟后提醒我",
                     "你好", "不要提醒我喝水", "她常提醒我运动", "明天有什么安排", "添加任务 看书"):
            self.assertIsNone(parse_reminder(text, self.now), text)
        self.assertIsNone(parse_when("稍后", self.now))
