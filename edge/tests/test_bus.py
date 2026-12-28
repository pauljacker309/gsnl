from pathlib import Path

import pytest

from gsnl.bus import BusError, PortError, SerialBus
from gsnl.profile import load_profile
from gsnl.reader import read_device
from simulator.meter import Meter, SerialLine

PROFILES = Path(__file__).parents[2] / "profiles"
AT_I20 = load_profile(PROFILES / "at-mpm-i20.json")


@pytest.fixture
def meter():
    return Meter(AT_I20, 1, {"u_l1": 230.2, "thdi_l1": 4.5}, serial=1)


@pytest.fixture
def bus(meter):
    with SerialLine([meter]) as line:
        bus = SerialBus(line.path, timeout=0.1)
        yield bus
        bus.close()


@pytest.mark.parametrize("function_code", [5, 6, 16])
def test_write_function_codes_never_reach_the_line(bus, meter, function_code):
    with pytest.raises(ValueError):
        bus.read(1, function_code, 0, 2)
    assert meter.requests == []


def test_one_lost_request_is_retried(bus, meter):
    meter.drop_next = 1
    assert bus.read(1, 4, 0, 2) == [0x4366, 0x3333]


def test_two_lost_requests_are_a_failure(bus, meter):
    meter.drop_next = 2
    with pytest.raises(BusError):
        bus.read(1, 4, 0, 2)


def test_missing_port_is_reported_as_a_port_problem():
    with pytest.raises(PortError):
        SerialBus("/dev/khong-co-cong-nay")


def test_port_lost_while_running_is_not_blamed_on_the_meter(meter):
    with SerialLine([meter]) as line:
        bus = SerialBus(line.path, timeout=0.1)
        assert bus.read(1, 4, 0, 2) == [0x4366, 0x3333]
    with pytest.raises(PortError):
        bus.read(1, 4, 0, 2)
    bus.close()


def test_slow_blocks_are_read_only_when_asked(bus, meter):
    assert read_device(bus, 1, AT_I20)["thdi_l1"] == pytest.approx(4.5)
    assert "thdi_l1" not in read_device(bus, 1, AT_I20, include_slow=False)
