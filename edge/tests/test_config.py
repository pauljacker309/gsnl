import stat

import pytest

from gsnl.config import ConfigError, load_config, load_server, make_server, save_server

GOOD = """
chu_ky_giay = 60
[[cong]]
ten = "RS485-1"
duong_dan = "/dev/ttyS2"
[[cong.dong_ho]]
ma = "may-nen-khi"
dia_chi = 1
loai = "at-mpm-i10"
[[cong.dong_ho]]
ma = "lo-say"
dia_chi = 2
loai = "at-mpm-i10"
[[cong]]
ten = "RS485-2"
duong_dan = "/dev/ttyS1"
[[cong.dong_ho]]
ma = "tu-tong"
dia_chi = 1
loai = "elite-modbus"
"""


def load(tmp_path, text):
    path = tmp_path / "dong-ho.toml"
    path.write_text(text, "utf-8")
    return load_config(path)


def test_same_address_on_two_ports_is_allowed(tmp_path):
    config = load(tmp_path, GOOD)
    assert [(p.name, p.line.baudrate, [d.code for d in p.devices]) for p in config.ports] == [
        ("RS485-1", 9600, ["may-nen-khi", "lo-say"]),
        ("RS485-2", 9600, ["tu-tong"]),
    ]


@pytest.mark.parametrize("old,new,message", [
    ("dia_chi = 2", "dia_chi = 1", "trùng dia_chi"),
    ('"lo-say"', '"may-nen-khi"', "trùng mã đồng hồ"),
    ("/dev/ttyS1", "/dev/ttyS2", "trùng đường dẫn"),
    ('"lo-say"', '"Lò sấy"', "không dấu"),
    ('"lo-say"', '"thu-lo-say"', "gia-lap"),
    ('"elite-modbus"', '"elite"', "loai phải là"),
    ("dia_chi = 2", "dia_chi = 248", "1 đến 247"),
    ("dia_chi = 2", 'dia_chi = "2"', "1 đến 247"),
    ("chu_ky_giay = 60", "chu_ky_giay = 1", "5 đến 3600"),
    ("chu_ky_giay = 60", "chu_ki = 60", "không hiểu chu_ki"),
    ('"/dev/ttyS1"', '"/dev/ttyS1"\nbaud = 9601', "baud phải"),
    ("[[cong]]", "[[cong", "viết sai"),
])
def test_mistakes_are_explained(tmp_path, old, new, message):
    with pytest.raises(ConfigError, match=message):
        load(tmp_path, GOOD.replace(old, new, 1))


def test_missing_file_is_explained(tmp_path):
    with pytest.raises(ConfigError, match="không có file"):
        load_config(tmp_path / "x.toml")


def test_server_is_saved_privately_and_read_back(tmp_path):
    path = tmp_path / "server.toml"
    assert load_server(path) is None
    server = make_server("mqtt.congty.vn", 8883, "cp2b-a01", 'mật "khẩu" \\ 1')
    save_server(path, server)
    assert load_server(path) == server and server.tls
    assert stat.S_IMODE(path.stat().st_mode) & 0o007 == 0
    assert "khẩu" not in repr(server)


@pytest.mark.parametrize("values", [
    ("mqtt://x", 1883, "a", "b"), ("x", 0, "a", "b"), ("x", 1883, "a/b", "b"), ("x", 1883, "a", ""),
])
def test_bad_server_is_refused(values):
    with pytest.raises(ConfigError):
        make_server(*values)


AUTO = 'tu_do = true\n[[cong]]\nten = "RS485-1"\nduong_dan = "/dev/ttyS2"\n'


def test_auto_ports_need_no_meters_and_find_the_speed(tmp_path):
    [port] = load(tmp_path, AUTO).ports
    assert port.auto and port.line is None and port.devices == ()
    [fixed] = load(tmp_path, AUTO + "baud = 19200\n").ports
    assert fixed.auto and fixed.line.baudrate == 19200


def test_without_auto_a_port_needs_meters(tmp_path):
    with pytest.raises(ConfigError, match="tu_do = true"):
        load(tmp_path, AUTO.replace("true", "false"))
