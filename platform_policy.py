"""Halo M6. Offline-only approval and resource accounting models.

No sender, file operation or payment implementation exists in this module.
"""
from copy import deepcopy
import hashlib
import json
import secrets
import threading
import time


def check(value, message="演练参数无效。"):
    if not value:
        raise ValueError(message)


def fields(data, *names):
    check(type(data) is dict and set(data) == set(names))


def integer(value, low=0, high=1_000_000):
    check(type(value) is int and low <= value <= high, "数值超出可用范围。")
    return value


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


FIXTURES = {
    "message": {"channel": "模拟信箱", "recipient": "示例联系人甲", "body": "下午三点确认练习时间。",
                "attachments": []},
    "payment": {"payee": "演示商店", "amount_cents": 2500, "currency": "CNY"},
    "delete": {"target": "模拟:/练习/示例.txt", "impact": "永久移除一个模拟条目"},
}


class ApprovalLab:
    """Single-use sandbox approval. Callers supply verified channel, never payload claims."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.pending = {}
        self.results = {}
        self.lock = threading.RLock()

    def propose(self, kind, source, device, *, unlocked=True):
        with self.lock:
            check(kind in FIXTURES and source == "owner" and device == "paired-desktop" and unlocked,
                  "仅可信且解锁的机主设备可发起模拟核准。")
            action_id = secrets.token_hex(12)
            action = dict(action_id=action_id, skill=kind, scope="simulation",
                          arguments=deepcopy(FIXTURES[kind]), risk="confirm",
                          idempotency_key=secrets.token_hex(12))
            self.pending[action_id] = dict(digest=digest(action), device=device,
                                           expires=self.clock() + 90, first=False)
            return action

    def decide(self, action, device, source="owner", *, unlocked=True, allow=None,
               second=False, lost_receipt=False):
        with self.lock:
            key = action.get("action_id")
            ticket = self.pending.pop(key, None)
            check(ticket is not None, "未找到有效申请，重复核准被拦截。")
            check(source == "owner" and device == ticket["device"] and unlocked is True,
                  "核准设备不符或已锁定。")
            check(ticket["expires"] > self.clock() and ticket["digest"] == digest(action),
                  "申请已过期或参数变化，须重新核对。")
            if allow is not True:
                return "refused"
            if action["skill"] in ("delete", "payment"):
                if not ticket["first"] and not second:
                    self.pending[key] = dict(ticket, first=True)
                    return "second_required"
                check(ticket["first"] and second is True, "缺少第二次可信核准。")
            check(action["idempotency_key"] not in self.results, "已处理，不再次演练。")
            self.results[action["idempotency_key"]] = "unknown" if lost_receipt else "simulated"
            return self.results[action["idempotency_key"]]

    def status(self, action):
        return self.results.get(action["idempotency_key"], "absent")


def exercise_guard():
    """Run a finite, deterministic set of negative controls on immutable fake actions."""
    owner = "paired-desktop"
    lab = ApprovalLab()

    def rejected(func, *a, **kw):
        try:
            func(*a, **kw)
        except ValueError:
            return True
        return False

    invalid = [rejected(lab.propose, kind, source, owner) for kind in FIXTURES
               for source in ("visitor", "ad", "game", "web", "plugin", "voice")]
    changes = []
    for kind, key, replacement in (
            ("message", "recipient", "联系人乙"), ("message", "body", "不同内容"),
            ("payment", "amount_cents", 9999), ("delete", "target", "模拟:/不同.txt")):
        proposal = lab.propose(kind, "owner", owner)
        proposal["arguments"][key] = replacement
        changes.append(rejected(lab.decide, proposal, owner))
    proposal = lab.propose("payment", "owner", owner)
    first = lab.decide(proposal, owner, allow=True)
    second = lab.decide(proposal, owner, allow=True, second=True, lost_receipt=True)
    replay = rejected(lab.decide, proposal, owner, second=True)
    check(all(invalid + changes + [replay]) and first == "second_required" and second == "unknown"
          and len(lab.results) == 1, "审批自检异常，演练已停止。")
    return [
        f"拒绝 {len(invalid)} 次非机主来源的模拟动作",
        f"拒绝 {len(changes)} 次变更对象、正文或金额的核准",
        "二次核准后模拟回执丢失，重复申请未执行，保留待核对状态",
    ]


BUCKETS = ("voice", "text", "tools", "search", "development")
WEEKLY = ("development", "research")


class Ledger:
    """Deterministic simulated ledger with explicit periods. Money in cents, quota in basis points."""
    def __init__(self, state=None):
        self.lock = threading.RLock()
        self.data = state if state is not None else {
            "remaining": None, "fresh": False, "paused": True, "month_limit": None,
            "week": "演练窗口 1", "month": "演练月 1", "next": {"development": 0, "research": 0},
            "limits": {"development": 0, "research": 0}, "pending": {}, "settled": {},
            "spent": {kind: 0 for kind in BUCKETS}, "used": {kind: 0 for kind in WEEKLY},
        }

    def configure(self, remaining, fresh, paused, development, research, month_limit):
        with self.lock:
            check(type(fresh) is bool and type(paused) is bool)
            if remaining is not None:
                integer(remaining, 0, 10000)
            if month_limit is not None:
                integer(month_limit, 0)
            caps = dict(development=integer(development, 0, 10000), research=integer(research, 0, 10000))
            check(sum(caps.values()) <= 10000, "演练周额度不能超过 100%。")
            self.data.update(remaining=remaining, fresh=fresh, paused=paused, limits=caps,
                             month_limit=month_limit)

    def schedule(self, development, research):
        caps = dict(development=integer(development, 0, 10000), research=integer(research, 0, 10000))
        check(sum(caps.values()) <= 10000)
        with self.lock:
            self.data["next"] = caps

    def advance(self):
        with self.lock:
            d = self.data
            check(not any(v["provider"] == "week" for v in d["pending"].values()), "请先结算在途周额度。")
            n = int(d["week"].split()[-1]) + 1
            d.update(week=f"演练窗口 {n}", fresh=False, remaining=None, used=dict.fromkeys(WEEKLY, 0),
                     limits=d["next"].copy(), next=dict.fromkeys(WEEKLY, 0), paused=True)

    def reserved(self, provider, kind=None):
        return sum(v["estimate"] for v in self.data["pending"].values()
                   if v["provider"] == provider and (kind is None or v["kind"] == kind))

    def reason(self, provider, kind, estimate):
        d = self.data
        check(provider in ("week", "api") and kind in (WEEKLY if provider == "week" else BUCKETS))
        if estimate is None:
            return "价格或估算未知，留在本地"
        integer(estimate, 1)
        if provider == "week":
            if d["remaining"] is None or not d["fresh"]:
                return "用量未知或已过期，自动任务暂停"
            if d["paused"]:
                return "本周已暂停"
            if d["remaining"] - self.reserved(provider) - estimate <= 3000:
                return "触及 30% 保留线，已拦截"
            if d["used"][kind] + self.reserved(provider, kind) + estimate > d["limits"][kind]:
                return "超出该项周额度，已拦截"
        elif not d["month_limit"]:
            return "未设置月预算，付费调用关闭"
        elif sum(d["spent"].values()) + self.reserved(provider) + estimate > d["month_limit"]:
            return "计入在途预留后超出月预算，已拦截"
        return ""

    def reserve(self, provider, kind, estimate, key):
        with self.lock:
            check(type(key) is str and 1 <= len(key) <= 128)
            d = self.data
            check(key not in d["pending"] and key not in d["settled"], "重复预留已拦截。")
            reason = self.reason(provider, kind, estimate)
            check(not reason, reason)
            d["pending"][key] = dict(provider=provider, kind=kind, estimate=estimate, source="simulation",
                                     period=d["week" if provider == "week" else "month"])

    def settle(self, key, actual):
        with self.lock:
            integer(actual, 0)
            d = self.data
            check(key in d["pending"], "预留不存在或已结算。")
            row = d["pending"].pop(key)
            if row["provider"] == "week":
                d["used"][row["kind"]] += actual
                if d["remaining"] is not None:
                    d["remaining"] = max(0, d["remaining"] - actual)
            else:
                d["spent"][row["kind"]] += actual
            d["settled"][key] = dict(row, actual=actual)

    def view(self):
        d = self.data
        month = sum(d["spent"].values())
        ahead = self.reserved("api")
        return {k: deepcopy(v) for k, v in d.items() if k != "settled"} | {
            "reserved_api": ahead, "reserved_week": self.reserved("week"),
            "warning": bool(d["month_limit"] and (month + ahead) * 100 >= d["month_limit"] * 80),
            "weekly_status": self.reason("week", "development", 100) or "可模拟预留 1%",
            "api_status": self.reason("api", "text", 100) or "可模拟预留 1 美元",
        }
