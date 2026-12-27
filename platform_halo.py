"""M6 desktop model. All writes target a separate, per-profile exercise store."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import threading
import time

from platform_extensions import ROOT, VERSIONS, evaluate, run_release, sample, scan, simulate_skill
from platform_policy import Ledger, check, digest, exercise_guard, fields, integer
from storage import Store


def initial():
    return {"plugins": {}, "budget": Ledger().data, "release": "base", "previous": None,
            "last": None, "audit": [], "guard": [], "skills": [], "trace": []}


def stamped():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Platform:
    def __init__(self, folder: Path, *, catalog_dir=None, clock=time.monotonic):
        self.lock = threading.RLock()
        self.clock = clock
        self.store = Store(Path(folder) / "platform.sqlite3")
        self.catalog, self.rejected = scan(Path(catalog_dir) if catalog_dir else ROOT / "extensions")
        self.state = self.store.load() or initial()
        self.review = None
        self.expiry = 0

    def invalidate(self):
        with self.lock:
            self.review = None
            self.expiry = 0

    def _entries(self):
        rows = []
        for name, versions in self.catalog.items():
            entry = self.state["plugins"].get(name)
            active = entry and versions.get(entry["key"])
            rows.append({
                "id": name, "versions": [dict(key=k, **v) for k, v in versions.items()],
                "entry": entry, "valid": bool(active), "can_revert": bool(
                    entry and entry.get("previous") in versions)})
        return rows

    def view(self, role):
        if role != "desktop":
            return {}
        with self.lock:
            if self.expiry <= self.clock():
                self.invalidate()
            d = self.state
            last = d["last"]
            if last and last["status"] == "review" and self.review is None:
                last = dict(last, status="expired", reason="核准已过期，请重新检查候选版本。")
            return deepcopy(dict(
                sandbox=True, api="1.0", rejected=self.rejected, catalog=self._entries(),
                budget=Ledger(d["budget"]).view(), guard=d["guard"], skills=d["skills"],
                trace=d["trace"], current=VERSIONS[d["release"]]["name"],
                previous=VERSIONS[d["previous"]]["name"] if d["previous"] else None,
                review=self.review, latest=last, history=self._log(d)[:6]))

    @staticmethod
    def _log(d):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
        return [item for item in d["audit"] if item["at"] > cutoff][:20]

    def act(self, action: str, data: dict, role: str):
        check(role == "desktop", "仅允许本机控制台进行演练。")
        check(type(action) is str and type(data) is dict)
        with self.lock:
            # Keep both the in-memory state and durable last-known-good pointer atomic.
            draft = deepcopy(self.state)
            try:
                message = self._operate(action, data, draft)
                draft["audit"].insert(0, {"at": stamped(), "what": message})
                draft["audit"] = self._log(draft)
                self.store.save(draft)
            except (KeyError, TypeError, IndexError, OverflowError) as exc:
                raise ValueError("无法识别此演练请求。") from exc
            self.state = draft
            return {"message": message}

    def _operate(self, action, data, d):
        if action == "guard":
            fields(data)
            d["guard"] = exercise_guard()
            return "核准策略自检通过。未向外部执行任何动作。"
        if action == "skill":
            data = {"effect": "card", **data}
            fields(data, "engine", "threshold", "cooldown", "cancel", "effect")
            d["trace"] = simulate_skill(**data)
            d["skills"] = [data.copy()] + d["skills"][:4]
            return "技能已在合成事件上演练。"
        if action == "skill_back":
            fields(data)
            check(len(d["skills"]) > 1, "暂无更早的技能版本。")
            d["skills"] = d["skills"][1:]
            d["trace"] = simulate_skill(**d["skills"][0])
            return "已回到上一版模拟技能。"
        if action.startswith("extension_"):
            return self._plugin(action[10:], data, d)
        if action.startswith("budget_"):
            return self._budget(action[7:], data, d)
        if action.startswith("release_"):
            return self._release(action[8:], data, d)
        raise ValueError("未提供这种操作。")

    def _plugin(self, op, data, d):
        name = data.get("id")
        check(type(name) is str and name in self.catalog, "未找到兼容插件。")
        versions = self.catalog[name]
        current = d["plugins"].get(name)
        extra = {"install": ["key"], "test": ["scene"], "configure": ["threshold"]}
        fields(data, "id", *extra.get(op, []))
        if op == "install":
            key = data["key"]
            check(type(key) is str and key in versions, "请重新核对插件版本及权限。")
            previous = current["key"] if current else None
            check(key != previous or not current["granted"], "此版本已获准。")
            manifest = versions[key]
            d["plugins"][name] = dict(key=key, previous=previous if key != previous else None,
                                      enabled=False, granted=True, threshold=manifest["threshold"], result=None)
            return "已在本地演练区登记此声明。插件仍处于停用状态。"
        check(current is not None, "请先登记示例。")
        if op == "uninstall":
            d["plugins"].pop(name)
            return "演练登记已撤销，原始清单保留。"
        if op == "revoke":
            current.update(enabled=False, granted=False, result=None, previous=None)
            return "已停用并撤回本插件的全部模拟授权。"
        if op == "disable":
            current.update(enabled=False, result=None)
            return "插件已停用。"
        check(current["granted"], "演练授权已撤回，请先核对版本后重新登记。")
        if op == "rollback":
            prior = current["previous"]
            check(prior in versions, "旧版清单已不可用。")
            current.update(key=prior, previous=None, enabled=False, result=None,
                           threshold=versions[prior]["threshold"])
            return "已回到上次登记的版本，请核实后启用。"
        manifest = versions.get(current["key"])
        check(manifest and digest(manifest) == current["key"], "清单已变化，请重新核对后登记。")
        if op == "enable":
            current["enabled"] = True
            return "已启用演练插件，仅接收合成样例。"
        if op == "configure":
            check(manifest["engine"] == "food-tile.v1")
            current.update(threshold=integer(data["threshold"], 10, 60), result=None)
            return "已设置模拟猫碗的偏少阈值。"
        if op == "test":
            check(current["enabled"], "请先启用示例。")
            current["result"] = sample(manifest, current["threshold"], data["scene"])
            return "独立进程已返回模拟结果。"
        raise ValueError("此插件动作未开放。")

    @staticmethod
    def _budget(op, data, d):
        ledger = Ledger(d["budget"])
        if op == "setup":
            fields(data, "remaining", "fresh", "paused", "development", "research", "month_limit")
            ledger.configure(**data)
            return "已更新演练假设。实际付费和自动开发仍关闭。"
        if op == "schedule":
            fields(data, "development", "research")
            ledger.schedule(**data)
            return "已暂存下个模拟窗口的分配。"
        if op == "advance":
            fields(data)
            ledger.advance()
            return "新演练窗口已开启，等待新的用量读数。"
        if op == "reserve":
            fields(data, "provider", "kind", "estimate")
            check(len(ledger.data["pending"]) < 8, "请先结算现有演练预留。")
            ledger.reserve(**data, key=secrets.token_hex(8))
            return "已预留演练额度，没有实际开销。"
        if op == "settle":
            fields(data, "key", "actual")
            ledger.settle(**data)
            return "模拟支出已结算，没有真实交易。"
        raise ValueError("此预算动作未开放。")

    def _release(self, op, data, d):
        if op == "check":
            fields(data, "candidate")
            self.invalidate()
            report = evaluate(d["release"], data["candidate"])
            report.update(version=VERSIONS[report["candidate"]]["name"],
                          source=VERSIONS[d["release"]]["name"], status="review" if report["eligible"] else "blocked")
            if report["eligible"]:
                self.review = dict(report, ticket=secrets.token_hex(16), fingerprint=digest(report))
                self.expiry = self.clock() + 120
            d["last"] = report
            return report["reason"]
        if op == "rollback":
            fields(data, "current")
            self.invalidate()
            check(data["current"] == VERSIONS[d["release"]]["name"] and d["previous"] in VERSIONS,
                  "回退点不存在或版本已改变。")
            check(run_release(d["previous"], "boot"), "旧版本未通过恢复检查，保持当前版本。")
            d["release"], d["previous"] = d["previous"], None
            d["last"] = {"status": "restored", "reason": "已手动恢复上一版演练规则。"}
            return d["last"]["reason"]
        fields(data, "ticket", "fingerprint")
        check(op in ("approve", "reject"), "此版本动作未开放。")
        pending, deadline = self.review, self.expiry
        self.invalidate()
        check(pending and self.clock() < deadline and pending["before"] == d["release"]
              and data["ticket"] == pending["ticket"]
              and data["fingerprint"] == pending["fingerprint"] == digest(d["last"]),
              "演练核准已失效或版本变化。请重新测试。")
        report = d["last"]
        if op == "reject":
            report.update(reason="已拒绝切换，演练版本保持不变。", status="rejected")
            return report["reason"]
        old, candidate = d["release"], pending["candidate"]
        check(digest([VERSIONS[old], VERSIONS[candidate]]) == pending["release_digest"],
              "演练规则已变化，旧核准已失效。")
        # Durable pointer is untouched until the candidate passes the boot check.
        check(run_release(old, "boot"), "原回退点不可用，已停止。")
        d["release"] = candidate
        try:
            ok = run_release(candidate, "boot")
        except ValueError:
            ok = False
        if not ok:
            d["release"] = old
            report.update(reason="新版未通过启动或待办恢复检查，已自动回退并保留旧版。", status="rolled_back")
        else:
            d["previous"] = old
            report.update(reason="已切换演练规则，保留上一版供回退。", status="approved")
        return report["reason"]
