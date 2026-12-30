"""Read the two files a technician fills in: the meters on site, and the connection to the server."""

import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from gsnl.models.profile import Profile, ProfileError, load_profile

PROFILES_DIR = Path(__file__).parents[2] / "profiles"
CONFIG_DIR = Path(os.environ.get("GSNL_CONFIG_DIR", "/etc/gsnl"))
METERS_FILE = CONFIG_DIR / "dong-ho.toml"
SERVER_FILE = CONFIG_DIR / "server.toml"
OUTBOX_FILE = Path(os.environ.get("GSNL_DATA_DIR", "/var/lib/gsnl")) / "hang-cho.db"

FAKE_PORT = "gia-lap"
FAKE_CODE_PREFIX = "thu-"
CODE_PATTERN = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
BAUD_RATES = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
TLS_PORT = 8883


class ConfigError(Exception):
    """The file is wrong. The message says what to fix, in Vietnamese."""


@dataclass(frozen=True)
class Device:
    code: str
    unit_id: int
    profile: Profile


@dataclass(frozen=True)
class Line:
    baudrate: int = 9600
    parity: str = "N"
    stopbits: int = 1


@dataclass(frozen=True)
class Port:
    """`line` is None when the speed is not declared and has to be found."""

    name: str
    path: str
    line: Line | None
    devices: tuple[Device, ...]
    auto: bool = False

    @property
    def is_fake(self) -> bool:
        return self.path == FAKE_PORT


@dataclass(frozen=True)
class Config:
    interval: int
    ports: tuple[Port, ...]


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    gateway: str
    password: str

    @property
    def tls(self) -> bool:
        return self.port == TLS_PORT

    def __repr__(self) -> str:
        return f"Server({self.gateway}@{self.host}:{self.port})"


def load_config(path: Path) -> Config:
    raw = _read_toml(path)
    _only_known_keys(raw, {"tu_do", "chu_ky_giay", "cong"}, path.name)
    auto = raw.get("tu_do", False)
    if not isinstance(auto, bool):
        raise ConfigError("tu_do phải là true hoặc false")
    interval = raw.get("chu_ky_giay", 60)
    if not _is_int(interval, 5, 3600):
        raise ConfigError("chu_ky_giay phải là số từ 5 đến 3600")
    ports = raw.get("cong")
    if not isinstance(ports, list) or not ports:
        raise ConfigError("chưa khai báo cổng nào ([[cong]])")
    config = Config(interval, tuple(_port(port, auto) for port in ports))
    _no_duplicates([port.name for port in config.ports], "tên cổng")
    _no_duplicates([port.path for port in config.ports], "đường dẫn cổng")
    _no_duplicates([device.code for port in config.ports for device in port.devices], "mã đồng hồ")
    return config


def _port(raw: object, auto: bool) -> Port:
    if not isinstance(raw, dict):
        raise ConfigError("mỗi cổng phải viết dạng [[cong]]")
    name = raw.get("ten")
    if not isinstance(name, str) or not name:
        raise ConfigError("có cổng chưa đặt ten")
    _only_known_keys(raw, {"ten", "duong_dan", "baud", "parity", "stopbits", "dong_ho"}, f"cổng {name}")
    path = raw.get("duong_dan")
    if not isinstance(path, str) or not (path == FAKE_PORT or path.startswith("/dev/")):
        raise ConfigError(f"cổng {name}: duong_dan phải dạng /dev/ttyS2")
    baudrate, parity, stopbits = raw.get("baud", 9600), raw.get("parity", "N"), raw.get("stopbits", 1)
    if baudrate not in BAUD_RATES:
        raise ConfigError(f"cổng {name}: baud phải là một trong {', '.join(map(str, BAUD_RATES))}")
    if parity not in ("N", "E", "O") or stopbits not in (1, 2):
        raise ConfigError(f'cổng {name}: parity là "N", "E" hoặc "O"; stopbits là 1 hoặc 2')
    auto = auto and path != FAKE_PORT
    devices = raw.get("dong_ho", [])
    if not isinstance(devices, list) or not (devices or auto):
        raise ConfigError(f"cổng {name}: chưa có đồng hồ nào ([[cong.dong_ho]]), hoặc đặt tu_do = true")
    find_speed = auto and not devices and not {"baud", "parity", "stopbits"} & set(raw)
    line = None if find_speed else Line(baudrate, parity, stopbits)
    port = Port(name, path, line, tuple(_device(name, device) for device in devices), auto)
    _no_duplicates([device.unit_id for device in port.devices], f"dia_chi trên cổng {name}")
    for device in port.devices:
        if port.is_fake != device.code.startswith(FAKE_CODE_PREFIX):
            raise ConfigError(
                f'{device.code}: mã bắt đầu bằng "{FAKE_CODE_PREFIX}" chỉ dùng cho cổng "{FAKE_PORT}", và ngược lại'
            )
    return port


def _device(port_name: str, raw: object) -> Device:
    if not isinstance(raw, dict):
        raise ConfigError(f"cổng {port_name}: mỗi đồng hồ phải viết dạng [[cong.dong_ho]]")
    code, unit_id, kind = raw.get("ma"), raw.get("dia_chi"), raw.get("loai")
    if not isinstance(code, str) or not CODE_PATTERN.fullmatch(code):
        raise ConfigError(f"cổng {port_name}: ma chỉ gồm chữ thường không dấu, số và dấu gạch, ví dụ may-nen-khi")
    _only_known_keys(raw, {"ma", "dia_chi", "loai"}, code)
    if not _is_int(unit_id, 1, 247):
        raise ConfigError(f"{code}: dia_chi phải từ 1 đến 247")
    known = sorted(path.stem for path in PROFILES_DIR.glob("*.json"))
    if kind not in known:
        raise ConfigError(f"{code}: loai phải là một trong {', '.join(known)}")
    try:
        return Device(code, unit_id, load_profile(PROFILES_DIR / f"{kind}.json"))
    except ProfileError as error:
        raise ConfigError(f"{code}: bảng thanh ghi {kind} bị lỗi: {error}") from error


def load_profiles() -> list[Profile]:
    return [load_profile(path) for path in sorted(PROFILES_DIR.glob("*.json"))]


def load_server(path: Path) -> Server | None:
    """None when the technician has not run gsnl-setup yet."""
    if not path.exists():
        return None
    raw = _read_toml(path)
    try:
        return make_server(raw["dia_chi"], raw["cong"], raw["ma_cp2b"], raw["mat_khau"])
    except KeyError as error:
        raise ConfigError(f"{path.name}: thiếu {error}") from error


def make_server(host: str, port: int, gateway: str, password: str) -> Server:
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise ConfigError("địa chỉ server chỉ gồm tên miền hoặc IP, không có mqtt:// ở đầu")
    if not _is_int(port, 1, 65535):
        raise ConfigError("cổng server phải từ 1 đến 65535")
    if not isinstance(gateway, str) or not CODE_PATTERN.fullmatch(gateway):
        raise ConfigError("mã CP2B chỉ gồm chữ thường không dấu, số và dấu gạch, ví dụ cp2b-a01")
    if not isinstance(password, str) or not password:
        raise ConfigError("mật khẩu đang trống")
    return Server(host, port, gateway, password)


def save_server(path: Path, server: Server) -> None:
    """Replace the file in one step. The group may read it, others may not."""
    lines = {"dia_chi": server.host, "cong": server.port, "ma_cp2b": server.gateway, "mat_khau": server.password}
    text = "".join(f"{key} = {json.dumps(value)}\n" for key, value in lines.items())
    temporary = path.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640), "w", encoding="utf-8") as file:
        file.write(text)
    os.chown(temporary, -1, path.parent.stat().st_gid)
    temporary.replace(path)


def _read_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text("utf-8"))
    except FileNotFoundError as error:
        raise ConfigError(f"không có file {path}") from error
    except PermissionError as error:
        raise ConfigError(f"không có quyền đọc {path}, hãy thêm sudo") from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path.name} viết sai: {error}") from error


def _only_known_keys(raw: dict, known: set[str], where: str) -> None:
    if unknown := sorted(set(raw) - known):
        raise ConfigError(f"{where}: không hiểu {', '.join(unknown)}")


def _no_duplicates(values: list, what: str) -> None:
    if repeated := sorted({value for value in values if values.count(value) > 1}):
        raise ConfigError(f"trùng {what}: {', '.join(map(str, repeated))}")


def _is_int(value: object, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
