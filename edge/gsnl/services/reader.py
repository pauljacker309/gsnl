"""Read one whole meter according to its profile."""

from typing import Protocol

from gsnl.models.profile import Profile, decode_block, decode_words


class Bus(Protocol):
    def read(self, unit_id: int, fc: int, addr: int, count: int) -> list[int]: ...


class PrecheckError(Exception):
    """The meter answers, but its settings would make the readings wrong."""


def read_device(
    bus: Bus, unit_id: int, profile: Profile, include_slow: bool = True
) -> dict[str, float]:
    """Read every block or raise. A partial reading is never returned."""
    values: dict[str, float] = {}
    for block in profile.reads:
        if block.every_seconds and not include_slow:
            continue
        words = bus.read(unit_id, block.fc, block.addr, block.count)
        values.update(decode_block(profile, block, words))
    return values


def identify(bus: Bus, unit_id: int, profile: Profile) -> str:
    return str(_read_single(bus, unit_id, profile, profile.identity))


def run_precheck(bus: Bus, unit_id: int, profile: Profile) -> None:
    for check in profile.precheck:
        if _read_single(bus, unit_id, profile, check) != check["equals"]:
            raise PrecheckError(check["message"])


def _read_single(bus: Bus, unit_id: int, profile: Profile, spec: dict) -> float | int | str:
    words = bus.read(unit_id, spec["fc"], int(spec["addr"], 16), spec["count"])
    return decode_words(words, spec["type"], profile.word_order)
