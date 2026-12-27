"""Qt controls for the fixed offline platform simulator. No dynamic plugin UI."""
from datetime import datetime
from decimal import Decimal
import re

from PySide6.QtWidgets import QVBoxLayout
from .organizer_base import ModulePage, Tiles, button, card, choose, clear, entry, field, label, row

TABS = {"extensions": "插件与技能", "budget": "费用与额度", "safety": "权限自检", "releases": "更新演练"}
KINDS = {"development": "开发", "research": "研究", "voice": "语音", "text": "文本", "tools": "工具", "search": "搜索"}
LEVELS = {"full": "足量", "low": "偏少", "empty": "空碗", "unknown": "未知"}
QUALITY = {"clear": "清晰", "frozen": "画面冻结", "occluded": "遮挡", "shifted": "移位", "offline": "离线"}
SCENES = {"low": "偏少样本", "empty": "空碗样本", "full": "足量样本",
          "occluded": "遮挡", "frozen": "冻结", "shifted": "移位", "offline": "离线"}
CANDIDATES = {"fixed": "1.0.1 · 取消旧提醒", "broken": "1.0.2 · 启动失败", "lost_task": "1.0.3 · 任务恢复失败",
              "expanded": "1.1.0 · 请求摄像头权限", "regress": "1.1.1 · 旧缺陷重现"}


def usd(n):
    return "未设置" if n is None else "$" + f"{n/100:.2f}"


def percent(n):
    return "未知" if n is None else f"{n/100:g}%"


class PlatformPage(ModulePage):
    area = "platform"

    def __init__(self, api):
        super().__init__(api)
        self.selected = "extensions"
        self.drafts = {}
        self.tabs = {k: button(t, lambda k=k: self.switch(k)) for k, t in TABS.items()}
        self.body.addWidget(Tiles(list(self.tabs.values()), 140, 4))
        self.body.addWidget(label("本机演练   /   全部使用虚构数据，不操作真实设备、账户或文件，不对外发布。"))
        self.canvas = QVBoxLayout()
        self.canvas.setSpacing(14)
        self.body.addLayout(self.canvas)

    def reset(self):
        self.drafts.clear()
        self.selected = "extensions"
        clear(self.canvas)

    def switch(self, tab):
        self.selected = tab
        if self.view:
            self.paint_state(False)

    def paint_state(self, initial):
        for k, tab in self.tabs.items():
            tab.setObjectName("primary" if k == self.selected else "")
            tab.setCheckable(True)
            tab.setChecked(k == self.selected)
            tab.style().unpolish(tab)
            tab.style().polish(tab)
        clear(self.canvas)
        getattr(self, self.selected)()
        if self.view["history"]:
            log = card(self.canvas, "最近的演练记录")
            for item in self.view["history"]:
                at = datetime.fromisoformat(item["at"]).astimezone().strftime("%m-%d  %H:%M")
                log.addWidget(label(at + "    " + item["what"]))

    def act(self, name, args=None, reset=()):
        def result(reply):
            for key in reset:
                self.drafts.pop(key, None)
            if reset:
                self.paint_state(False)
            self.api.notice(reply.get("message", "演练已完成。"))
        self.send(name, args, result)

    def choice(self, key, title, options, value=None):
        picker = choose(title, options, self.drafts.get(key, value))
        picker.setProperty("fieldKey", key)
        picker.currentIndexChanged.connect(lambda _: self.drafts.update({key: picker.currentData()}))
        return picker

    def extensions(self):
        v = self.view
        for plugin in v["catalog"]:
            self.plugin(plugin)
        if not v["catalog"] or v["rejected"]:
            self.canvas.addWidget(label(f"已拦截 {v['rejected']} 份不兼容声明。"))
        box = card(self.canvas, "组合模拟技能")
        box.addWidget(label("每 15 秒输入一个样本。满足条件时生成演练提示，遇到取消条件则清空累计。"))
        current = v["skills"][0] if v["skills"] else {"threshold": 3, "cooldown": 90}
        options = {
            "engine": ("触发源", {"food-tile.v1": "猫粮偏少", "pulse.v1": "时钟心跳"}),
            "threshold": ("连续满足", {i: f"{i} 次" for i in range(1, 6)}),
            "effect": ("动作", {"card": "提醒卡片", "marker": "时间线标记"}),
            "cooldown": ("冷却", {30: "30 秒", 90: "90 秒", 300: "5 分钟"}),
            "cancel": ("取消条件", {"guest": "出现访客", "offline": "离线"}),
        }
        editors = {k: self.choice(k, title, pairs, current.get(k)) for k, (title, pairs) in options.items()}
        box.addWidget(Tiles([field(options[k][0], editor) for k, editor in editors.items()], 143, 5))
        save = button("保存并演练", lambda: self.act("skill", {
            k: editor.currentData() for k, editor in editors.items()}, list(editors)), "primary")
        back = button("恢复上一版", lambda: self.act("skill_back", reset=list(editors)))
        back.setEnabled(len(v["skills"]) >= 2)
        box.addLayout(row(save, back, None))
        if v["trace"]:
            box.addWidget(label("\n".join(v["trace"]), ""))

    def plugin(self, row_data):
        name, versions = row_data["id"], row_data["versions"]
        saved = row_data.get("entry") or {}
        current = next((m for m in versions if m["key"] == saved.get("key")), versions[0])
        active = bool(row_data["valid"] and saved.get("granted"))
        enabled = active and saved["enabled"]
        bowl = current["engine"] == "food-tile.v1"
        status = ("待登记" if not saved else "清单已变化" if not row_data["valid"] else
                  "已撤权" if not active else "已启用" if enabled else "已停用")
        box = card(self.canvas, f"{current['name']}   ·   v{current['version']}   /   {status}")
        box.addWidget(label(("只接收 8 × 8 合成猫碗样本，输出余量和清晰度。" if bowl else
                             "只接收模拟时钟值，输出在线状态。") + "无网络权限，不读取家庭数据。"))
        box.addWidget(label(f"{name}     {current['subscribes'][0]}   →   {current['publishes'][0]}"
                            "      ·      固定解释器，上限 800 毫秒，样本不保存。"))
        threshold = name + ".threshold"

        def call(op, **more):
            self.act("extension_" + op, dict(id=name, **more),
                     [threshold] if op in ("install", "rollback", "configure", "uninstall") else [])

        controls = []
        if active:
            controls.append(button("停用" if enabled else "启用示例",
                                   lambda: call("disable" if enabled else "enable"), "" if enabled else "primary"))
            controls.append(button("撤权", lambda: call("revoke")))
            if row_data["can_revert"]:
                controls.append(button("回退版本", lambda: call("rollback")))
        if saved:
            controls.append(button("移出演练区", lambda: call("uninstall")))
        if controls:
            box.addWidget(Tiles(controls, 137, 4))
        if enabled:
            scene = self.choice(name + ".scene", "测试输入", SCENES if bowl else {"tick": "模拟心跳"})
            box.addLayout(row((scene, 1), button("运行样例", lambda: call("test", scene=scene.currentData()), "primary")))
            if data := saved.get("result"):
                note = (f"余量{LEVELS[data['level']]}  ·  {QUALITY[data['quality']]}" if bowl else "已收到一次模拟心跳")
                box.addWidget(label(note, "subtitle"))
            if bowl:
                limit = self.choice(threshold, "偏少阈值", {i: f"{i}%" for i in range(10, 61)}, saved["threshold"])
                box.addLayout(row((label("偏少阈值"), 1), (limit, 1),
                                  button("保存阈值", lambda: call("configure", threshold=limit.currentData()))))
        choices = [m for m in versions if not active or m["key"] != current["key"]]
        if choices:
            options = {m["key"]: "v" + m["version"] + " · " + (
                "模拟猫粮" if m["engine"] == "food-tile.v1" else "模拟心跳") for m in choices}
            picker = self.choice(name + ".version", "登记版本与范围", options)
            box.addWidget(label("请先核对声明版本和模拟权限。登记或切换后默认停用。"))
            box.addLayout(row((picker, 1),
                              button("切换到此版本" if active else "同意并登记示例",
                                     lambda: call("install", key=picker.currentData()), "" if active else "primary")))

    def budget(self):
        b = self.view["budget"]
        box = card(self.canvas, f"模拟预算   /   {b['week']}")
        box.addWidget(label("实际账户未接入。周用量未知，API 月预算未设置。自动开发、研究与付费均关闭。"))
        box.addWidget(label(f"模拟周余额 {percent(b['remaining'])}     ·     开发已用 {percent(b['used']['development'])}"
                            f"     ·     研究已用 {percent(b['used']['research'])}     ·     预留 {percent(b['reserved_week'])}", ""))
        box.addWidget(label(b["weekly_status"]))
        box.addWidget(label(f"模拟月支出 {usd(sum(b['spent'].values()))} / {usd(b['month_limit'])}"
                            f"     ·     预留 {usd(b['reserved_api'])}     ·     "
                            + ("已触及 80% 预警线" if b["warning"] else "80% 时预警"), ""))
        box.addWidget(label(b["api_status"]))

        def amount(key, title, value):
            line = entry(title, 10)
            line.setProperty("fieldKey", key)
            line.setText(self.drafts.get(key, "" if value is None else f"{value/100:g}"))
            line.textEdited.connect(lambda value: self.drafts.update({key: value}))
            return line

        def money(action, amounts, extra, reset):
            data = dict(extra)
            for key, line in amounts.items():
                raw = line.text().strip()
                if not raw:
                    data[key] = None
                elif re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,2})?", raw):
                    data[key] = int(Decimal(raw) * 100)
                else:
                    self.api.notice("请输入非负数，最多两位小数。")
                    line.setFocus()
                    return
            self.act("budget_" + action, data, reset)

        fields = {"remaining": "周余额 %", "development": "开发上限 %",
                  "research": "研究上限 %", "month_limit": "月上限 USD"}
        lines = {k: amount(k, text, b.get(k, b["limits"].get(k))) for k, text in fields.items()}
        fresh = self.choice("fresh", "读数时效", {True: "读数最新", False: "读数过期"}, b["fresh"])
        paused = self.choice("paused", "开发与研究", {True: "本周暂停", False: "允许试算"}, b["paused"])
        box.addWidget(Tiles([field(fields[k], editor) for k, editor in lines.items()] +
                            [field("读数时效", fresh), field("开发与研究", paused)], 158, 3))
        reset = list(fields) + ["fresh", "paused"]
        apply = button("保存试算", lambda: money("setup", lines, {
            "fresh": fresh.currentData(), "paused": paused.currentData()}, reset), "primary")
        example = button("代入示例值", lambda: self.act("budget_setup", dict(remaining=6800, development=1000,
                         research=500, month_limit=5000, fresh=True, paused=False), reset))
        box.addLayout(row(apply, example, None))
        box.addWidget(label("周余额触及 30% 即停止。示例余额 68%，开发上限 10%，研究上限 5%，模拟月限额 50 美元。"))
        reserve = card(self.canvas, f"模拟在途预留   ·   {len(b['pending'])} 项")
        kinds = {"week.development": "周额度 · 开发", "week.research": "周额度 · 研究",
                 **{"api." + kind: "API · " + KINDS[kind] for kind in b["spent"]}}
        category = self.choice("category", "预留项目", kinds)
        estimate = amount("estimate", "份额 % 或美元", 100)

        def reserve_now():
            provider, kind = category.currentData().split(".")
            money("reserve", {"estimate": estimate}, dict(provider=provider, kind=kind), ())

        reserve.addWidget(Tiles([field("预留项目", category), field("份额 % 或美元", estimate)], 165, 2))
        reserve.addLayout(row(button("试算预留", reserve_now, "primary"), None))
        for key, item in b["pending"].items():
            n = item["estimate"]
            units = percent(n) if item["provider"] == "week" else usd(n)
            text = label(KINDS[item["kind"]] + "   ·   " + units, "")
            reserve.addLayout(row((text, 1), button("按预估结算", lambda key=key, n=n: self.act(
                "budget_settle", dict(key=key, actual=n))), button("取消预留", lambda key=key: self.act(
                    "budget_settle", dict(key=key, actual=0)))))
        next_box = card(self.canvas, "下个窗口与分类账")
        next_box.addWidget(label("    ·    ".join(KINDS[k] + " " + usd(n) for k, n in b["spent"].items())))
        next_fields = {k: amount("next_" + k, KINDS[k], n) for k, n in b["next"].items()}
        next_box.addWidget(Tiles([field("下个窗口" + KINDS[k] + " %", e) for k, e in next_fields.items()], 170, 2))
        next_reset = ["next_development", "next_research"]
        next_box.addLayout(row(button("暂存分配", lambda: money("schedule", next_fields, {}, next_reset)),
                                button("模拟进入下个窗口", lambda: self.act("budget_advance", reset=reset+next_reset)), None))

    def safety(self):
        box = card(self.canvas, "敏感动作核验   /   无真实执行端")
        box.addWidget(label("仅核准来自可信设备的机主请求。对象、参数、时效均需匹配，永久删除和付款需二次核准。"))
        for title, detail in (
            ("模拟外发", "示例联系人甲  ·  模拟信箱  ·  “下午三点确认练习时间。”  ·  无附件"),
            ("模拟付款", "演示商店  ·  25.00 元人民币  ·  回执丢失时先核实，不重复付款"),
            ("模拟删除", "模拟:/练习/示例.txt  ·  仅对虚构条目进行策略判断"),
        ):
            box.addWidget(label(title, "subtitle"))
            box.addWidget(label(detail, ""))
        box.addLayout(row(button("运行核准自检", lambda: self.act("guard"), "primary"), None))
        if self.view["guard"]:
            box.addWidget(label("\n".join(self.view["guard"]), ""))

    def releases(self):
        v = self.view
        box = card(self.canvas, "英语提醒修复   /   演练版本 v" + v["current"])
        box.addWidget(label("模拟手机离线期间完成待办，重连后又收到旧提醒。检查只在独立进程运行，不改 Halo 程序。"))
        candidate = self.choice("candidate", "候选版本", CANDIDATES)
        box.addLayout(row((candidate, 1), button("复现并检查", lambda: self.act("release_check", {
            "candidate": candidate.currentData()}), "primary")))
        if result := v["latest"]:
            if result.get("version"):
                box.addWidget(label(f"v{result['source']}   →   v{result['version']}", "subtitle"))
            box.addWidget(label(result["reason"], ""))
            if result.get("extra"):
                box.addWidget(label("候选版本请求读取摄像头画面，已拦截。"))
            if result.get("baseline") is not None:
                box.addWidget(label(f"重复提醒 {result['baseline']} 次   →   {result['reminders']} 次   ·   "
                                    f"正常提醒 {result['normal']} 次   ·   旧版恢复检查"
                                    + ("通过" if result["recovery"] else "失败")))
        if review := v["review"]:
            payload = {k: review[k] for k in ("ticket", "fingerprint")}
            box.addWidget(label("核准只对以上演练版本有效，2 分钟后失效。启动或任务恢复异常会回退。"))
            box.addLayout(row(button("拒绝", lambda: self.act("release_reject", payload)),
                              button("批准演练切换", lambda: self.act("release_approve", payload), "primary"), None))
        if v["previous"]:
            box.addLayout(row(button("手动回退到 v" + v["previous"],
                                     lambda: self.act("release_rollback", {"current": v["current"]})), None))
