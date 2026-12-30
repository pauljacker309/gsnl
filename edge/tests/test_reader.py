from pathlib import Path
import pytest
from gsnl.services.bus import BusError, SerialBus
from gsnl.models.profile import load_profile
from gsnl.services.reader import PrecheckError, identify, read_device, run_precheck
from simulator.meter import Meter, SerialLine

PROFILES = Path(__file__).parents[2] / "profiles"
AT = load_profile(PROFILES / "at-mpm-i10.json")
ELITE = load_profile(PROFILES / "elite-modbus.json")
VALUES = {"u_l1": 230.2, "i_l1": 10.5, "p_total": 6850.0, "ea_import": 1250.65}

@pytest.fixture
def line():
    meters = [Meter(AT, 1, VALUES, serial=0x20260512), Meter(ELITE, 2, VALUES, serial=0x99)]
    with SerialLine(meters) as serial_line:
        bus = SerialBus(serial_line.path, timeout=0.1)
        yield bus, meters
        bus.close()

@pytest.mark.parametrize("unit_id,profile", [(1, AT), (2, ELITE)])
def test_two_brands_give_the_same_names_and_units(line, unit_id, profile):
    values = read_device(line[0], unit_id, profile)
    assert {k: round(values[k], 2) for k in VALUES} == VALUES

def test_silent_meter_raises(line):
    line[1][0].mute = True
    with pytest.raises(BusError):
        read_device(line[0], 1, AT)
    assert read_device(line[0], 2, ELITE)["u_l1"] == pytest.approx(230.2, abs=0.01)

def test_one_broken_block_discards_the_whole_reading(line):
    line[1][0].broken_addrs.add(0x0600)
    with pytest.raises(BusError):
        read_device(line[0], 1, AT)

def test_identify_reads_the_serial_number(line):
    assert identify(line[0], 1, AT) == str(0x20260512)
    assert identify(line[0], 2, ELITE) == "0000000000000099"

def test_elite_with_wrong_energy_unit_is_refused(line):
    run_precheck(line[0], 2, ELITE)
    line[1][1].set_word(3, 0x0053, 0x3F80)  # 1.0 = kilo
    with pytest.raises(PrecheckError, match="None"):
        run_precheck(line[0], 2, ELITE)
