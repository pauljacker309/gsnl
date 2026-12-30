"""Look after one RS485 port: find its meters, read them every interval, put the result in the outbox."""

import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from gsnl.config import Device, Line, Port
from gsnl.models.outbox import Outbox, Reading
from gsnl.models.profile import Profile
from gsnl.services import discovery
from gsnl.services.bus import BusError, PortError, SerialBus
from gsnl.services.discovery import Found, Strange
from gsnl.services.fake_port import FakeBus
from gsnl.services.reader import Bus, PrecheckError, identify, read_device, run_precheck

log = logging.getLogger(__name__)

EARLIEST_SANE_CLOCK = 1_798_500_000  # 28/12/2026: an earlier clock has not been set yet
SLOW_BLOCK_SECONDS = 60
SCAN_MARGIN_SECONDS = 5  # Examining one meter may take this long; never delay a reading.
SCAN_AGAIN_SECONDS = 3600
SCAN_AGAIN_WHEN_STRANGE_SECONDS = 300
SCAN_AGAIN_WHEN_EMPTY_SECONDS = 30


def open_bus(port: Port, line: Line, probing: bool) -> Bus:
    if port.is_fake:
        return FakeBus(port)
    # Probing is mostly silence. Answers carry their address, so a late one cannot be misplaced.
    options = {"retries": 0, "settle": 0} if probing else {}
    return SerialBus(port.path, line.baudrate, line.parity, line.stopbits, **options)


class ReadController:
    def __init__(
        self,
        port: Port,
        interval: int,
        outbox_path: Path,
        profiles: list[Profile] = (),
        clock: Callable[[], float] = time.time,
        open_bus: Callable[[Port, Line, bool], Bus] = open_bus,
    ):
        self._port = port
        self._interval = interval
        self._outbox_path = outbox_path
        self._profiles = list(profiles)
        self._clock = clock
        self._open_bus = open_bus

        self._line = port.line
        self._devices = list(port.devices)
        self._serials: dict[str, str] = {}
        self._bus: Bus | None = None
        self._bus_mode: tuple[Line, bool] | None = None
        self._checked: set[str] = set()
        self._slow_read_at: dict[str, float] = {}
        self._last_error: dict[str, str] = {}

        self._scan: Iterator[Found | Strange | None] | None = None
        self._scan_at = 0.0
        self._strange: list[Strange] = []

    def run(self, stop: threading.Event) -> None:
        outbox = Outbox(self._outbox_path)
        try:
            self._restore(outbox)
            self._cycle_and_log(outbox, int(self._clock()))
            while not stop.is_set():
                due = (int(self._clock()) // self._interval + 1) * self._interval
                while (left := due - self._clock()) > 0:
                    if stop.is_set():
                        return
                    if left > self._interval:
                        break  # The clock was set back.
                    if left > min(SCAN_MARGIN_SECONDS, self._interval / 2) and self.scan_step(outbox):
                        continue
                    # In short steps, so that a corrected system clock is noticed.
                    if stop.wait(min(left, 1)):
                        return
                else:
                    # Not `due`: the clock may have jumped forward while waiting.
                    self._cycle_and_log(outbox, int(self._clock()) // self._interval * self._interval)
        finally:
            self._close()
            outbox.close()

    # ---------- Reading ----------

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
        for device in self._devices:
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
        outbox.add(readings, state | self._port_state())

    def _read(self, device: Device, now: float) -> dict[str, float]:
        bus = self._use(self._line, probing=False)
        if device.code not in self._checked:
            run_precheck(bus, device.unit_id, device.profile)
            try:
                self._serials[device.code] = identify(bus, device.unit_id, device.profile)
            except BusError:
                pass  # Good to know, but not needed to read.
            self._checked.add(device.code)
        slow = now - self._slow_read_at.get(device.code, 0) >= SLOW_BLOCK_SECONDS
        values = read_device(bus, device.unit_id, device.profile, include_slow=slow)
        if not values:
            raise BusError("đồng hồ không trả về số nào hợp lệ")
        if slow:
            self._slow_read_at[device.code] = now
        return {key: round(value, 4) for key, value in values.items()}

    # ---------- Finding meters ----------

    def scan_step(self, outbox: Outbox) -> bool:
        """Ask one more address. Return False when there is nothing to scan now."""
        if not self._port.auto or time.monotonic() < self._scan_at:
            return False
        try:
            if self._scan is None:
                log.info("%s: đang dò đồng hồ", self._port.name)
                self._strange = []
                known = {device.unit_id for device in self._devices}
                self._scan = discovery.scan(self._use, self._profiles, self._line, known)
                outbox.set_state(*self._port_state().popitem())
            result = next(self._scan)
        except StopIteration:
            if not self._devices:
                self._finish_scan(outbox, SCAN_AGAIN_WHEN_EMPTY_SECONDS)
            else:
                self._finish_scan(outbox, SCAN_AGAIN_WHEN_STRANGE_SECONDS if self._strange else SCAN_AGAIN_SECONDS)
            return True
        except PortError as error:
            self._close()
            self._note(self._port.name, f"cổng {self._port.path}: {error}")
            self._finish_scan(outbox, SCAN_AGAIN_WHEN_EMPTY_SECONDS)
            return True
        self._note(self._port.name, "")
        if isinstance(result, Found):
            self._line = result.line
            self._devices.append(self._auto_device(result.unit_id, result.profile))
            log.info("%s: tìm thấy %s ở địa chỉ %d", self._port.name, result.profile.name, result.unit_id)
        elif isinstance(result, Strange):
            self._strange.append(result)
            log.warning("%s địa chỉ %d: %s", self._port.name, result.unit_id, result.reason)
        if result:
            outbox.set_state(*self._port_state().popitem())
        return True

    def _finish_scan(self, outbox: Outbox, again_in: float) -> None:
        self._scan = None
        self._scan_at = time.monotonic() + again_in
        log.info("%s: dò xong, có %d đồng hồ", self._port.name, len(self._devices))
        outbox.set_state(*self._port_state().popitem())

    def _auto_device(self, unit_id: int, profile: Profile) -> Device:
        port_code = re.sub(r"[^a-z0-9]+", "-", self._port.name.lower()).strip("-")
        return Device(f"{port_code}-{unit_id:03d}", unit_id, profile)

    def _restore(self, outbox: Outbox) -> None:
        """Bring back meters found earlier, so that one that stopped answering is reported, not forgotten."""
        saved = outbox.state().get(f"port:{self._port.name}")
        if not self._port.auto or not saved:
            return
        profiles = {profile.code: profile for profile in self._profiles}
        declared = {device.unit_id for device in self._devices}
        for item in saved["devices"]:
            if item["auto"] and item["unit_id"] not in declared and item["profile"] in profiles:
                device = self._auto_device(item["unit_id"], profiles[item["profile"]])
                self._devices.append(device)
                if item["serial"]:
                    self._serials[device.code] = item["serial"]
        if self._line is None and self._devices:
            self._line = Line(*saved["line"])

    def _port_state(self) -> dict[str, object]:
        declared = {device.code for device in self._port.devices}
        return {
            f"port:{self._port.name}": {
                "line": [self._line.baudrate, self._line.parity, self._line.stopbits] if self._line else None,
                "devices": [
                    {
                        "device": device.code,
                        "port": self._port.name,
                        "unit_id": device.unit_id,
                        "profile": device.profile.code,
                        "name": device.profile.name,
                        "serial": self._serials.get(device.code),
                        "auto": device.code not in declared,
                    }
                    for device in self._devices
                ],
                "scanning": self._scan is not None,
                "strange": [{"unit_id": s.unit_id, "reason": s.reason} for s in self._strange],
                "error": self._last_error.get(self._port.name) or None,
            }
        }

    # ---------- The port ----------

    def _use(self, line: Line, probing: bool) -> Bus:
        if self._bus is None or self._bus_mode != (line, probing):
            self._close()
            self._bus = self._open_bus(self._port, line, probing)
            self._bus_mode = (line, probing)
        return self._bus

    def _close(self) -> None:
        if self._bus is not None:
            self._bus.close()
            self._bus = None

    def _note(self, code: str, error: str) -> None:
        """Log only changes, so that a dead meter does not fill the log."""
        if error != self._last_error.get(code, ""):
            log.warning("%s: %s", code, error) if error else log.info("%s: đọc lại được", code)
        self._last_error[code] = error
