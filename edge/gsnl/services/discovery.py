"""Find which meters are on an RS485 line, at what speed, and of what type.

Modbus has no way to ask "who is there?", so every address is asked in turn. A type is accepted only
when the numbers make sense: a wrong register map still returns numbers, just not a 50 Hz grid.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from gsnl.config import Line
from gsnl.models.profile import Profile
from gsnl.services.bus import BusError, GarbledError, NoAnswerError, RefusedError
from gsnl.services.reader import Bus, read_device

# Most likely first.
LINES = tuple(
    Line(baudrate, parity, 1)
    for baudrate, parity in [
        (9600, "N"), (19200, "N"), (4800, "N"), (38400, "N"), (2400, "N"),
        (9600, "E"), (19200, "E"), (9600, "O"), (57600, "N"), (115200, "N"),
    ]
)
COMMON_LINES = LINES[:2]
FIRST_UNITS, NEAR_UNITS, FAR_UNITS = range(1, 6), range(6, 33), range(33, 248)
ALL_UNITS = range(1, 248)

UNKNOWN_TYPE = "có thiết bị trả lời nhưng chưa nhận ra loại (loại lạ, hoặc chưa có điện áp vào đồng hồ)"
GARBLED = "có tín hiệu nhưng không đọc được, thường do hai đồng hồ trùng địa chỉ hoặc dây nhiễu"


@dataclass(frozen=True)
class Found:
    line: Line
    unit_id: int
    profile: Profile


@dataclass(frozen=True)
class Strange:
    unit_id: int
    reason: str


BusFor = Callable[[Line, bool], Bus]  # (line settings, probing) -> bus


def scan(
    bus_for: BusFor, profiles: list[Profile], line: Line | None, known: set[int]
) -> Iterator[Found | Strange | None]:
    """Yield after every address, so that the caller can read known meters in between.

    Without `line`, first find the speed. All meters on one line share it.
    """
    probes = sorted({(p.reads[0].fc, p.reads[0].addr) for p in profiles}, reverse=True)
    asked: set[int] = set()
    if line is None:
        garbled_at = None
        for candidate, unit_id in _search_order():
            answer = _probe(bus_for(candidate, True), unit_id, probes)
            if answer == "garbled":
                garbled_at = garbled_at or unit_id
            if answer == "yes":
                line = candidate
                asked.add(unit_id)
                yield _examine(bus_for(line, False), line, unit_id, profiles)
                break
            yield None
        if line is None:
            if garbled_at:
                yield Strange(garbled_at, GARBLED)
            return
    for unit_id in ALL_UNITS:
        if unit_id in known or unit_id in asked:
            continue
        answer = _probe(bus_for(line, True), unit_id, probes)
        if answer == "garbled":  # Once more: it may be the previous address answering late.
            answer = _probe(bus_for(line, True), unit_id, probes)
        if answer == "yes":
            yield _examine(bus_for(line, False), line, unit_id, profiles)
        else:
            yield Strange(unit_id, GARBLED) if answer == "garbled" else None


def _search_order() -> Iterator[tuple[Line, int]]:
    for units, lines in ((FIRST_UNITS, LINES), (NEAR_UNITS, LINES), (FAR_UNITS, COMMON_LINES)):
        for line in lines:
            for unit_id in units:
                yield line, unit_id


def _probe(bus: Bus, unit_id: int, probes: list[tuple[int, int]]) -> str:
    garbled = False
    for fc, addr in probes:
        try:
            bus.read(unit_id, fc, addr, 2)
            return "yes"
        except RefusedError:
            return "yes"
        except GarbledError:
            garbled = True
        except NoAnswerError:
            pass
    return "garbled" if garbled else "no"


def _examine(bus: Bus, line: Line, unit_id: int, profiles: list[Profile]) -> Found | Strange:
    # The richest profile first: a simpler model of the same family refuses the extra registers.
    for profile in sorted(profiles, key=lambda p: len(p.metrics), reverse=True):
        try:
            values = read_device(bus, unit_id, profile)
        except BusError:
            continue
        if _makes_sense(values):
            return Found(line, unit_id, profile)
    return Strange(unit_id, UNKNOWN_TYPE)


def _makes_sense(values: dict[str, float]) -> bool:
    return (
        45 <= values.get("freq", 0) <= 65
        and abs(values.get("pf_total", 0)) <= 1.05
        and any(10 < values.get(f"u_{phase}", 0) < 1_000_000 for phase in ("l1", "l2", "l3", "l12"))
    )
