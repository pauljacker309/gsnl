"""Device profiles: where each value lives in a meter's registers, and how to decode it."""

import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path

MAX_REGISTERS_PER_READ = 125
READ_FUNCTIONS = (3, 4)
WORD_ORDERS = ("big", "little")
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
    try:
        raw = source if isinstance(source, dict) else json.loads(Path(source).read_text("utf-8"))
        profile = Profile(
            code=raw["code"],
            version=raw["version"],
            name=raw["name"],
            word_order=raw["word_order"],
            channels=raw["channels"],
            energy_metric=raw["energy_metric"],
            keep_max=raw["keep_max"],
            identity=raw["identity"],
            precheck=raw["precheck"],
            reads=[
                ReadBlock(r["fc"], int(r["addr"], 16), r["count"], r["every_seconds"])
                for r in raw["read"]
            ],
            metrics=[
                Metric(m["key"], int(m["addr"], 16), m["type"], m["scale"], m["unit"], m["kind"])
                for m in raw["metrics"]
            ],
        )
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise ProfileError(f"Profile thiếu hoặc sai trường: {error}") from error
    _validate(profile)
    return profile


def _validate(profile: Profile) -> None:
    def require(ok: bool, message: str) -> None:
        if not ok:
            raise ProfileError(f"{profile.code}: {message}")

    require(profile.word_order in WORD_ORDERS, f"word_order {profile.word_order!r} không hợp lệ")
    for request in [profile.identity, *profile.precheck]:
        require(request["fc"] in READ_FUNCTIONS, "chỉ được dùng mã hàm đọc 03, 04")
    for block in profile.reads:
        require(block.fc in READ_FUNCTIONS, "chỉ được dùng mã hàm đọc 03, 04")
        require(1 <= block.count <= MAX_REGISTERS_PER_READ, f"cụm {block.addr:#06x} dài quá 125")

    keys = [metric.key for metric in profile.metrics]
    require(len(keys) == len(set(keys)), "có tên chỉ số bị trùng")
    for metric in profile.metrics:
        require(metric.type in METRIC_WORDS, f"{metric.key}: kiểu {metric.type!r} không hợp lệ")
        homes = [block for block in profile.reads if _contains(block, metric)]
        require(len(homes) == 1, f"{metric.key} phải nằm trọn trong đúng một cụm đọc")

    unknown = (set(profile.energy_metric.values()) | set(profile.keep_max)) - set(keys)
    require(not unknown, f"tham chiếu chỉ số không tồn tại: {sorted(unknown)}")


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
