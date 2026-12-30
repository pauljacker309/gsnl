"""Readings waiting on disk until the server has confirmed them, plus the latest state for gsnl-status."""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

KEEP_SECONDS = 30 * 86_400
MIN_FREE_BYTES = 2 * 1024**3
TRIM_ROWS = 5_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
  id     INTEGER PRIMARY KEY AUTOINCREMENT,
  device TEXT NOT NULL,
  ts     INTEGER NOT NULL,
  data   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Reading:
    device: str
    ts: int
    values: dict[str, float]


class Outbox:
    """Open one per thread. Commits reach the disk before returning, so a power cut loses nothing saved."""

    def __init__(self, path: Path):
        self._db = sqlite3.connect(path, timeout=10, isolation_level=None)
        self._db.execute("PRAGMA synchronous = FULL")

    @staticmethod
    def create(path: Path) -> None:
        """Call once before starting threads: switching a new file to WAL cannot be shared."""
        db = sqlite3.connect(path, timeout=10)
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        db.close()

    def add(self, readings: list[Reading], state: dict[str, object]) -> None:
        with self._transaction():
            self._db.executemany(
                "INSERT INTO outbox (device, ts, data) VALUES (?, ?, ?)",
                [(r.device, r.ts, json.dumps(r.values)) for r in readings],
            )
            self._save_state(state)

    def oldest(self, limit: int) -> list[tuple[int, Reading]]:
        rows = self._db.execute("SELECT id, device, ts, data FROM outbox ORDER BY id LIMIT ?", (limit,))
        return [(row_id, Reading(device, ts, json.loads(data))) for row_id, device, ts, data in rows]

    def remove_up_to(self, row_id: int) -> None:
        self._db.execute("DELETE FROM outbox WHERE id <= ?", (row_id,))

    def count(self) -> int:
        return self._db.execute("SELECT count(*) FROM outbox").fetchone()[0]

    def trim(self, now: int, free_bytes: int) -> int:
        """Give up the oldest readings when they are too old or the disk is nearly full."""
        removed = self._db.execute("DELETE FROM outbox WHERE ts < ?", (now - KEEP_SECONDS,)).rowcount
        if free_bytes < MIN_FREE_BYTES:
            removed += self._db.execute(
                "DELETE FROM outbox WHERE id IN (SELECT id FROM outbox ORDER BY id LIMIT ?)", (TRIM_ROWS,)
            ).rowcount
        return removed

    def set_state(self, key: str, value: object) -> None:
        with self._transaction():
            self._save_state({key: value})

    def forget_ports(self, keep: set[str]) -> None:
        """Drop what is known about other ports and their meters. Waiting readings stay."""
        state = self.state()
        kept = {f"port:{name}" for name in keep}
        meters = [item["device"] for key in kept & set(state) for item in state[key]["devices"]]
        kept |= {f"{kind}:{meter}" for kind in ("device", "error") for meter in meters}
        for key in state:
            if key.startswith(("port:", "device:", "error:")) and key not in kept:
                self._db.execute("DELETE FROM state WHERE key = ?", (key,))

    def state(self) -> dict[str, object]:
        return {key: json.loads(value) for key, value in self._db.execute("SELECT key, value FROM state")}

    def close(self) -> None:
        self._db.close()

    def _save_state(self, state: dict[str, object]) -> None:
        self._db.executemany(
            "INSERT INTO state VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            [(key, json.dumps(value)) for key, value in state.items()],
        )

    def _transaction(self) -> "_Transaction":
        return _Transaction(self._db)


class _Transaction:
    def __init__(self, db: sqlite3.Connection):
        self._db = db

    def __enter__(self) -> None:
        self._db.execute("BEGIN IMMEDIATE")

    def __exit__(self, error_type, *_rest) -> None:
        self._db.execute("ROLLBACK" if error_type else "COMMIT")
