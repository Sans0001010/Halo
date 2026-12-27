"""Manifest validation, runtime selection, bounded IPC and synthetic release exercise."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from platform_policy import check, digest, fields, integer

ROOT = Path(__file__).resolve().parent
FORMAT = (1, 0, 0)
CONTRACTS = {
    "food-tile.v1": ("synthetic.bowl.tile", "sim.bowl", "sim.food.level"),
    "pulse.v1": ("synthetic.tick", "sim.tick", "sim.device.online"),
}
STATIC = dict(api="halo.extension.v1", writes=[], actions=[], domains=[],
              retention_seconds=0, cpu_ms=800, memory_kib=64)


def version(s):
    check(type(s) is str and re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", s),
          "版本号格式无效。")
    return tuple(map(int, s.split(".")))


def validate(manifest):
    m = manifest
    fields(m, *STATIC, "engine", "id", "name", "version", "min_platform",
           "reads", "subscribes", "publishes", "threshold")
    check(all(type(m[k]) is type(v) and m[k] == v for k, v in STATIC.items()),
          "插件请求了范围外的资源或能力。")
    check(type(m["id"]) is str and re.fullmatch(r"[a-z][a-z0-9.-]{2,39}", m["id"]))
    check(type(m["name"]) is str and 0 < len(m["name"].strip()) <= len(m["name"]) <= 28
          and m["name"].isprintable(), "插件名称不合规。")
    version(m["version"])
    check(version(m["min_platform"]) <= FORMAT, "此插件需要更高的平台版本。")
    check(type(m["engine"]) is str and m["engine"] in CONTRACTS, "拒绝未授权的处理器。")
    read, sub, pub = CONTRACTS[m["engine"]]
    check(m["reads"] == [read] and m["subscribes"] == [sub] and m["publishes"] == [pub],
          "插件订阅或数据范围不符。")
    integer(m["threshold"], 10, 60)
    return m


def unique_fields(pairs):
    data = dict(pairs)
    check(len(pairs) == len(data), "清单存在重复键。")
    return data


def scan(folder):
    """No user paths are accepted by the API. Compatibility checks are repeated on boot."""
    found, rejected, conflicts = {}, 0, set()
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        return {}, 1
    for path in sorted(folder.glob("*.halo.json"))[:64]:
        try:
            check(path.is_file() and not path.is_symlink() and path.resolve().parent == folder.resolve())
            with path.open("rb") as fp:
                raw = fp.read(4097)
            check(len(raw) <= 4096)
            m = validate(json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields))
            key = m["id"], version(m["version"])
            if key in found:
                conflicts.add(key)
            found[key] = m
        except (ValueError, OSError, RecursionError):
            rejected += 1
    catalog = {}
    for key, m in sorted(found.items()):
        if key in conflicts:
            rejected += 2
            continue
        catalog.setdefault(key[0], {})[digest(m)] = m
    return catalog, rejected


def run_worker(request):
    raw = json.dumps(request, separators=(",", ":"), allow_nan=False).encode("ascii")
    check(len(raw) <= 2048, "演练输入过大。")
    # Do not propagate the parent process environment, app directory or account credentials.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run([sys.executable, "-I", "-S", "-B", str(ROOT / "platform_worker.py")],
                           cwd=ROOT / "extensions", input=raw, capture_output=True, timeout=.8,
                           creationflags=flags, env=env, check=True)
        check(len(p.stdout) <= 1024)
        output = json.loads(p.stdout)
        check(type(output) is dict)
        return output
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("演练进程未通过检查，已停止本次测试。") from exc


def sample(manifest, threshold, scene):
    validate(manifest)
    engine = manifest["engine"]
    if engine == "pulse.v1":
        check(scene == "tick")
        value = 1
    else:
        check(scene in ("empty", "low", "full", "occluded", "frozen", "shifted", "offline"))
        quality = "clear" if scene in ("empty", "low", "full") else scene
        n = {"empty": 0, "low": 12, "full": 57}.get(scene, 0)
        value = {"tile": [255] * n + [0] * (64 - n), "quality": quality}
    return run_worker({"op": engine, "sample": value, "threshold": threshold})


def simulate_skill(engine, threshold, cooldown, cancel, effect="card"):
    """Local simulation only. A positive rule yields a UI card, never an external event."""
    check(engine in CONTRACTS)
    check(cancel in ("guest", "offline"))
    check(effect in ("card", "marker"))
    integer(cooldown, 15, 900)
    integer(threshold, 1, 5)
    matches = 0
    until = -1
    trigger = "猫粮偏少" if engine == "food-tile.v1" else "模拟心跳"
    reset = "访客" if cancel == "guest" else "离线"
    rows = []
    for moment, event in [(0, trigger), (15, reset)] + [
            (n * 15, trigger) for n in range(2, threshold + 3)]:
        if event == reset:
            matches, result = 0, "条件命中，取消累计"
        elif moment < until:
            result = "冷却中"
        else:
            matches += 1
            if matches >= threshold:
                until, matches = moment + cooldown, 0
                result = "生成模拟卡片" if effect == "card" else "生成模拟时间线标记"
            else:
                result = f"累计 {matches} / {threshold}"
        rows.append(f"{moment} 秒 · {event} · {result}")
    return rows


VERSIONS = {
    "base": {"name": "1.0.0", "cancel_if_done": False, "recover": True, "scopes": ["sim.task"]},
    "fixed": {"name": "1.0.1", "cancel_if_done": True, "recover": True, "scopes": ["sim.task"]},
    "broken": {"name": "1.0.2", "cancel_if_done": True, "recover": True, "startup": False, "scopes": ["sim.task"]},
    "lost_task": {"name": "1.0.3", "cancel_if_done": True, "recover": False, "scopes": ["sim.task"]},
    "expanded": {"name": "1.1.0", "cancel_if_done": True, "recover": True,
                 "scopes": ["sim.task", "camera.stream"]},
    "regress": {"name": "1.1.1", "cancel_if_done": False, "recover": True, "scopes": ["sim.task"]},
}


def run_release(key, stage):
    build = VERSIONS[key]
    rules = {k: build[k] for k in ("cancel_if_done", "recover")}
    rules["startup"] = build.get("startup", True)
    if stage == "boot":
        response = run_worker(dict(op="check-reminder", rules=rules, stage="boot"))
        return response == {"started": True, "recovered": ["open"]}
    events = ["snooze", "done", "sync", "due", "due"] if stage == "regression" else ["snooze", "due"]
    return run_worker(dict(op="check-reminder", rules=rules, stage="test", events=events))["reminders"]


def evaluate(active, candidate):
    check(candidate in ("fixed", "broken", "lost_task", "expanded", "regress"))
    extra = sorted(set(VERSIONS[candidate]["scopes"]) - set(VERSIONS[active]["scopes"]))
    report = dict(candidate=candidate, before=active, extra=extra, eligible=False,
                  release_digest=digest([VERSIONS[active], VERSIONS[candidate]]),
                  baseline=None, reminders=None, recovery=None, normal=None)
    if extra:
        return dict(report, reason="新增摄像头权限，拒绝升级。")
    if candidate == active:
        return dict(report, reason="此版本已在演练中运行。")
    report.update(baseline=run_release("base", "regression"),
                  reminders=run_release(candidate, "regression"),
                  normal=run_release(candidate, "normal"), recovery=run_release(active, "boot"))
    ok = (report["baseline"] == 1 and report["reminders"] == 0 and
          report["normal"] == 1 and report["recovery"])
    return dict(report, eligible=ok,
                reason="用例与回退点校验通过，等待本人选择。" if ok else "回归或回退点校验失败，已阻止切换。")
