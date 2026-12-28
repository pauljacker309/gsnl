from pathlib import Path

import pytest

from gsnl import cli
from gsnl.profile import load_profile
from simulator.meter import Meter, SerialLine

PROFILES = Path(__file__).parents[2] / "profiles"
AT = load_profile(PROFILES / "at-mpm-i10.json")
ELITE = load_profile(PROFILES / "elite-modbus.json")
VALUES = {"u_l1": 230.2, "p_total": 6850.0, "ea_import": 1250.65}


class Line:
    def __init__(self, path, at, elite):
        self.path, self.at, self.elite = path, at, elite

    def run(self, *args):
        return cli.main(["--port", self.path, *args])


@pytest.fixture
def line():
    at, elite = Meter(AT, 1, VALUES, serial=0x20260512), Meter(ELITE, 2, VALUES, serial=0x99)
    with SerialLine([at, elite]) as serial_line:
        yield Line(serial_line.path, at, elite)


def row(output, key):
    return next(line.split() for line in output.splitlines() if line.split()[:1] == [key])


def test_reads_a_meter(line, capsys):
    assert line.run("--unit", "1", "--profile", "at-mpm-i10") == 0
    output = capsys.readouterr().out
    assert row(output, "u_l1") == ["u_l1", "230.20", "V"]
    assert row(output, "ea_import") == ["ea_import", "1250.65", "kWh"]
    assert f"Serial: {0x20260512}" in output


def test_profile_can_be_a_file_path(line, capsys):
    assert line.run("--unit", "2", "--profile", str(PROFILES / "elite-modbus.json")) == 0
    assert row(capsys.readouterr().out, "p_total") == ["p_total", "6850.00", "W"]


def test_silent_meter_exits_2(line, capsys):
    line.at.mute = True
    assert line.run("--unit", "1", "--profile", "at-mpm-i10") == 2
    captured = capsys.readouterr()
    assert "Không trả lời" in captured.err
    assert captured.out == ""


def test_refused_register_is_not_called_silence(line, capsys):
    line.at.broken_addrs.add(0x0600)
    assert line.run("--unit", "1", "--profile", "at-mpm-i10") == 2
    error = capsys.readouterr().err
    assert "Có trả lời nhưng không đọc được" in error
    assert "Không trả lời" not in error


def test_wrong_energy_unit_exits_3_and_shows_no_values(line, capsys):
    line.elite.set_word(3, 0x0053, 0x3F80)
    assert line.run("--unit", "2", "--profile", "elite-modbus") == 3
    captured = capsys.readouterr()
    assert "None" in captured.err
    assert captured.out == ""


def test_watch_also_refuses_a_wrong_energy_unit(line, monkeypatch):
    monkeypatch.setattr(cli, "sleep", lambda _: pytest.fail("đã bắt đầu theo dõi"))
    line.elite.set_word(3, 0x0053, 0x3F80)
    assert line.run("--unit", "2", "--profile", "elite-modbus", "--watch", "5") == 3


def test_unverifiable_energy_unit_shows_values_with_a_warning(line, capsys):
    line.elite.broken_addrs.add(0x0052)
    assert line.run("--unit", "2", "--profile", "elite-modbus") == 0
    captured = capsys.readouterr()
    assert row(captured.out, "u_l1")[1] == "230.20"
    assert "Chưa kiểm được cài đặt" in captured.err


def test_unreadable_serial_number_does_not_hide_the_values(line, capsys):
    line.at.broken_addrs.add(0x6600)
    assert line.run("--unit", "1", "--profile", "at-mpm-i10") == 0
    output = capsys.readouterr().out
    assert "Serial: không đọc được" in output
    assert row(output, "u_l1")[1] == "230.20"


def test_raw_prints_words_in_hex(line, capsys):
    assert line.run("--unit", "1", "--raw", "4", "0", "2") == 0
    assert capsys.readouterr().out.strip() == "4366 3333"
    assert line.run("--unit", "2", "--raw", "3", "0x64", "2") == 0
    assert capsys.readouterr().out.strip() == "3333 4366"


def test_scan_finds_meters_even_of_another_type(line, capsys, monkeypatch):
    monkeypatch.setattr(cli, "SCAN_UNITS", range(1, 5))
    assert line.run("--scan", "--profile", "at-mpm-i10") == 0
    output = capsys.readouterr().out
    assert f"Địa chỉ 1: serial {0x20260512}" in output
    assert "Địa chỉ 2: có trả lời, nhưng không khớp loại này" in output
    assert "Địa chỉ 3" not in output


def test_scan_finding_nothing_exits_2(line, capsys, monkeypatch):
    monkeypatch.setattr(cli, "SCAN_UNITS", range(10, 12))
    assert line.run("--scan", "--profile", "at-mpm-i10") == 2


def test_watch_counts_errors_until_stopped(line, capsys, monkeypatch):
    waits = []

    def fake_sleep(seconds):
        waits.append(seconds)
        line.at.mute = len(waits) == 1
        if len(waits) == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "sleep", fake_sleep)
    assert line.run("--unit", "1", "--profile", "at-mpm-i10", "--watch", "5") == 0
    assert "3 lần đọc, 1 lỗi" in capsys.readouterr().out


def test_watch_stops_when_the_port_disappears(capsys, monkeypatch):
    serial_line = SerialLine([Meter(AT, 1, VALUES, serial=1)])
    serial_line.__enter__()
    monkeypatch.setattr(cli, "sleep", lambda _: serial_line.__exit__())
    arguments = ["--port", serial_line.path, "--unit", "1", "--profile", "at-mpm-i10", "--watch", "5"]
    assert cli.main(arguments) == 1
    assert "Mất cổng" in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        ["--unit", "1"],
        ["--profile", "at-mpm-i10"],
        ["--unit", "248", "--profile", "at-mpm-i10"],
        ["--unit", "1", "--profile", "khong-co"],
        ["--unit", "1", "--raw", "6", "0", "1"],
        ["--unit", "1", "--raw", "4", "0", "126"],
        ["--unit", "1", "--profile", "at-mpm-i10", "--watch", "0"],
    ],
)
def test_bad_arguments_exit_1_without_touching_the_line(line, args):
    with pytest.raises(SystemExit) as stop:
        line.run(*args)
    assert stop.value.code == 1
    assert line.at.requests == []


def test_missing_port_exits_1(capsys):
    assert cli.main(["--port", "/dev/khong-co", "--unit", "1", "--profile", "at-mpm-i10"]) == 1
    assert "Không mở được cổng" in capsys.readouterr().err
