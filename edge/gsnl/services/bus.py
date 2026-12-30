"""One RS485 line, read only. Writing to a meter is not possible through this class."""

import errno
import termios
from time import monotonic

import minimalmodbus
import serial

READ_FUNCTIONS = (3, 4)
REQUEST_BYTES = 8
REPLY_OVERHEAD_BYTES = 5
QUIET_AFTER_GARBAGE = 0.05
LONGEST_DRAIN = 1.0


class BusError(Exception):
    """A meter did not give a valid answer."""


class NoAnswerError(BusError):
    """Nothing came back at all: wrong address, no power, or a broken wire."""


class RefusedError(BusError):
    """The meter understood the request but does not have those registers."""


class GarbledError(BusError):
    """Something came back, but not a valid answer from this meter."""


class PortError(Exception):
    """The serial port itself is missing, in use, or was unplugged."""


class SerialBus:
    """Holds the port exclusively until close().

    `timeout` is how long a meter may think. The time the bytes spend on the wire is added,
    because a long reply at a low baud rate takes longer than the timeout itself.
    `settle` is how long to listen after silence, so a late answer to one request
    cannot be taken for the answer to the next: Modbus RTU answers carry no request number.
    """

    def __init__(
        self,
        path: str,
        baudrate: int = 9600,
        parity: str = "N",
        stopbits: int = 1,
        timeout: float = 0.3,
        retries: int = 1,
        settle: float = 0.2,
    ):
        try:
            self._port = serial.Serial(
                path, baudrate, parity=parity, stopbits=stopbits, timeout=timeout, exclusive=True
            )
        except (OSError, termios.error) as error:
            raise PortError(_explain_port(error)) from error
        self._modbus = minimalmodbus.Instrument(self._port, 1)
        self._seconds_per_byte = (9 + (parity != "N") + stopbits) / baudrate
        self._timeout = timeout
        self._settle = settle
        self._attempts = retries + 1

    def read(self, unit_id: int, fc: int, addr: int, count: int) -> list[int]:
        if fc not in READ_FUNCTIONS:
            raise ValueError(f"function code {fc} is not a read")
        try:
            for attempt in range(1, self._attempts + 1):
                try:
                    return self._request(unit_id, fc, addr, count)
                except (NoAnswerError, GarbledError):
                    if attempt == self._attempts:
                        raise
        except (OSError, termios.error) as error:
            raise PortError(_explain_port(error)) from error
        raise AssertionError("unreachable")

    def _request(self, unit_id: int, fc: int, addr: int, count: int) -> list[int]:
        wire_bytes = REQUEST_BYTES + REPLY_OVERHEAD_BYTES + 2 * count
        self._port.timeout = self._timeout + wire_bytes * self._seconds_per_byte
        self._modbus.address = unit_id
        try:
            return self._modbus.read_registers(addr, count, fc)
        except minimalmodbus.SlaveReportedException as error:
            raise RefusedError(
                f"đồng hồ từ chối đọc {count} thanh ghi từ {addr:#06x}"
            ) from error
        except minimalmodbus.NoResponseError as error:
            self._drain(self._settle)
            raise NoAnswerError("không trả lời") from error
        except minimalmodbus.ModbusException as error:
            self._drain(QUIET_AFTER_GARBAGE)
            raise GarbledError("tín hiệu không đọc được") from error

    def _drain(self, quiet: float) -> None:
        """Throw away whatever arrives until the line has been quiet for `quiet` seconds."""
        self._port.timeout = quiet
        deadline = monotonic() + LONGEST_DRAIN
        while quiet and self._port.read(256) and monotonic() < deadline:
            pass

    def close(self) -> None:
        self._port.close()


def _explain_port(error: Exception) -> str:
    code = error.args[0] if error.args else None
    if code in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EBUSY):
        return "cổng đang được chương trình khác dùng"
    if code in (errno.EACCES, errno.EPERM):
        return "không có quyền dùng cổng, cần thêm người dùng vào nhóm dialout"
    if code == errno.ENOENT:
        return "không có cổng này"
    return str(error)
