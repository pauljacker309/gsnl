"""Every interval, read all meters on one port and put the result in the outbox."""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from gsnl.config import Device, Port
from gsnl.models.outbox import Outbox, Reading
from gsnl.services.bus import BusError, PortError, SerialBus
from gsnl.services.fake_port import FakeBus
from gsnl.services.reader import Bus, PrecheckError, read_device, run_precheck

log = logging.getLogger(__name__)

EARLIEST_SANE_CLOCK = 1_798_500_000  # 28/12/2026: an earlier clock has not been set yet
SLOW_BLOCK_SECONDS = 60


def open_bus(port: Port) -> Bus:
    if port.is_fake:
        return FakeBus(port)
    return SerialBus(port.path, port.baudrate, port.parity, port.stopbits)


class ReadController:
    def __init__(
        self,
        port: Port,
        interval: int,
        outbox_path: Path,
        clock: Callable[[], float] = time.time,
        open_bus: Callable[[Port], Bus] = open_bus,
    ):
        self._port = port
        self._interval = interval
        self._outbox_path = outbox_path
        self._clock = clock
        self._open_bus = open_bus
        self._bus: Bus | None = None
        self._checked: set[str] = set()
        self._slow_read_at: dict[str, float] = {}
        self._last_error: dict[str, str] = {}

    def run(self, stop: threading.Event) -> None:
        outbox = Outbox(self._outbox_path)
        try:
            self._cycle_and_log(outbox, int(self._clock()))
            while not stop.is_set():
                due = (int(self._clock()) // self._interval + 1) * self._interval
                while (left := due - self._clock()) > 0:
                    # In short steps, so that a corrected system clock is noticed.
                    if stop.wait(min(left, 1)):
                        return
                    if left > self._interval:
                        break
                else:
                    # Not `due`: the clock may have jumped forward while waiting.
                    self._cycle_and_log(outbox, int(self._clock()) // self._interval * self._interval)
        finally:
            self._close()
            outbox.close()

    def _cycle_and_log(self, outbox: Outbox, ts: int) -> None:
        try:
            self.cycle(outbox, ts)
        except Exception:
            log.exception("%s: lỗi ngoài dự kiến, đọc lại ở lượt sau", self._port.name)

    def cycle(self, outbox: Outbox, ts: int) -> None:
        if ts < EARLIEST_SANE_CLOCK:
            log.warning("Giờ hệ thống chưa đúng, chưa lưu số liệu")
            return
        readings: list[Reading] = []
        state: dict[str, object] = {}
        for device in self._port.devices:
            try:
                values = self._read(device, ts)
            except PortError as error:
                self._close()
                error_text = f"cổng {self._port.path}: {error}"
            except PrecheckError as error:
                error_text = f"đồng hồ cài đặt chưa đúng: {error}"
            except BusError as error:
                self._checked.discard(device.code)
                error_text = str(error)
            else:
                readings.append(Reading(device.code, ts, values))
                state[f"device:{device.code}"] = {"ok_at": ts, "values": values}
                state[f"error:{device.code}"] = None
                self._note(device.code, "")
                continue
            state[f"error:{device.code}"] = error_text
            self._note(device.code, error_text)
        outbox.add(readings, state)

    def _read(self, device: Device, now: float) -> dict[str, float]:
        if self._bus is None:
            self._bus = self._open_bus(self._port)
        if device.code not in self._checked:
            run_precheck(self._bus, device.unit_id, device.profile)
            self._checked.add(device.code)
        slow = now - self._slow_read_at.get(device.code, 0) >= SLOW_BLOCK_SECONDS
        values = read_device(self._bus, device.unit_id, device.profile, include_slow=slow)
        if not values:
            raise BusError("đồng hồ không trả về số nào hợp lệ")
        if slow:
            self._slow_read_at[device.code] = now
        return {key: round(value, 4) for key, value in values.items()}

    def _note(self, code: str, error: str) -> None:
        """Log only changes, so that a dead meter does not fill the log."""
        if error != self._last_error.get(code, ""):
            log.warning("%s: %s", code, error) if error else log.info("%s: đọc lại được", code)
        self._last_error[code] = error

    def _close(self) -> None:
        if self._bus is not None:
            self._bus.close()
            self._bus = None
