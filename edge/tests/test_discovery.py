import threading
import time
from pathlib import Path

import pytest

from gsnl.config import Device, Line, Port, load_profiles
from gsnl.controllers import read_controller
from gsnl.controllers.read_controller import EARLIEST_SANE_CLOCK, ReadController
from gsnl.controllers.send_controller import SendController
from gsnl.models.outbox import Outbox
from gsnl.services import discovery
from gsnl.services.bus import SerialBus
from simulator.meter import Meter, SerialLine

PROFILES = load_profiles()
BY_CODE = {profile.code: profile for profile in PROFILES}
NOW = EARLIEST_SANE_CLOCK + 600
GRID = {"freq": 50.0, "pf_total": 0.95, "u_l1": 230.0, "p_total": 1000.0, "ea_import": 5.0}


@pytest.fixture(autouse=True)
def few_addresses(monkeypatch):
    monkeypatch.setattr(discovery, "FIRST_UNITS", range(1, 3))
    monkeypatch.setattr(discovery, "NEAR_UNITS", range(3, 5))
    monkeypatch.setattr(discovery, "FAR_UNITS", range(5, 7))
    monkeypatch.setattr(discovery, "ALL_UNITS", range(1, 7))


@pytest.fixture
def path(tmp_path):
    Outbox.create(tmp_path / "q.db")
    return tmp_path / "q.db"


def meter(kind, unit_id, **values):
    return Meter(BY_CODE[kind], unit_id, GRID | values, 1000 + unit_id)


def fast_bus(port, line, probing):
    retry = {"retries": 0, "settle": 0} if probing else {"settle": 0.01}
    return SerialBus(port.path, line.baudrate, line.parity, line.stopbits, timeout=0.03, **retry)


def controller(path, serial_line, line=None, devices=()):
    port = Port("RS485-1", serial_line.path, line, tuple(devices), auto=True)
    return ReadController(port, 60, path, PROFILES, open_bus=fast_bus)


def scan_all(reader, outbox):
    reader._scan_at = 0
    while reader.scan_step(outbox) and reader._scan:
        pass


def found(outbox):
    return [(d["device"], d["profile"]) for d in outbox.state()["port:RS485-1"]["devices"]]


@pytest.mark.parametrize("baudrate,parity", [(9600, "N"), (19200, "N"), (9600, "E"), (4800, "N")])
def test_finds_speed_address_and_type_then_reads(path, baudrate, parity):
    meters = [meter("at-mpm-i10", 1), meter("at-mpm-i20", 3), meter("elite-modbus", 6)]
    outbox = Outbox(path)
    with SerialLine(meters, baudrate=baudrate, parity=parity) as line:
        reader = controller(path, line)
        scan_all(reader, outbox)
        reader.cycle(outbox, NOW)
        reader._close()
    assert found(outbox) == [("rs485-1-001", "at-mpm-i10"), ("rs485-1-003", "at-mpm-i20"), ("rs485-1-006", "elite-modbus")]
    state = outbox.state()["port:RS485-1"]
    assert state["line"] == [baudrate, parity, 1] and not state["scanning"] and state["strange"] == []
    assert [d["serial"] for d in state["devices"]] == ["1001", "1003", "00000000000003ee"]
    assert [r.values["u_l1"] for _, r in outbox.oldest(10)] == [230, 230, 230]


@pytest.mark.parametrize("values", [{"freq": 0.0, "u_l1": 0.0}, {"freq": 5000.0}, {"u_l1": 0.0}])
def test_numbers_that_make_no_sense_are_reported_not_guessed(path, values):
    outbox = Outbox(path)
    with SerialLine([meter("at-mpm-i10", 2, **values)]) as line:
        reader = controller(path, line)
        scan_all(reader, outbox)
        reader._close()
    state = outbox.state()["port:RS485-1"]
    assert state["devices"] == [] and [s["unit_id"] for s in state["strange"]] == [2]


def test_two_meters_with_the_same_address_are_reported(path):
    clash = meter("at-mpm-i10", 1)
    clash.garble = True
    outbox = Outbox(path)
    with SerialLine([clash]) as line:
        reader = controller(path, line)
        scan_all(reader, outbox)
        reader._close()
    [strange] = outbox.state()["port:RS485-1"]["strange"]
    assert strange["unit_id"] == 1 and "trùng địa chỉ" in strange["reason"]


def test_an_empty_line_finds_nothing_and_tries_again_soon(path):
    outbox = Outbox(path)
    with SerialLine([]) as line:
        reader = controller(path, line)
        scan_all(reader, outbox)
        reader._close()
    assert found(outbox) == [] and 0 < reader._scan_at - time.monotonic() <= 30


def test_a_known_meter_that_went_silent_is_remembered_after_a_restart(path):
    outbox, first, second = Outbox(path), meter("at-mpm-i10", 1), meter("at-mpm-i10", 2)
    with SerialLine([first, second], baudrate=19200) as line:
        reader = controller(path, line)
        scan_all(reader, outbox)
        reader._close()
        reader.cycle(outbox, NOW - 60)
        reader._close()
        for row_id, _ in outbox.oldest(10):
            outbox.remove_up_to(row_id)
        first.mute = True
        outbox.forget_ports(keep={"RS485-1"})
        restarted = controller(path, line)
        restarted._restore(outbox)
        restarted.cycle(outbox, NOW)
        restarted._close()
    assert outbox.state()["error:rs485-1-001"] == "không trả lời"
    assert outbox.state()["device:rs485-1-001"]["ok_at"] == NOW - 60
    assert [d["serial"] for d in outbox.state()["port:RS485-1"]["devices"]] == ["1001", "1002"]
    assert [r.device for _, r in outbox.oldest(10)] == ["rs485-1-002"]


def test_a_declared_meter_keeps_its_name_and_others_are_added(path):
    outbox = Outbox(path)
    declared = Device("may-nen-khi", 1, BY_CODE["at-mpm-i10"])
    with SerialLine([meter("at-mpm-i10", 1), meter("at-mpm-i10", 2)]) as line:
        reader = controller(path, line, Line(), [declared])
        scan_all(reader, outbox)
        reader._close()
    assert found(outbox) == [("may-nen-khi", "at-mpm-i10"), ("rs485-1-002", "at-mpm-i10")]


def test_readings_stay_on_time_while_scanning(path, monkeypatch):
    monkeypatch.setattr(discovery, "ALL_UNITS", range(1, 248))
    monkeypatch.setattr(read_controller, "EARLIEST_SANE_CLOCK", 0)
    stop = threading.Event()
    with SerialLine([meter("at-mpm-i10", 1)]) as line:
        port = Port("RS485-1", line.path, None, (), auto=True)
        reader = ReadController(port, 2, path, PROFILES, open_bus=fast_bus)
        thread = threading.Thread(target=reader.run, args=(stop,))
        thread.start()
        time.sleep(9)
        still_scanning = reader._scan is not None
        stop.set()
        thread.join(5)
    assert not thread.is_alive() and still_scanning
    times = [r.ts for _, r in Outbox(path).oldest(10)]
    assert len(times) >= 3 and all(b - a == 2 for a, b in zip(times, times[1:]))


def test_the_server_is_told_about_devices_once_per_change(path):
    class Client:
        sent = []

        def announce(self, name, content):
            self.sent.append((name, [d["device"] for d in content["devices"]]))

    outbox, client, sender = Outbox(path), Client(), SendController(None, path)
    item = {"device": "rs485-1-001", "auto": True}
    sender.announce_devices(outbox, client)
    outbox.set_state("port:RS485-1", {"devices": [item]})
    sender.announce_devices(outbox, client)
    sender.announce_devices(outbox, client)
    assert client.sent == [("thiet-bi", []), ("thiet-bi", ["rs485-1-001"])]


def test_every_shipped_profile_can_be_recognised():
    needed = {"freq", "pf_total", "u_l1"}
    assert all(needed <= {m.key for m in p.metrics} for p in PROFILES)
    assert Path(discovery.__file__).exists()
