"""M4 grayscale fixtures and ROI measurements. No file, stream or capture API."""

from dataclasses import dataclass
from hashlib import blake2s
from statistics import fmean, pvariance
from typing import NamedTuple

# All zones use percentages relative to the synthetic source. Only the overlap
# of the selected area with unmasked pixels reaches measurement or hashing.
BOWL = [25, 25, 50, 50]
ROOM = [18, 5, 64, 16]
MASK = [0, 0, 15, 100]
LEVELS = ("empty", "low", "full")
LIGHTS = ("day", "night")
SAMPLES = {"day": (204, 146, 78), "night": (66, 108, 168)}
FAULTS = {
    "offline": "未收到画面", "covered": "猫碗被挡住", "move": "机位或碗位变化",
    "freeze": "画面冻结", "switch": "正在切换红外模式", "glare": "反光过强",
    "masked": "可见区域不足", "stale": "样本已过期", "untrained": "请校准三档样本",
    "pause": "已暂停这路演练", "privacy": "感知已暂停", "invalid": "样本格式无效",
}
LABELS = {"empty": "空碗", "low": "偏少", "full": "足量", "unknown": "未知"}


def zone(values):
    if (not isinstance(values, list) or len(values) != 4
            or any(type(v) is not int or not 0 <= v <= 100 for v in values)):
        raise ValueError("区域需要四个 0 至 100 的整数")
    x, y, w, h = values
    if min(w, h) < 1 or x + w > 100 or y + h > 100:
        raise ValueError("区域超出画面或面积为零")
    return list(values)


def bounds(rect, width, height):
    x, y, w, h = zone(rect)
    return x * width // 100, y * height // 100, (x + w) * width // 100, (y + h) * height // 100


@dataclass(frozen=True)
class GrayFrame:
    pixels: bytes
    width: int
    height: int
    light: str
    fault: str = ""


class Measurement(NamedTuple):
    level: str
    reason: str
    brightness: float | None = None
    fingerprint: str = ""
    visible: int = 0


def measure(frame: GrayFrame, area: list, mask: list, references: dict,
            previous: str = "") -> Measurement:
    """Pure function for disposable *grayscale* clips. Never retain the supplied frame."""
    if frame.fault:
        return Measurement("unknown", frame.fault if frame.fault in FAULTS else "invalid")
    if (type(frame.width) is not int or type(frame.height) is not int
            or min(frame.width, frame.height) < 1 or max(frame.width, frame.height) > 2048
            or frame.light not in LIGHTS or type(frame.pixels) is not bytes
            or len(frame.pixels) != frame.width * frame.height):
        return Measurement("unknown", "invalid")
    x0, y0, x1, y1 = bounds(area, frame.width, frame.height)
    mx, my, mr, mb = bounds(mask, frame.width, frame.height)
    region = bytes(frame.pixels[y * frame.width + x]
                   for y in range(y0, y1) for x in range(x0, x1)
                   if not (mx <= x < mr and my <= y < mb))
    if len(region) < max(80, (x1 - x0) * (y1 - y0) * .6):
        return Measurement("unknown", "masked")
    mark = blake2s(region, digest_size=12).hexdigest()
    if mark == previous:
        return Measurement("unknown", "freeze", fingerprint=mark)
    brightness = round(fmean(region), 2)
    if brightness > 240 or brightness < 15:
        return Measurement("unknown", "glare")
    if pvariance(region) > 220:
        return Measurement("unknown", "covered")
    calibration = references.get(frame.light, {})
    if not all(label in calibration for label in LEVELS):
        return Measurement("unknown", "untrained", brightness, mark, len(region))
    empty, low, full = (calibration[label] for label in LEVELS)
    if min(abs(empty - low), abs(low - full)) < 15 or (empty - low) * (low - full) <= 0:
        return Measurement("unknown", "untrained", brightness, mark, len(region))
    level = min(LEVELS, key=lambda label: abs(brightness - calibration[label]))
    if abs(brightness - calibration[level]) > max(abs(low - empty), abs(full - low)) * .6:
        return Measurement("unknown", "move")
    return Measurement(level, "", brightness, mark, len(region))


def fixture(sample: str, light: str, seed: int) -> GrayFrame:
    """Small generated day/night calibration chart, never a real camera."""
    if light not in LIGHTS or sample not in (*LEVELS, "offline", "freeze", "covered",
                                             "glare", "move", "switch"):
        raise ValueError("未知的合成样本")
    if sample in ("offline", "freeze", "move", "switch"):
        return GrayFrame(b"", 0, 0, light, sample)
    width, height = 96, 64
    frame = bytearray(width * height)
    x0, y0, x1, y1 = bounds(BOWL, width, height)
    for y in range(height):
        for x in range(width):
            value = 30 if (x + y) % 2 else 225
            if x0 <= x < x1 and y0 <= y < y1:
                if sample in LEVELS:
                    value = SAMPLES[light][LEVELS.index(sample)] + ((x * y + seed) % 11) - 5
                elif sample == "glare":
                    value = 252
            frame[y * width + x] = value
    return GrayFrame(bytes(frame), width, height, light)


def calibrate(area: list, mask: list, light: str) -> dict:
    """Acquire three independent labeled brightness references in the simulator."""
    refs = {}
    for index, label in enumerate(LEVELS):
        reading = measure(fixture(label, light, index), area, mask, {})
        if reading.brightness is None:
            raise ValueError("请把选区对准示例猫碗，保留足够的可见像素")
        refs[label] = reading.brightness
    check = measure(fixture("low", light, 7), area, mask, {light: refs})
    if check.level != "low":
        raise ValueError("明暗差异不足，请重新校准")
    return refs


def zone_change(area, mask, occupied):
    """Detect a change against a flat reference chart. Never assert identity.

    Two source levels (72 and 158) generate the background and the test object.
    Only unmasked, selected pixels contribute. With a poor view return unknown.
    """
    width, height = 96, 64
    left, top, right, bottom = bounds(area, width, height)
    mx, my, mr, mb = bounds(mask, width, height)
    visible = changed = 0
    for y in range(top, bottom):
        for x in range(left, right):
            if mx <= x < mr and my <= y < mb:
                continue
            value = 158 if occupied and 29 <= x < 55 and 3 <= y < 13 else 72
            changed += int(abs(72 - value) > 40)
            visible += 1
    if visible < max(80, .65 * (right - left) * (bottom - top)):
        return None
    if occupied and changed / visible < .2:
        return None
    return bool(changed)
