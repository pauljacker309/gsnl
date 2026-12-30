import termios
from pathlib import Path

import pytest

from gsnl.services.bus import GarbledError, NoAnswerError, PortError, RefusedError, SerialBus
from gsnl.models.profile import load_profile
from gsnl.services.reader import read_device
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
    with pytest.raises(NoAnswerError):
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


@pytest.mark.parametrize("baudrate", [2400, 9600])
def test_long_reply_from_a_slow_meter_is_read_at_any_speed(meter, baudrate):
    meter.latency = 0.2
    with SerialLine([meter], baudrate=baudrate, paced=True) as line:
        bus = SerialBus(line.path, baudrate=baudrate)
        assert bus.read(1, 4, 0, 70)[:2] == [0x4366, 0x3333]
        bus.close()
    assert len(meter.requests) == 1


@pytest.mark.parametrize(
    "settings",
    [{"baudrate": 19200}, {"parity": "E"}, {"parity": "O"}, {"stopbits": 2}],
)
def test_line_settings_are_applied(meter, settings):
    with SerialLine([meter], **settings) as line:
        bus = SerialBus(line.path, timeout=0.1, **settings)
        assert bus.read(1, 4, 0, 2) == [0x4366, 0x3333]
        bus.close()
        bus = SerialBus(line.path, timeout=0.1)
        with pytest.raises(NoAnswerError):
            bus.read(1, 4, 0, 2)
        bus.close()


def test_late_reply_is_never_taken_for_another_block():
    meter = Meter(AT_I20, 1, {"pd_total": 1111.0, "pdmax_total": 9999.0}, serial=1)
    with SerialLine([meter], paced=True) as line:
        bus = SerialBus(line.path, timeout=0.1)
        meter.extra_delays = [0.15]
        values = read_device(bus, 1, AT_I20)
        meter.extra_delays = [0, 0, 0, 0.15]
        values = read_device(bus, 1, AT_I20)
        bus.close()
    assert (values["pd_total"], values["pdmax_total"]) == (1111.0, 9999.0)


def test_port_can_be_used_by_one_program_only(meter):
    with SerialLine([meter]) as line:
        first = SerialBus(line.path, timeout=0.1)
        with pytest.raises(PortError, match="chương trình khác"):
            SerialBus(line.path)
        first.close()
        SerialBus(line.path).close()


def test_unplugged_usb_adapter_on_linux_is_a_port_problem(bus, monkeypatch):
    def hang_up(*_):
        raise termios.error(5, "Input/output error")

    monkeypatch.setattr(termios, "tcflush", hang_up)
    with pytest.raises(PortError):
        bus.read(1, 4, 0, 2)


def test_refusal_and_garbage_are_told_apart(bus, meter):
    with pytest.raises(RefusedError, match="0x5000"):
        bus.read(1, 4, 0x5000, 2)
    assert len(meter.requests) == 1
    meter.garble = True
    with pytest.raises(GarbledError):
        bus.read(1, 4, 0, 2)
