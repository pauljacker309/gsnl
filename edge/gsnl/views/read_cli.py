"""gsnl-read: read one meter from the command line, to check wiring and profiles on site."""

import argparse
import math
import sys
from pathlib import Path
from time import monotonic, sleep, strftime

from gsnl.services.bus import (
    BusError,
    GarbledError,
    NoAnswerError,
    PortError,
    RefusedError,
    SerialBus,
)
from gsnl.models.profile import MAX_REGISTERS_PER_READ, Profile, ProfileError, load_profile
from gsnl.services.reader import PrecheckError, identify, read_device, run_precheck

PROFILES_DIR = Path(__file__).parents[3] / "profiles"
SCAN_UNITS = range(1, 248)
BAUD_RATES = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]

WATCHED = ("u_l1", "i_l1", "p_total", "ea_import")
GARBLED_HINT = (
    "Thường do sai baud hoặc parity, hai đồng hồ trùng địa chỉ, dây nhiễu, hoặc đảo dây A/B."
)

EXIT_OK = 0
EXIT_USAGE = 1
EXIT_NO_READING = 2
EXIT_PRECHECK = 3
EXIT_INTERRUPTED = 130


class Parser(argparse.ArgumentParser):
    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"Lỗi: {message}\n")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    profile = _check_arguments(parser, args)
    # A scan is mostly silence. Answers carry their address, so a late one cannot be misplaced.
    scan_options = {"retries": 0, "settle": 0} if args.scan else {}
    try:
        bus = SerialBus(args.port, args.baud, args.parity, args.stopbits, **scan_options)
    except PortError as error:
        return _fail(f"Không mở được cổng {args.port}: {error}", EXIT_USAGE)
    try:
        if args.scan:
            return _scan(bus, profile)
        if args.raw:
            return _read_raw(bus, args.unit, *args.raw)
        if args.watch:
            return _watch(bus, args.unit, profile, args.watch)
        return _read_once(bus, args.unit, profile)
    except PrecheckError as error:
        return _fail(f"Đồng hồ cài đặt chưa đúng, số đọc được sẽ sai. {error}", EXIT_PRECHECK)
    except PortError as error:
        return _fail(f"Mất cổng {args.port} khi đang đọc: {error}", EXIT_USAGE)
    except BusError as error:
        return _fail(_explain(error), EXIT_NO_READING)
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    finally:
        bus.close()


def _build_parser() -> Parser:
    parser = Parser(prog="gsnl-read", description="Đọc thử đồng hồ điện qua RS485. Chỉ đọc, không ghi.")
    parser.add_argument("--port", required=True, help="cổng, ví dụ /dev/ttyS2 (RS485-1)")
    parser.add_argument("--baud", type=int, choices=BAUD_RATES, default=9600)
    parser.add_argument("--parity", choices=["N", "E", "O"], default="N")
    parser.add_argument("--stopbits", type=int, choices=[1, 2], default=1)
    parser.add_argument("--unit", type=int, help="địa chỉ Modbus, 1 đến 247")
    parser.add_argument("--profile", help="loại đồng hồ (at-mpm-i10, at-mpm-i20, elite-modbus) hoặc đường dẫn file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scan", action="store_true", help="dò mọi địa chỉ trên đường dây")
    mode.add_argument("--raw", nargs=3, metavar=("FC", "ADDR", "COUNT"), help="in thanh ghi thô, ví dụ: --raw 4 0x0000 2")
    mode.add_argument("--watch", type=float, metavar="GIÂY", help="đọc lặp lại đến khi bấm Ctrl+C")
    return parser


def _check_arguments(parser: Parser, args: argparse.Namespace) -> Profile | None:
    if not args.scan:
        if args.unit is None:
            parser.error("cần --unit")
        if not 1 <= args.unit <= 247:
            parser.error("--unit phải từ 1 đến 247")
    if args.watch is not None and not (args.watch > 0 and math.isfinite(args.watch)):
        parser.error("--watch phải lớn hơn 0")
    if args.raw:
        try:
            args.raw = [int(number, 0) for number in args.raw]
        except ValueError:
            parser.error("--raw cần ba số, ví dụ: --raw 4 0x0000 2")
        fc, addr, count = args.raw
        if fc not in (3, 4):
            parser.error("--raw chỉ nhận mã hàm đọc 3 hoặc 4")
        if not (0 <= addr <= 0xFFFF and 1 <= count <= MAX_REGISTERS_PER_READ):
            parser.error(f"--raw: địa chỉ 0 đến 0xFFFF, số thanh ghi 1 đến {MAX_REGISTERS_PER_READ}")
        return None
    if not args.profile:
        parser.error("cần --profile")
    path = Path(args.profile)
    if path.suffix != ".json":
        path = PROFILES_DIR / f"{args.profile}.json"
    try:
        return load_profile(path)
    except (OSError, ProfileError) as error:
        parser.error(f"không dùng được profile {args.profile}: {error}")


def _read_once(bus: SerialBus, unit_id: int, profile: Profile) -> int:
    started = monotonic()
    values = read_device(bus, unit_id, profile)
    elapsed = monotonic() - started
    _check_settings(bus, unit_id, profile)

    units = {metric.key: metric.unit for metric in profile.metrics}
    invalid = [key for key in units if key not in values]
    if invalid:
        print(f"Đồng hồ trả về số không hợp lệ: {', '.join(invalid)}", file=sys.stderr)
    if not values:
        return EXIT_NO_READING
    for key, value in values.items():
        print(f"{key:<14}{value:>14.2f} {units[key]}")
    print(f"\nLoại: {profile.name}")
    print(f"Serial: {_serial_number(bus, unit_id, profile)}")
    print(f"Thời gian đọc: {elapsed:.2f} giây")
    return EXIT_OK


def _check_settings(bus: SerialBus, unit_id: int, profile: Profile) -> None:
    """Raise PrecheckError if the settings are known to be wrong; warn if they cannot be read."""
    try:
        run_precheck(bus, unit_id, profile)
    except BusError as error:
        print(f"Chưa kiểm được cài đặt của đồng hồ, kWh có thể sai đơn vị. {_explain(error)}", file=sys.stderr)


def _serial_number(bus: SerialBus, unit_id: int, profile: Profile) -> str:
    try:
        return identify(bus, unit_id, profile)
    except BusError as error:
        return f"không đọc được ({_explain(error)})"


def _read_raw(bus: SerialBus, unit_id: int, fc: int, addr: int, count: int) -> int:
    print(" ".join(f"{word:04x}" for word in bus.read(unit_id, fc, addr, count)))
    return EXIT_OK


def _scan(bus: SerialBus, profile: Profile) -> int:
    found = garbled = 0
    for unit_id in SCAN_UNITS:
        try:
            serial_number = _identify_twice(bus, unit_id, profile)
        except NoAnswerError:
            continue
        except GarbledError:
            garbled += 1
            continue
        except RefusedError:
            print(f"Địa chỉ {unit_id}: có đồng hồ, nhưng không khớp loại này", flush=True)
        else:
            print(f"Địa chỉ {unit_id}: serial {serial_number}", flush=True)
        found += 1
    if garbled:
        print(f"Có tín hiệu lạ ở {garbled} địa chỉ. {GARBLED_HINT}", file=sys.stderr)
    if found:
        return EXIT_OK
    return _fail("Không tìm thấy đồng hồ nào. Kiểm tra dây A/B, nguồn, baud và parity.", EXIT_NO_READING)


def _identify_twice(bus: SerialBus, unit_id: int, profile: Profile) -> str:
    """Ask again after garbage: it may be the previous address answering late."""
    try:
        return identify(bus, unit_id, profile)
    except GarbledError:
        return identify(bus, unit_id, profile)


def _watch(bus: SerialBus, unit_id: int, profile: Profile, seconds: float) -> int:
    _check_settings(bus, unit_id, profile)
    good = errors = 0
    slowest = 0.0
    try:
        while True:
            clock = strftime("%H:%M:%S")
            started = monotonic()
            try:
                values = read_device(bus, unit_id, profile)
            except BusError as error:
                errors += 1
                print(f"{clock}  {_explain(error)}", flush=True)
            else:
                good += 1
                elapsed = monotonic() - started
                slowest = max(slowest, elapsed)
                shown = "  ".join(f"{key}={values[key]:.2f}" for key in WATCHED if key in values)
                print(f"{clock}  {shown}  ({elapsed:.2f} giây)", flush=True)
            sleep(seconds)
    except KeyboardInterrupt:
        return EXIT_OK if good else EXIT_NO_READING
    finally:
        print(f"\n{good + errors} lần đọc, {errors} lỗi, lần đọc chậm nhất {slowest:.2f} giây")


def _explain(error: BusError) -> str:
    if isinstance(error, NoAnswerError):
        return "Không trả lời. Kiểm tra địa chỉ, dây A/B, nguồn, baud và parity."
    if isinstance(error, RefusedError):
        return f"Có trả lời, nhưng {error}. Kiểm tra lại loại đồng hồ."
    return f"Có tín hiệu nhưng không đọc được. {GARBLED_HINT}"


def _fail(message: str, code: int) -> int:
    print(message, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
