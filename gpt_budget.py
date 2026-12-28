"""Local GPT admission control. All amounts are integer micro-USD.

The host alone supplies the request ceiling and reads the key. Confirmation is a
short-lived user observation, never an account lookup, charge or top-up.
"""
from calendar import monthrange
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import re
import secrets
import sqlite3

from storage import protect


USD = 1_000_000
FIRST_MONTH = "2026-12"
WITNESS_SECONDS = 600
HOLD_SECONDS = 60  # The transport must stop within 45 seconds.
KINDS = ("text", "voice")
DEMO = "无声演示不读取密钥或启用付费服务。"
UNAVAILABLE = "无法安全读取或更新本机额度，付费请求已暂停。"


class _Blocked(Exception):
    """A safe, fixed explanation to return after committing ledger maintenance."""


class _Ticket:
    # No repr or dict with credential contents. A ticket never enters client state.
    __slots__ = ("_id", "key")

    def __init__(self, identifier, key):
        self._id = identifier
        self.key = key


def _amount(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _new():
    return dict(version=1, enabled=False, credential=None, last=0, month="", periods={},
                witness=None, pending=None)


def _period():
    return dict(spent=dict.fromkeys(KINDS, 0), uncertain=dict.fromkeys(KINDS, 0))


def _limit(month):
    if month < FIRST_MONTH:
        return 0
    return (75 if month == FIRST_MONTH else 150) * USD


def _unconfirmed(data):
    pending = data["pending"]
    data["periods"][pending["month"]]["uncertain"][pending["kind"]] += pending["maximum"]
    data["pending"] = data["witness"] = None
    if data.get("provider"):
        data["suspended"] = True


def _unavailable(reason):
    # Missing observations and unreadable accounting must never look like zero use.
    return dict(enabled=False, has_key=False, ready=False, reason=reason, month="", limit=None,
                spent=None, reserved=None, remaining=None, balance=None, expires_in=0,
                uncertain=None, by_kind={}, warning=False)


class Budget:
    def __init__(self, folder, *, demo=False, clock=None):
        profile = Path(folder)
        # Production profile-* slots, their backups and restored copies all share
        # a single ledger, outside the set of databases copied by house.copy_state.
        home = profile.parent if profile.name.lower().startswith("profile-") else profile
        self.demo = bool(demo or home.name.lower() == "demo")
        self.path = home / "gpt.sqlite3"
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._session = secrets.token_hex(16)
        self._last = 0

    def _advance(self, data):
        now = self._clock()
        if type(now) in (int, float):
            now = datetime.fromtimestamp(now).astimezone()
        stamp = int(now.timestamp())
        month = now.strftime("%Y-%m")
        blocked = ""
        active = bool(data["witness"] or data["pending"])
        if stamp < max(self._last, data["last"]) or month < data["month"]:
            blocked = "检测到系统时间回拨，请核对电脑时钟后重新确认余额。"
        elif month < FIRST_MONTH:
            blocked = "本机日期早于 2026 年 12 月，付费服务未开放。"
        else:
            if month != data["month"]:
                data["witness"] = None
                data["month"] = month
                data["periods"].setdefault(month, _period())
            if data["witness"] and stamp >= data["witness"]["expires"]:
                data["witness"] = None
            if data["pending"] and stamp >= data["pending"]["until"]:
                _unconfirmed(data)
        if blocked:
            data["witness"] = None
        # Keep inactive UI polling read-only. Persist each active high water mark
        # across processes, including the instant of expiry, invalidation or denial.
        self._last = max(stamp, self._last, data["last"])
        if active or blocked:
            data["last"] = self._last
        closing_month = now.day == monthrange(now.year, now.month)[1] and now.hour == 23 and now.minute == 59
        return stamp, month, blocked, closing_month

    def _state(self, data, timing):
        stamp, month, reason, closing_month = timing
        # On rollback the displayed cap must still belong to the ledger period
        # shown. A previous month must never become a new allocation.
        month = data["month"] or month
        period = data["periods"].get(data["month"], _period())
        limit = _limit(month)
        spent = sum(period["spent"].values())
        uncertain = sum(period["uncertain"].values())
        reserved = uncertain + (data["pending"]["maximum"] if data["pending"] else 0)
        remaining = max(0, limit - spent - reserved)
        witness = data["witness"]
        # Opening another slot or restarting the host is never fresh consent.
        if witness and witness["session"] != self._session:
            witness = None
        balance = witness["balance"] if witness else None
        if not reason:
            if not data["enabled"]:
                reason = "当前使用本地模式。"
            elif data["pending"]:
                reason = "上一笔费用仍在核对，暂不接受新请求。"
            elif not data["credential"]:
                reason = "请先保存项目密钥。"
            elif data.get("suspended"):
                reason = "上次请求未取得完整回执，请核对账单后恢复。"
            elif not witness and not data.get("provider"):
                reason = "请在设置中启用 GPT。"
            elif not remaining:
                reason = "本月额度已用尽或已预留。"
            elif not data.get("provider") and not balance:
                reason = "已核对的可用余额不足，不会自动充值。"
            elif closing_month:
                reason = "即将跨月，请在下月重新核对余额。"
        return dict(enabled=data["enabled"], provider=bool(data.get("provider")), continuous=data.get("continuous") is True,
                    text_model=data.get("text_model"), voice_model=data.get("voice_model"),catalog=data.get("catalog",{}),
                    suspended=bool(data.get("suspended")), has_key=bool(data["credential"]), ready=not reason,
                    reason=reason, month=month, limit=limit, spent=spent, reserved=reserved,
                    remaining=remaining, balance=balance, expires_in=witness["expires"]-stamp if witness else 0,
                    uncertain=uncertain, by_kind=period["spent"].copy(),
                    warning=bool(limit and (spent+reserved)*5 >= limit*4))

    def _run(self, operation, *, create=False, viewing=False):
        if self.demo:
            raise ValueError(DEMO)
        denial = None
        try:
            if self.path.is_symlink():
                raise ValueError()
            exists = self.path.exists()
            if not exists and not create:
                # Merely opening an unused profile must not create paid-service files.
                data = _new()
                return operation(data, self._advance(data))
            if not exists:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            uri = self.path.absolute().as_uri() + ("?mode=rw" if exists else "?mode=rwc")
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                if not exists:
                    db.execute("CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY, value BLOB NOT NULL)")
                record = db.execute("SELECT value FROM ledger WHERE id=1").fetchone()
                if not record and exists:
                    raise ValueError()
                raw = protect(record[0], read=True) if record else None
                data = json.loads(raw) if record else _new()
                if data["version"] != 1:
                    raise ValueError()
                timing = self._advance(data)
                if not viewing:
                    data["last"] = self._last
                try:
                    result = operation(data, timing)
                except _Blocked as exc:
                    denial = str(exc)
                encoded = json.dumps(data, separators=(",", ":")).encode()
                if encoded != raw:
                    db.execute("INSERT OR REPLACE INTO ledger VALUES(1,?)", (protect(encoded),))
        except _Blocked as exc:
            raise ValueError(str(exc)) from None
        except (sqlite3.Error, OSError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
            raise ValueError(UNAVAILABLE) from None
        if denial:
            raise ValueError(denial)
        return result

    def view(self):
        if self.demo:
            return _unavailable(DEMO)
        try:
            return self._run(self._state, viewing=True)
        except ValueError:
            return _unavailable(UNAVAILABLE)

    def save_key(self, key):
        if type(key) is not str or not re.fullmatch(r"sk-[A-Za-z0-9_-]{1,4093}", key):
            raise ValueError("请核对项目密钥格式，不能含空白或控制字符。")

        def save(data, timing):
            if data["pending"]:
                raise _Blocked("请先结束本次请求并核实费用，再更换密钥。")
            # Nested protection keeps the secret encrypted even in a decoded snapshot.
            data["credential"] = protect(key.encode("ascii")).hex()
            data.pop("catalog",None)
            data["continuous"] = False
            if data.get("provider"):
                data.update(provider=False,enabled=False,suspended=False)
            data["witness"] = None

        self._run(save, create=True)

    def continuous(self, enabled):
        def change(data, timing):
            if type(enabled) is not bool or data["pending"] or not data["enabled"]:
                raise _Blocked("请先结束当前请求并启用 GPT。")
            data["continuous"] = enabled
        self._run(change)

    def catalog(self):
        return self._run(lambda data,_: data.get("catalog",{}), viewing=True)

    def refresh_catalog(self, valid):
        from gpt_catalog import fetch
        def identify(data, timing):
            if not data["enabled"] or not data["credential"]:
                raise _Blocked("请先连接 GPT。")
            return data["credential"]
        credential=self._run(identify,viewing=True)
        if not valid():
            raise ValueError("此次读取已取消。")
        ids=fetch(protect(bytes.fromhex(credential),read=True).decode("ascii"))
        if not valid():
            raise ValueError("此次读取已取消。")
        def store(data,timing):
            if identify(data,timing)!=credential:
                raise _Blocked("项目已更换，请重新刷新。")
            data["catalog"]=dict(ids=ids,updated=timing[0])
            return data["catalog"]
        return self._run(store)

    def select_model(self, kind, model, reserve):
        import halo_core
        if (kind not in KINDS or type(model) is not str or not _amount(reserve)
                or halo_core.model(kind,model)["reserve"] != reserve):
            raise ValueError("请重新核对模型和单次预留。")
        def change(data, timing):
            if data["pending"] or not data["enabled"]:
                raise _Blocked("请先结束当前请求并启用 GPT。")
            if data.get("catalog") and model not in data["catalog"]["ids"]:
                raise _Blocked("这个项目没有列出该型号，请先刷新模型。")
            data[kind+"_model"] = model
        self._run(change)

    def use_provider(self):
        """Use the issuer's credit controls plus Halo's existing monthly ceiling."""
        def enable(data, timing):
            if timing[2]:
                raise _Blocked(timing[2])
            if not data["credential"] or data["pending"]:
                raise _Blocked("需要已保存的密钥并且没有正在核对的请求。")
            data.update(enabled=True,provider=True,witness=None,suspended=False)
        self._run(enable)

    def confirm(self, balance, *, confirmed=False):
        if confirmed is not True or not _amount(balance):
            raise ValueError("请先在官方账户核对可用余额并明确确认。")

        def confirm_balance(data, timing):
            stamp, _, blocked, _ = timing
            if blocked:
                raise _Blocked(blocked)
            if not data["credential"]:
                raise _Blocked("请先保存项目密钥。")
            if data["pending"]:
                raise _Blocked("请等待上一笔费用核对完成。")
            data.update(enabled=True,provider=False,suspended=False)
            data["witness"] = dict(session=self._session, balance=balance, expires=stamp+WITNESS_SECONDS)

        self._run(confirm_balance)

    def invalidate(self):
        """Drop this host's balance witness immediately, even if storage is offline."""
        self._session = secrets.token_hex(16)

    def close(self):
        def disable(data, timing):
            data["enabled"] = False
            data["witness"] = None

        if not self.demo:
            self._run(disable)

    def reserve(self, maximum, kind="text"):
        if not _amount(maximum) or not maximum or type(kind) is not str or kind not in KINDS:
            raise ValueError("费用上界或请求类型无效。")

        def authorize(data, timing):
            state = self._state(data, timing)
            if not state["ready"]:
                raise _Blocked(state["reason"])
            if maximum > state["remaining"]:
                raise _Blocked("本次费用上界超出本月剩余额度。")
            if not state["provider"] and maximum > state["balance"]:
                raise _Blocked("本次费用上界超出已核对的可用余额。")
            identifier = secrets.token_hex(16)
            key = protect(bytes.fromhex(data["credential"]), read=True).decode("ascii")
            data["pending"] = dict(id=identifier, month=state["month"], maximum=maximum, kind=kind,
                                   until=timing[0]+HOLD_SECONDS)
            return _Ticket(identifier, key)

        return self._run(authorize)

    def settle(self, ticket, actual):
        """Only trusted, matched receipts can release a hold. None means no reliable receipt."""
        def finish(data, timing):
            pending = data["pending"]
            if type(ticket) is not _Ticket or not pending or pending["id"] != ticket._id:
                raise _Blocked("预留不存在、已到期或已结算。")
            if not _amount(actual):
                _unconfirmed(data)
                if actual is not None:
                    raise _Blocked("回执金额无效，已保留整笔上界并暂停。")
                return
            data["periods"][pending["month"]]["spent"][pending["kind"]] += actual
            data["pending"] = None
            if actual > pending["maximum"]:
                data["witness"] = None
                data["suspended"] = True
                raise _Blocked("回执超出预留，已按实际金额记账并暂停。")
            if data["witness"]:
                data["witness"]["balance"] = max(0, data["witness"]["balance"] - actual)

        try:
            self._run(finish)
        finally:
            if type(ticket) is _Ticket:
                ticket.key = ""
