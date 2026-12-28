"""One RS485 line, read only. Writing to a meter is not possible through this class."""

import minimalmodbus

READ_FUNCTIONS = (3, 4)


class BusError(Exception):
    """A meter did not give a valid answer."""


class NoAnswerError(BusError):
    """Nothing came back at all: wrong address, no power, or a broken wire."""


class PortError(Exception):
    """The serial port itself is missing, in use, or was unplugged."""


class SerialBus:
    def __init__(
        self,
        path: str,
        baudrate: int = 9600,
        parity: str = "N",
        stopbits: int = 1,
        timeout: float = 0.3,
        retries: int = 1,
    ):
        try:
            self._line = minimalmodbus.Instrument(path, 1)
            self._line.serial.baudrate = baudrate
            self._line.serial.parity = parity
            self._line.serial.stopbits = stopbits
            self._line.serial.timeout = timeout
        except OSError as error:
            raise PortError(str(error)) from error
        self._attempts = retries + 1

    def read(self, unit_id: int, fc: int, addr: int, count: int) -> list[int]:
        if fc not in READ_FUNCTIONS:
            raise ValueError(f"function code {fc} is not a read")
        self._line.address = unit_id
        for attempt in range(1, self._attempts + 1):
            try:
                return self._line.read_registers(addr, count, fc)
            except (minimalmodbus.ModbusException, ValueError) as error:
                if attempt == self._attempts:
                    silent = isinstance(error, minimalmodbus.NoResponseError)
                    raise (NoAnswerError if silent else BusError)(str(error)) from error
            except OSError as error:
                raise PortError(str(error)) from error
        raise AssertionError("unreachable")

    def close(self) -> None:
        self._line.serial.close()
