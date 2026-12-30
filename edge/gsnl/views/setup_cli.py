"""gsnl-setup: enter the connection the server gave to this CP2B, try it, then save it."""

import getpass
import sys
import threading

from gsnl.config import SERVER_FILE, TLS_PORT, ConfigError, Server, make_server, save_server
from gsnl.services.mqtt_client import MqttClient

TRY_SECONDS = 15


def main() -> int:
    print("Nhập kết nối mà server cấp cho CP2B này. Bấm Ctrl+C để thoát.\n")
    try:
        host = input("Địa chỉ server (tên miền hoặc IP): ").strip()
        port_text = input(f"Cổng [{TLS_PORT}]: ").strip() or str(TLS_PORT)
        gateway = input("Mã CP2B (ví dụ cp2b-a01): ").strip()
        password = getpass.getpass("Mật khẩu (không hiện khi gõ): ")
        server = make_server(host, int(port_text) if port_text.isdigit() else 0, gateway, password)
    except ConfigError as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nĐã thoát, chưa lưu gì.")
        return 130
    if not server.tls:
        print(f"Lưu ý: cổng {server.port} không mã hóa, chỉ dùng để thử trong mạng nội bộ hoặc VPN.")

    print("Đang thử kết nối...")
    problem = try_connection(server)
    if problem:
        print(f"Chưa kết nối được: {problem}. Chưa lưu gì.", file=sys.stderr)
        return 2
    try:
        save_server(SERVER_FILE, server)
    except PermissionError:
        print("Không có quyền lưu. Hãy chạy: sudo gsnl-setup", file=sys.stderr)
        return 1
    print("Kết nối được, đã lưu. Áp dụng bằng lệnh: sudo systemctl restart gsnl")
    return 0


def try_connection(server: Server) -> str | None:
    finished, results = threading.Event(), []

    def on_state(connected: bool, reason: str) -> None:
        results.append(None if connected else reason)
        finished.set()

    client = MqttClient(server, on_state, trial=True)
    client.start()
    finished.wait(TRY_SECONDS)
    client.stop()
    # Only the first result counts: stopping the trial also reports a lost connection.
    return results[0] if results else "không tới được server"


if __name__ == "__main__":
    sys.exit(main())
