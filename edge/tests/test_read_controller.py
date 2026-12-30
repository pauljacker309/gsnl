import threading
from pathlib import Path

import pytest

from gsnl.config import Device, Port
from gsnl.controllers import read_controller
from gsnl.controllers.read_controller import EARLIEST_SANE_CLOCK, ReadController
from gsnl.models.outbox import Outbox
from gsnl.models.profile import load_profile
from gsnl.services.bus import PortError, SerialBus
from simulator.meter import Meter, SerialLine

PROFILES = Path(__file__).parents[2] / "profiles"
AT, AT20, ELITE = (load_profile(PROFILES / f"{n}.json") for n in ("at-mpm-i10", "at-mpm-i20", "elite-modbus"))
NOW = EARLIEST_SANE_CLOCK + 600


@pytest.fixture
def outbox(tmp_path):
    Outbox.create(tmp_path / "q.db")
    return Outbox(tmp_path / "q.db")


def controller(tmp_path, meters, devices, path):
    port = Port("RS485-1", path, 9600, "N", 1, tuple(devices))
    return ReadController(port, 60, tmp_path / "q.db", open_bus=lambda p: SerialBus(p.path, timeout=0.05, settle=0.01))


def saved(outbox):
    return [(r.device, r.ts, r.values["p_total"]) for _, r in outbox.oldest(100)]


def test_reads_two_brands_and_survives_a_dead_meter(tmp_path, outbox):
    meters = [Meter(AT, 1, {"p_total": 100.0}, 1), Meter(AT, 2, {"p_total": 200.0}, 2), Meter(ELITE, 3, {"p_total": 300.0}, 3)]
    devices = [Device("a", 1, AT), Device("b", 2, AT), Device("c", 3, ELITE)]
    with SerialLine(meters) as line:
        reader = controller(tmp_path, meters, devices, line.path)
        reader.cycle(outbox, NOW)
        meters[1].mute = True
        reader.cycle(outbox, NOW + 60)
        assert outbox.state()["error:b"] == "không trả lời"
        meters[1].mute = False
        reader.cycle(outbox, NOW + 120)
    assert saved(outbox) == [
        ("a", NOW, 100), ("b", NOW, 200), ("c", NOW, 300),
        ("a", NOW + 60, 100), ("c", NOW + 60, 300),
        ("a", NOW + 120, 100), ("b", NOW + 120, 200), ("c", NOW + 120, 300),
    ]
    assert outbox.state()["error:b"] is None


def test_elite_with_the_wrong_energy_unit_is_never_saved(tmp_path, outbox):
    meter = Meter(ELITE, 1, {"p_total": 1.0}, 1)
    meter.set_word(3, 0x0053, 0x3F80)
    with SerialLine([meter]) as line:
        reader = controller(tmp_path, [meter], [Device("c", 1, ELITE)], line.path)
        reader.cycle(outbox, NOW)
        assert saved(outbox) == [] and "None" in outbox.state()["error:c"]
        meter.set_word(3, 0x0053, 0)
        reader.cycle(outbox, NOW + 60)
    assert len(saved(outbox)) == 1


def test_missing_port_is_retried(tmp_path, outbox):
    meter = Meter(AT, 1, {"p_total": 1.0}, 1)
    with SerialLine([meter]) as line:
        answers = iter([PortError("không có cổng này"), SerialBus(line.path)])

        def open_bus(_port):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        reader = controller(tmp_path, [meter], [Device("a", 1, AT)], line.path)
        reader._open_bus = open_bus
        reader.cycle(outbox, NOW)
        assert "không có cổng này" in outbox.state()["error:a"]
        reader.cycle(outbox, NOW + 60)
    assert len(saved(outbox)) == 1


def test_nothing_is_saved_before_the_clock_is_set(tmp_path, outbox):
    reader = controller(tmp_path, [], [Device("a", 1, AT)], "/dev/none")
    reader.cycle(outbox, EARLIEST_SANE_CLOCK - 1)
    assert outbox.count() == 0 and outbox.state() == {}


def test_only_reading_functions_reach_the_meter(tmp_path, outbox):
    meter = Meter(AT20, 1, {"p_total": 1.0}, 1)
    with SerialLine([meter]) as line:
        controller(tmp_path, [meter], [Device("a", 1, AT20)], line.path).cycle(outbox, NOW)
    assert {fc for fc, _, _ in meter.requests} <= {3, 4}


def test_times_are_whole_intervals_even_when_the_clock_jumps(tmp_path, outbox, monkeypatch):
    times, clock = [], [NOW + 0.0]
    stop = threading.Event()
    reader = ReadController(Port("x", "/dev/none", 9600, "N", 1, ()), 60, tmp_path / "q.db", clock=lambda: clock[0])
    jumps = {NOW + 30: NOW + 86_400 + 5, NOW + 86_400 + 65: NOW + 3600}

    def wait(seconds):
        clock[0] = jumps.pop(clock[0], clock[0] + seconds)
        return False

    def cycle(_outbox, ts):
        times.append(ts)
        if len(times) == 4:
            stop.set()

    monkeypatch.setattr(stop, "wait", wait)
    monkeypatch.setattr(reader, "cycle", cycle)
    reader.run(stop)
    assert times[0] == NOW and all(ts % 60 == 0 for ts in times[1:])
    assert times[1] == (NOW + 86_405) // 60 * 60
    assert all(ts <= clock[0] + 86_400 for ts in times)


def test_fake_port_gives_moving_plausible_numbers(tmp_path, outbox):
    port = Port("thu", "gia-lap", 9600, "N", 1, (Device("thu-1", 1, AT), Device("thu-2", 2, ELITE)))
    reader = ReadController(port, 60, tmp_path / "q.db")
    reader.cycle(outbox, NOW)
    reader._close()
    [(_, first), (_, second)] = outbox.oldest(10)
    assert 225 < first.values["u_l1"] < 235 and first.values["ea_import"] > 1000
    assert second.values["p_total"] != first.values["p_total"]
    assert read_controller.SLOW_BLOCK_SECONDS == 60
