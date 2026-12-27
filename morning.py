"""Local M0/M1 simulation. Claims never perform I/O on a playback device.

The desktop host owns one instance per database. A transaction commits before
the host receives a delivery ID. The host alone can authorize and route sound.
"""

from contextlib import closing, contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4

from plugins.simulator import START, event_key, simulated_event, tick


SCHEMA = """
CREATE TABLE IF NOT EXISTS clock (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    now TEXT NOT NULL, cycle INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY, title TEXT NOT NULL, owner TEXT DEFAULT 'sim-owner',
    state TEXT DEFAULT 'pending', due_at TEXT, snooze_until TEXT,
    followups INTEGER DEFAULT 0, source TEXT DEFAULT 'sim.fixture', version INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE, cycle INTEGER, kind TEXT,
    expires_at TEXT, envelope TEXT
);
CREATE INDEX IF NOT EXISTS events_by_cycle ON events(cycle,seq);
CREATE TABLE IF NOT EXISTS deliveries (
    seq INTEGER PRIMARY KEY, delivery_id TEXT UNIQUE, conversation_id TEXT,
    owner TEXT DEFAULT 'sim-owner', category TEXT DEFAULT 'morning', cycle INTEGER,
    manual INTEGER NOT NULL, channel TEXT DEFAULT 'local', owner_device TEXT DEFAULT 'pc',
    claimed_at TEXT, outcome TEXT NOT NULL, text TEXT NOT NULL, evidence_ids TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_automatic_per_cycle
    ON deliveries(owner,category,cycle) WHERE manual=0;
CREATE UNIQUE INDEX IF NOT EXISTS one_in_flight
    ON deliveries(outcome) WHERE outcome='claimed';
"""

RESULTS = {
    "claimed": ("等待播报", "已认领，等待电脑端回执。"),
    "completed": ("已完成", "播放端已返回完成回执，本周期不会自动重播。"),
    "text_only": ("仅文字", "晨报已生成，未外放。需要时可手动重播。"),
    "stopped": ("已停止", "播报已停止，不会自动续播。"),
    "unknown": ("结果待核对", "播报回执缺失，不自动补播。请核对后手动重播。"),
    "failed": ("未投递", "音频未能完成，请检查设备后手动重播。"),
}


def _report(titles: list[str]) -> str:
    if len(titles) == 2:
        return f"早上好。今天最重要的两件事是{titles[0]}，和{titles[1]}。想先从哪一件开始？"
    if titles:
        return f"早上好。今天的重点是{titles[0]}。现在开始吗？"
    return "早上好。今天没有待办。"


class Morning:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        with self._transaction() as db:
            db.execute("INSERT OR IGNORE INTO clock VALUES (1,?,1)", (START.isoformat(),))
            db.executemany(
                "INSERT OR IGNORE INTO tasks(task_id,title) VALUES (?,?)",
                [("project", "交项目"), ("english", "练十五分钟口语")],
            )
            # A crash may have happened after the final frame but before the receipt.
            db.execute("UPDATE deliveries SET outcome='unknown' WHERE outcome='claimed'")

    @contextmanager
    def _transaction(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        # Separate connections let HTTP handlers and the playback worker overlap.
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
            yield db

    def transition_task(self, task_id: str, version: int, state: str) -> int:
        """Version-checked local task store. Only synthetic rows exist in M1."""
        if state not in ("pending", "active", "completed", "cancelled") or type(version) is not int:
            raise ValueError("任务更新无效")
        with self._transaction() as db:
            result = db.execute(
                """UPDATE tasks SET state=?, version=version+1, snooze_until=NULL, followups=0
                   WHERE task_id=? AND version=? AND state NOT IN ('completed','cancelled')""",
                (state, task_id, version),
            )
            if result.rowcount != 1:
                raise ValueError("任务已结束、版本过期或不存在")
            return version + 1

    @staticmethod
    def _snapshot(db: sqlite3.Connection) -> dict:
        now, cycle = db.execute("SELECT now,cycle FROM clock").fetchone()
        delivery = db.execute(
            "SELECT * FROM deliveries WHERE cycle=? ORDER BY seq DESC LIMIT 1", (cycle,)
        ).fetchone()
        tasks = [row[0] for row in db.execute(
            "SELECT title FROM tasks WHERE state IN ('pending','active') ORDER BY rowid"
        )]
        if delivery:
            outcome = delivery["outcome"]
            state, reason = RESULTS[outcome]
            evidence = json.loads(delivery["evidence_ids"])
        else:
            outcome = None
            state, reason, evidence = Morning._evaluate(db, cycle, now)
        return {
            "now": now, "cycle": f"主睡眠周期 {cycle}", "state": state, "reason": reason,
            "tasks": tasks, "text": delivery["text"] if delivery else _report(tasks),
            "delivery_id": delivery["delivery_id"] if delivery else None,
            "conversation_id": delivery["conversation_id"] if delivery else None,
            "outcome": outcome, "can_replay": bool(delivery and outcome != "claimed"),
            "context": {
                "home": True, "room": "unknown", "activity": "simulated", "meeting": False,
                "sleep_state": state if not delivery else "已起床",
                "privacy_mode": "synthetic", "evidence_ids": evidence,
            },
        }

    @staticmethod
    def _evaluate(db: sqlite3.Connection, cycle: int, now: str) -> tuple[str, str, list]:
        """Only trusted simulation sources can produce evidence. Two alarm events
        still represent one signal. Clock jumps never initiate an automatic claim.
        """
        if not 5 <= datetime.fromisoformat(now).hour < 11:
            return "休息中", "不在模拟晨间窗口内，跨午夜不会开启新周期。", []
        if db.execute("SELECT 1 FROM events WHERE cycle=? AND kind='nap'", (cycle,)).fetchone():
            return "休息中", "午睡不触发晨报。可手动开始新的主睡眠周期。", []
        latest = db.execute(
            "SELECT kind FROM events WHERE cycle=? ORDER BY seq DESC LIMIT 1", (cycle,)
        ).fetchone()
        last = latest[0] if latest else None
        # Both observed and expiry times use the simulator's single fixed offset.
        evidence = dict(db.execute(
            """SELECT kind,event_id FROM events WHERE cycle=? AND expires_at>?
               AND kind IN ('alarm','activity','awake')
               AND seq > (SELECT COALESCE(MAX(seq),0) FROM events
                          WHERE cycle=? AND kind IN ('snooze','back_to_bed'))
               ORDER BY seq""", (cycle, now, cycle),
        ))
        if last == "awake":
            return "已起床", "模拟机主已确认起床。", [evidence["awake"]]
        if last in ("alarm", "activity") and {"alarm", "activity"} <= evidence.keys():
            return "已起床", "闹钟停止且持续离床两分钟。", [evidence["alarm"], evidence["activity"]]
        if "alarm" in evidence:
            return "可能已醒", "闹钟已停，尚无持续两分钟的离床活动。", [evidence["alarm"]]
        if "activity" in evidence:
            return "可能已醒", "仅有持续活动，缺少第二类独立证据。", [evidence["activity"]]
        reason = {
            "cat": "猫走过不能证明机主已醒。",
            "advance": "模拟时间已推进 11 分钟，旧证据失效。",
            "late_sync": "迟到的模拟记录仅作历史，不参与判断。",
            "back_to_bed": "已回床，先前证据失效。",
            "snooze": "已选择稍后，先前证据失效。",
        }.get(last, "等待模拟起床信号。仅在本机演练。")
        return "休息中", reason, []

    @staticmethod
    def _claim(db: sqlite3.Connection, view: dict, *, manual: bool) -> dict:
        delivery_id = uuid4().hex
        conversation_id = view["conversation_id"] or uuid4().hex
        db.execute(
            """INSERT INTO deliveries
               (delivery_id,conversation_id,cycle,manual,claimed_at,outcome,text,evidence_ids)
               SELECT ?,?,cycle,?,now,'claimed',?,? FROM clock""",
            (delivery_id, conversation_id, int(manual), view["text"],
             json.dumps(view["context"]["evidence_ids"])),
        )
        return {**Morning._snapshot(db), "claim": delivery_id}

    def snapshot(self) -> dict:
        with self._transaction(read_only=True) as db:
            return self._snapshot(db)

    def event(self, kind: str, event_id: str) -> dict:
        key = event_key(kind, event_id)
        with self._transaction() as db:
            seen = db.execute("SELECT kind FROM events WHERE event_id=?", (key,)).fetchone()
            if seen:
                if seen[0] != kind:
                    raise ValueError("同一事件编号不能更改内容")
                return {**self._snapshot(db), "claim": None}
            if kind == "new_cycle" and db.execute(
                "SELECT 1 FROM deliveries WHERE outcome='claimed'"
            ).fetchone():
                raise ValueError("请等待当前晨报结束或先停止")
            current, cycle = db.execute("SELECT now,cycle FROM clock").fetchone()
            now = tick(datetime.fromisoformat(current), kind)
            cycle += int(kind == "new_cycle")
            envelope = simulated_event(kind, event_id, now)
            db.execute("UPDATE clock SET now=?, cycle=?", (now.isoformat(), cycle))
            db.execute(
                "INSERT INTO events(event_id,cycle,kind,expires_at,envelope) VALUES (?,?,?,?,?)",
                (key, cycle, kind, envelope["expires_at"], json.dumps(envelope)),
            )
            view = self._snapshot(db)
            if view["state"] == "已起床":
                return self._claim(db, view, manual=False)
            return {**view, "claim": None}

    def replay(self) -> dict:
        with self._transaction() as db:
            view = self._snapshot(db)
            if not view["can_replay"]:
                return {**view, "claim": None, "reason": "当前没有可重播的晨报。"}
            return self._claim(db, view, manual=True)

    def finish(self, delivery_id: str, outcome: str) -> None:
        if outcome == "claimed" or outcome not in RESULTS:
            raise ValueError("无效投递结果")
        with self._transaction() as db:
            # Late and duplicate receipts cannot resurrect or overwrite another claim.
            db.execute(
                """UPDATE deliveries SET outcome=?,channel=?
                   WHERE delivery_id=? AND outcome='claimed'""",
                (outcome, "text" if outcome == "text_only" else "audio", delivery_id),
            )
