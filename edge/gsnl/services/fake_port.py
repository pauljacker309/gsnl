"""A pretend RS485 line, to test the whole path to the server before any meter is wired."""

import math
import time

from gsnl.config import Port
from gsnl.services.bus import SerialBus
from simulator.meter import Meter, SerialLine

ENERGY_STARTS_AT = 1_798_000_000


class FakeBus:
    """Behaves like SerialBus. The numbers move so that charts and kWh can be checked."""

    def __init__(self, port: Port):
        self._devices = port.devices
        self._meters = {d.unit_id: Meter(d.profile, d.unit_id, {}, d.unit_id) for d in port.devices}
        self._line = SerialLine(list(self._meters.values()))
        self._line.__enter__()
        self._bus = SerialBus(self._line.path)

    def read(self, unit_id: int, fc: int, addr: int, count: int) -> list[int]:
        device = next(d for d in self._devices if d.unit_id == unit_id)
        self._meters[unit_id].set_values(device.profile, fake_values(unit_id, time.time()))
        return self._bus.read(unit_id, fc, addr, count)

    def close(self) -> None:
        self._bus.close()
        self._line.__exit__(None, None, None)


def fake_values(unit_id: int, now: float) -> dict[str, float]:
    power = 5000 + 500 * unit_id + 1500 * math.sin(now / 600)
    volts, phase_power = 230 + math.sin(now / 90), power / 3
    values = {"freq": 50.0, "pf_total": 0.95, "p_total": power, "s_total": power / 0.95}
    for phase in ("l1", "l2", "l3"):
        values |= {f"u_{phase}": volts, f"i_{phase}": phase_power / 0.95 / volts, f"p_{phase}": phase_power}
    values["ea_import"] = 1000 + (now - ENERGY_STARTS_AT) / 3600 * 5
    return values
