"""gsnl-status: what the service has read and sent, for the technician on site."""

import sqlite3
import sys
import time

from gsnl.config import METERS_FILE, OUTBOX_FILE, ConfigError, load_config
from gsnl.models.outbox import Outbox

SHOWN = (("u_l1", "V", 1), ("i_l1", "A", 1), ("p_total", "kW", 1000), ("ea_import", "kWh", 1))


def main() -> int:
    try:
        config = load_config(METERS_FILE)
    except ConfigError as error:
        print(f"File khai báo đồng hồ bị lỗi: {error}\nSửa: sudo nano {METERS_FILE}", file=sys.stderr)
        return 1
    if not OUTBOX_FILE.exists():
        print("Chương trình chưa chạy lần nào. Xem lỗi: sudo journalctl -u gsnl -n 20", file=sys.stderr)
        return 1
    try:
        outbox = Outbox(OUTBOX_FILE)
    except sqlite3.OperationalError:
        print("Không đọc được dữ liệu. Hãy chạy: sudo gsnl-status", file=sys.stderr)
        return 1
    state, waiting = outbox.state(), outbox.count()
    outbox.close()

    all_ok = True
    for port in config.ports:
        print(f"\n{port.name} ({port.path})")
        for device in port.devices:
            last, error = state.get(f"device:{device.code}"), state.get(f"error:{device.code}")
            fresh = last and time.time() - last["ok_at"] < 3 * config.interval
            ok = bool(fresh and not error)
            all_ok &= ok
            print(f"  {'OK ' if ok else 'LỖI'} {device.code:<20} {_describe(last, error, ok)}")

    server = state.get("server") or {"connected": False, "reason": "chương trình chưa chạy"}
    print(f"\nServer:       {'đã kết nối' if server['connected'] else server['reason']}")
    if server["connected"] and state.get("send_problem"):
        print(f"Gửi số liệu:  {state['send_problem']}")
    print(f"Đang chờ gửi: {waiting} dòng")
    print(f"Gửi lần cuối: {_ago(state.get('sent_at'))}")
    return 0 if all_ok and server["connected"] and not state.get("send_problem") else 2


def _describe(last: dict | None, error: str | None, ok: bool) -> str:
    if ok:
        values = last["values"]
        numbers = "  ".join(f"{values[k] / d:.2f} {u}" for k, u, d in SHOWN if k in values)
        return f"{numbers}  ({_ago(last['ok_at'])})"
    return f"{error or 'chưa có số mới'}; đọc được lần cuối: {_ago(last and last['ok_at'])}"


def _ago(ts: int | None) -> str:
    if not ts:
        return "chưa lần nào"
    seconds = max(0, int(time.time() - ts))
    if seconds < 120:
        return f"{seconds} giây trước"
    return f"{seconds // 60} phút trước" if seconds < 7200 else f"{seconds // 3600} giờ trước"


if __name__ == "__main__":
    sys.exit(main())
