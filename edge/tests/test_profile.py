import copy, json, struct
from pathlib import Path
import pytest
from gsnl.models.profile import ProfileError, decode_block, decode_words, load_profile

PROFILES = Path(__file__).parents[2] / "profiles"

def test_f32_big_from_at_mpm_manual():
    assert decode_words([0x4366, 0x3334], "f32", "big") == pytest.approx(230.2, abs=1e-4)

def test_f32_little_for_elite():
    assert decode_words([0x3333, 0x4366], "f32", "little") == pytest.approx(230.2, abs=1e-4)

def test_f64_little():
    words = list(struct.unpack(">4H", struct.pack(">d", 1250650.0)))[::-1]
    assert decode_words(words, "f64", "little") == 1250650.0

def test_hex_ignores_word_order():
    assert decode_words([0x2026, 0x0512], "hex", "little") == "20260512"

@pytest.mark.parametrize("path", sorted(PROFILES.glob("*.json")), ids=lambda p: p.stem)
def test_shipped_profiles_load(path):
    profile = load_profile(path)
    assert all(b.fc in (3, 4) and b.count <= 125 for b in profile.reads)

def test_scale_is_applied_and_nan_is_dropped():
    profile = load_profile(PROFILES / "elite-modbus.json")
    block = next(b for b in profile.reads if b.addr == 0x0258)
    words = [0] * block.count
    words[0:4] = list(struct.unpack(">4H", struct.pack(">d", 1250650.0)))[::-1]
    words[4:8] = list(struct.unpack(">4H", struct.pack(">d", float("nan"))))[::-1]
    words[8:12] = list(struct.unpack(">4H", struct.pack(">d", float("inf"))))[::-1]
    values = decode_block(profile, block, words)
    assert values["ea_import"] == pytest.approx(1250.65)
    assert "ea_export" not in values
    assert "ea_net" not in values

@pytest.mark.parametrize("change", [
    lambda p: p["metrics"][0].update(addr="0x9999"),
    lambda p: p["metrics"][1].update(key=p["metrics"][0]["key"]),
    lambda p: p["read"][0].update(fc=6),
    lambda p: p["read"][0].update(count=126),
    lambda p: p["energy_metric"].update(total="khong_co"),
    lambda p: p["energy_metric"].pop("total"),
    lambda p: p["keep_max"].append("khong_co"),
    lambda p: p.pop("name"),
    lambda p: p.update(metrics=[], keep_max=[], energy_metric={}, channels=[]),
    lambda p: p.update(read=None),
    lambda p: p.update(word_order="middle"),
    lambda p: p["read"][0].update(addr="0xZZ"),
    lambda p: p["read"][0].update(addr=0),
    lambda p: p["read"][0].update(count="70"),
    lambda p: p["read"][0].update(count=70.0),
    lambda p: p["read"][0].update(fc=4.0),
    lambda p: p["read"][0].update(every_seconds=-1),
    lambda p: p["read"].append({"fc": 4, "addr": "0x0000", "count": 10, "every_seconds": 0}),
    lambda p: p["metrics"][34].update(addr="0x0045"),
    lambda p: p["metrics"][0].update(scale="1"),
    lambda p: p["metrics"][0].update(scale=0),
    lambda p: p["metrics"][0].update(type="f16"),
    lambda p: p["metrics"][0].update(kind="khac"),
    lambda p: p.update(identity=None),
    lambda p: p["identity"].pop("fc"),
    lambda p: p["identity"].update(fc=6),
    lambda p: p["identity"].update(type="f16"),
    lambda p: p["identity"].update(count=3),
    lambda p: p.update(precheck=None),
    lambda p: p.update(precheck=[{"fc": 3, "addr": "0x0052", "count": 2, "type": "f32", "equals": 0}]),
    lambda p: p.update(precheck=[{"fc": 16, "addr": "0x0052", "count": 2, "type": "f32", "equals": 0, "message": "x"}]),
])
def test_bad_profile_is_rejected(change):
    raw = copy.deepcopy(json.loads((PROFILES / "at-mpm-i10.json").read_text()))
    change(raw)
    with pytest.raises(ProfileError):
        load_profile(raw)


@pytest.mark.parametrize("content", [b"{", b"[]", b"\xff\xfe\x00", b"null"])
def test_unreadable_file_is_rejected(tmp_path, content):
    path = tmp_path / "hong.json"
    path.write_bytes(content)
    with pytest.raises(ProfileError):
        load_profile(path)
