"""The background service: read every port, send everything to the server."""

import logging
import signal
import sys
import threading

from gsnl.config import METERS_FILE, OUTBOX_FILE, SERVER_FILE, ConfigError, load_config, load_profiles, load_server
from gsnl.controllers.read_controller import ReadController
from gsnl.controllers.send_controller import SendController
from gsnl.models.outbox import Outbox

log = logging.getLogger("gsnl")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
    try:
        config = load_config(METERS_FILE)
        server = load_server(SERVER_FILE)
        profiles = load_profiles()
    except ConfigError as error:
        log.error("Khai báo sai: %s", error)
        return 1
    Outbox.create(OUTBOX_FILE)
    outbox = Outbox(OUTBOX_FILE)
    outbox.forget_ports(keep={port.name for port in config.ports})
    outbox.close()
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())

    controllers = [ReadController(port, config.interval, OUTBOX_FILE, profiles) for port in config.ports]
    controllers.append(SendController(server, OUTBOX_FILE))
    threads = [threading.Thread(target=_guard, args=(c, stop), daemon=True) for c in controllers]
    log.info("Bắt đầu: %d cổng, tự dò %s", len(config.ports), "bật" if any(p.auto for p in config.ports) else "tắt")
    for thread in threads:
        thread.start()
    stop.wait()
    for thread in threads:
        thread.join(timeout=20)
    return 0


def _guard(controller: ReadController | SendController, stop: threading.Event) -> None:
    """If one part dies, stop everything. systemd then starts the service again."""
    try:
        controller.run(stop)
    except Exception:
        log.exception("Dừng chương trình để khởi động lại")
    finally:
        stop.set()


if __name__ == "__main__":
    sys.exit(main())
