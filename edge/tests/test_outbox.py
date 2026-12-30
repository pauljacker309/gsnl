import pytest

from gsnl.models.outbox import KEEP_SECONDS, MIN_FREE_BYTES, Outbox, Reading


@pytest.fixture
def path(tmp_path):
    Outbox.create(tmp_path / "hang-cho.db")
    return tmp_path / "hang-cho.db"


def readings(*timestamps):
    return [Reading("may", ts, {"p_total": 1.5}) for ts in timestamps]


def test_survives_reopening_and_removes_only_what_was_sent(path):
    first = Outbox(path)
    first.add(readings(1, 2, 3), {"device:may": {"ok_at": 3}})
    second = Outbox(path)
    rows = second.oldest(2)
    assert [r.ts for _, r in rows] == [1, 2] and rows[0][1].values == {"p_total": 1.5}
    second.remove_up_to(rows[-1][0])
    assert [r.ts for _, r in first.oldest(10)] == [3]
    assert first.state() == {"device:may": {"ok_at": 3}}


def test_numbers_are_never_reused_after_emptying(path):
    outbox = Outbox(path)
    outbox.add(readings(1), {})
    [(old_id, _)] = outbox.oldest(1)
    outbox.remove_up_to(old_id)
    outbox.add(readings(2), {})
    outbox.remove_up_to(old_id)
    assert outbox.count() == 1


def test_trim_drops_only_what_is_too_old_or_does_not_fit(path):
    outbox = Outbox(path)
    outbox.add(readings(10, KEEP_SECONDS + 100), {})
    assert outbox.trim(KEEP_SECONDS + 100, MIN_FREE_BYTES) == 1
    assert outbox.count() == 1
    assert outbox.trim(KEEP_SECONDS + 100, MIN_FREE_BYTES - 1) == 1


def test_forgetting_a_removed_port_keeps_the_others_and_all_waiting_readings(path):
    outbox = Outbox(path)
    outbox.add(readings(1), {
        "port:A": {"devices": [{"device": "a-001"}]}, "device:a-001": 1, "error:a-001": None,
        "port:B": {"devices": [{"device": "b-001"}]}, "device:b-001": 2, "sent_at": 3,
    })
    outbox.forget_ports(keep={"A"})
    assert set(outbox.state()) == {"port:A", "device:a-001", "error:a-001", "sent_at"}
    outbox.forget_ports(keep=set())
    assert set(outbox.state()) == {"sent_at"} and outbox.count() == 1
