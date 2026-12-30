"""Device profiles: where each value lives in a meter's registers, and how to decode it."""

import json
import math
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

MAX_REGISTERS_PER_READ = 125
READ_FUNCTIONS = (3, 4)
WORD_ORDERS = ("big", "little")
METRIC_KINDS = ("gauge", "counter")
METRIC_WORDS = {"f32": 2, "f64": 4, "u32": 2}
STRUCT_FORMATS = {"f32": ">f", "f64": ">d", "u32": ">I"}


class ProfileError(ValueError):
    """The profile file is wrong and must not be used."""


@dataclass(frozen=True)
class Metric:
    key: str
    addr: int
    type: str
    scale: float
    unit: str
    kind: str


@dataclass(frozen=True)
class ReadBlock:
    fc: int
    addr: int
    count: int
    every_seconds: int


@dataclass(frozen=True)
class Profile:
    code: str
    version: int
    name: str
    word_order: str
    channels: list[str]
    energy_metric: dict[str, str]
    keep_max: list[str]
    identity: dict
    precheck: list[dict]
    reads: list[ReadBlock]
    metrics: list[Metric]


def load_profile(source: Path | dict) -> Profile:
    """Load and check a profile. Anything wrong in the content raises ProfileError."""
    try:
        raw = source if isinstance(source, dict) else json.loads(Path(source).read_text("utf-8"))
        profile = Profile(
            code=raw["code"],
            version=raw["version"],
            name=raw["name"],
            word_order=raw["word_order"],
            channels=list(raw["channels"]),
            energy_metric=dict(raw["energy_metric"]),
            keep_max=list(raw["keep_max"]),
            identity=dict(raw["identity"]),
            precheck=[dict(check) for check in raw["precheck"]],
            reads=[
                ReadBlock(r["fc"], _address(r["addr"]), r["count"], r["every_seconds"])
                for r in raw["read"]
            ],
            metrics=[
                Metric(m["key"], _address(m["addr"]), m["type"], m["scale"], m["unit"], m["kind"])
                for m in raw["metrics"]
            ],
        )
        _validate(profile)
    except ProfileError:
        raise
    except KeyError as error:
        raise ProfileError(f"Profile thiếu trường {error}") from error
    except (TypeError, ValueError) as error:
        raise ProfileError(f"Profile sai định dạng: {error}") from error
    return profile


def _address(text: str) -> int:
    if not isinstance(text, str) or not re.fullmatch(r"0x[0-9A-Fa-f]{1,4}", text):
        raise ProfileError(f"địa chỉ {text!r} phải có dạng 0x0064")
    return int(text, 16)


def _validate(profile: Profile) -> None:
    def require(ok: bool, message: str) -> None:
        if not ok:
            raise ProfileError(f"{profile.code}: {message}")

    require(profile.word_order in WORD_ORDERS, f"word_order {profile.word_order!r} không hợp lệ")
    require(bool(profile.reads and profile.metrics), "phải có ít nhất một cụm đọc và một chỉ số")

    for block in profile.reads:
        name = f"cụm {block.addr:#06x}"
        require(_is_int(block.fc) and block.fc in READ_FUNCTIONS, f"{name}: chỉ được đọc bằng 03, 04")
        require(_is_int(block.count), f"{name}: count phải là số nguyên")
        require(1 <= block.count <= MAX_REGISTERS_PER_READ, f"{name}: count phải từ 1 đến 125")
        require(
            _is_int(block.every_seconds) and block.every_seconds >= 0,
            f"{name}: every_seconds phải là số nguyên không âm",
        )

    _validate_single(profile.identity, "identity", require)
    for check in profile.precheck:
        _validate_single(check, "precheck", require)
        require(_is_number(check["equals"]), "precheck: equals phải là số")
        require(isinstance(check["message"], str), "precheck: message phải là chữ")

    keys = [metric.key for metric in profile.metrics]
    require(len(keys) == len(set(keys)), "có tên chỉ số bị trùng")
    for metric in profile.metrics:
        require(metric.type in METRIC_WORDS, f"{metric.key}: kiểu {metric.type!r} không hợp lệ")
        require(metric.kind in METRIC_KINDS, f"{metric.key}: kind {metric.kind!r} không hợp lệ")
        require(_is_number(metric.scale) and metric.scale != 0, f"{metric.key}: scale phải khác 0")
        homes = [block for block in profile.reads if _contains(block, metric)]
        require(len(homes) == 1, f"{metric.key} phải nằm trọn trong đúng một cụm đọc")

    require(set(profile.energy_metric) == set(profile.channels), "energy_metric phải đủ các kênh")
    unknown = (set(profile.energy_metric.values()) | set(profile.keep_max)) - set(keys)
    require(not unknown, f"tham chiếu chỉ số không tồn tại: {sorted(unknown)}")


def _validate_single(spec: dict, name: str, require: Callable[[bool, str], None]) -> None:
    """Check a one-value read: identity or precheck."""
    require(_is_int(spec["fc"]) and spec["fc"] in READ_FUNCTIONS, f"{name}: chỉ được đọc bằng 03, 04")
    _address(spec["addr"])
    require(_is_int(spec["count"]), f"{name}: count phải là số nguyên")
    if spec["type"] == "hex":
        require(1 <= spec["count"] <= MAX_REGISTERS_PER_READ, f"{name}: count không hợp lệ")
    else:
        require(spec["type"] in METRIC_WORDS, f"{name}: kiểu {spec['type']!r} không hợp lệ")
        require(spec["count"] == METRIC_WORDS[spec["type"]], f"{name}: count không khớp kiểu")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return (_is_int(value) or isinstance(value, float)) and math.isfinite(value)


def _contains(block: ReadBlock, metric: Metric) -> bool:
    end = metric.addr + METRIC_WORDS[metric.type]
    return block.addr <= metric.addr and end <= block.addr + block.count


def decode_words(words: list[int], type: str, word_order: str) -> float | int | str:
    """Decode registers. "hex" is always most significant word first."""
    if type == "hex":
        return "".join(f"{word:04x}" for word in words)
    ordered = words if word_order == "big" else words[::-1]
    return struct.unpack(STRUCT_FORMATS[type], struct.pack(f">{len(ordered)}H", *ordered))[0]


def decode_block(profile: Profile, block: ReadBlock, words: list[int]) -> dict[str, float]:
    """Decode every metric in the block. NaN and infinity are left out, never replaced."""
    values = {}
    for metric in profile.metrics:
        if not _contains(block, metric):
            continue
        start = metric.addr - block.addr
        raw = words[start : start + METRIC_WORDS[metric.type]]
        value = decode_words(raw, metric.type, profile.word_order) * metric.scale
        if math.isfinite(value):
            values[metric.key] = value
    return values
