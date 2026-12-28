"""Fake meters on a virtual serial port. For tests and for trying the tools without hardware."""

import os
import pty
import select
import struct
import threading
import tty

from gsnl.profile import Metric, Profile

STRUCT_FORMATS = {"f32": ">f", "f64": ">d", "u32": ">I"}
ILLEGAL_DATA_ADDRESS = 2


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return struct.pack("<H", crc)


def to_words(raw: bytes) -> list[int]:
    return list(struct.unpack(f">{len(raw) // 2}H", raw))


class Meter:
    def __init__(self, profile: Profile, unit_id: int, values: dict[str, float], serial: int):
        self.unit_id = unit_id
        self.mute = False
        self.drop_next = 0
        self.broken_addrs: set[int] = set()
        self.requests: list[tuple[int, int, int]] = []
        self._memory: dict[tuple[int, int], int] = {}

        for block in profile.reads:
            self._store(block.fc, block.addr, [0] * block.count)
        for check in profile.precheck:
            self._store(check["fc"], int(check["addr"], 16), [0] * check["count"])
        identity = profile.identity
        self._store(
            identity["fc"],
            int(identity["addr"], 16),
            to_words(serial.to_bytes(identity["count"] * 2, "big")),
        )
        for metric in profile.metrics:
            if metric.key in values:
                self._store_metric(profile, metric, values[metric.key])

    def set_word(self, fc: int, addr: int, word: int) -> None:
        self._memory[fc, addr] = word

    def _store(self, fc: int, addr: int, words: list[int]) -> None:
        for offset, word in enumerate(words):
            self._memory[fc, addr + offset] = word

    def _store_metric(self, profile: Profile, metric: Metric, value: float) -> None:
        words = to_words(struct.pack(STRUCT_FORMATS[metric.type], value / metric.scale))
        if profile.word_order == "little":
            words.reverse()
        fc = next(b.fc for b in profile.reads if b.addr <= metric.addr < b.addr + b.count)
        self._store(fc, metric.addr, words)

    def reply(self, fc: int, addr: int, count: int) -> bytes | None:
        self.requests.append((fc, addr, count))
        if self.mute:
            return None
        if self.drop_next:
            self.drop_next -= 1
            return None
        words = [self._memory.get((fc, addr + offset)) for offset in range(count)]
        if addr in self.broken_addrs or None in words:
            body = bytes([self.unit_id, fc | 0x80, ILLEGAL_DATA_ADDRESS])
        else:
            body = struct.pack(f">BBB{count}H", self.unit_id, fc, count * 2, *words)
        return body + crc16(body)


class SerialLine:
    """A virtual RS485 line. Open `path` like a real serial port."""

    REQUEST_LENGTH = 8

    def __init__(self, meters: list[Meter]):
        self._meters = {meter.unit_id: meter for meter in meters}
        self._stopping = threading.Event()

    def __enter__(self) -> "SerialLine":
        self._ours, self._theirs = pty.openpty()
        tty.setraw(self._ours)
        tty.setraw(self._theirs)
        self.path = os.ttyname(self._theirs)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stopping.set()
        self._thread.join()
        os.close(self._ours)
        os.close(self._theirs)

    def _serve(self) -> None:
        pending = b""
        while not self._stopping.is_set():
            if not select.select([self._ours], [], [], 0.05)[0]:
                pending = b""  # silence ends a frame
                continue
            pending += os.read(self._ours, 256)
            while len(pending) >= self.REQUEST_LENGTH:
                frame, pending = pending[: self.REQUEST_LENGTH], pending[self.REQUEST_LENGTH :]
                self._answer(frame)

    def _answer(self, frame: bytes) -> None:
        if crc16(frame[:-2]) != frame[-2:]:
            return
        unit_id, fc, addr, count = struct.unpack(">BBHH", frame[:-2])
        meter = self._meters.get(unit_id)
        reply = meter.reply(fc, addr, count) if meter else None
        if reply:
            os.write(self._ours, reply)
