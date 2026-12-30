"""Send the outbox to the server, oldest first. A reading is removed only after the server confirms it."""

import json
import logging
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

from gsnl.config import Server
from gsnl.models.outbox import Outbox
from gsnl.services.mqtt_client import MqttClient

log = logging.getLogger(__name__)

ROWS_PER_MESSAGE = 50
IDLE_SECONDS = 1
RETRY_SECONDS = 10
TRIM_EVERY_SECONDS = 3600
REPEAT_DEVICES_SECONDS = 600


class SendController:
    def __init__(self, server: Server | None, outbox_path: Path, make_client: Callable = MqttClient):
        self._server = server
        self._outbox_path = outbox_path
        self._make_client = make_client
        self._last_problem = ""
        self._announced: list | None = None
        self._announce_again_at = 0.0

    def run(self, stop: threading.Event) -> None:
        outbox = Outbox(self._outbox_path)
        client = None
        if self._server:
            client = self._make_client(self._server, self._save_connection)
            client.start()
        else:
            self._save_connection(False, "chưa cài kết nối server, chạy: sudo gsnl-setup")
        trim_at = 0.0
        try:
            while not stop.is_set():
                if time.monotonic() >= trim_at:
                    self._trim(outbox)
                    trim_at = time.monotonic() + TRIM_EVERY_SECONDS
                if client is None or not client.connected.is_set():
                    stop.wait(IDLE_SECONDS)
                    continue
                self.announce_devices(outbox, client)
                sent, problem = self.send_one(outbox, client)
                if problem:
                    stop.wait(RETRY_SECONDS)
                elif not sent:
                    stop.wait(IDLE_SECONDS)
        finally:
            if client:
                client.stop()
            outbox.close()

    def announce_devices(self, outbox: Outbox, client: MqttClient) -> None:
        """Tell the server which meters are here, when that changes and once in a while."""
        ports = [value for key, value in sorted(outbox.state().items()) if key.startswith("port:")]
        devices = [{k: v for k, v in item.items() if k != "auto"} for port in ports for item in port["devices"]]
        if devices != self._announced or time.monotonic() >= self._announce_again_at:
            client.announce("thiet-bi", {"devices": devices})
            self._announced = devices
            self._announce_again_at = time.monotonic() + REPEAT_DEVICES_SECONDS

    def send_one(self, outbox: Outbox, client: MqttClient) -> tuple[int, str | None]:
        """Send one message. Return (rows sent, problem)."""
        rows = outbox.oldest(ROWS_PER_MESSAGE)
        if not rows:
            return 0, None
        payload = json.dumps(
            {"readings": [{"device": r.device, "ts": r.ts, "values": r.values} for _, r in rows]}
        )
        problem = client.send(payload)
        if problem != self._last_problem:
            if problem:
                log.warning("Chưa gửi được: %s", problem)
            outbox.set_state("send_problem", problem)
            self._last_problem = problem
        if problem:
            return 0, problem
        outbox.remove_up_to(rows[-1][0])
        outbox.set_state("sent_at", int(time.time()))
        return len(rows), None

    def _save_connection(self, connected: bool, reason: str) -> None:
        """Called from the MQTT thread, which needs its own database connection."""
        log.info("Server: %s", "đã kết nối" if connected else reason)
        outbox = Outbox(self._outbox_path)
        outbox.set_state("server", {"connected": connected, "reason": reason, "at": int(time.time())})
        outbox.close()

    def _trim(self, outbox: Outbox) -> None:
        removed = outbox.trim(int(time.time()), shutil.disk_usage(self._outbox_path.parent).free)
        if removed:
            log.warning("Ổ gần đầy hoặc mất mạng quá lâu, đã bỏ %d dòng cũ nhất", removed)
