import json
import threading
import time

import pytest

from gsnl.config import make_server
from gsnl.controllers.send_controller import SendController
from gsnl.models.outbox import Outbox, Reading


START = int(time.time()) - 500


class FakeClient:
    def __init__(self, problems=()):
        self.connected = threading.Event()
        self.connected.set()
        self.problems, self.payloads, self.stopped = list(problems), [], False

    def send(self, payload):
        self.payloads.append(json.loads(payload)["readings"])
        return self.problems.pop(0) if self.problems else None

    def start(self): ...

    def announce(self, name, content):
        self.announced = (name, content)

    def stop(self):
        self.stopped = True


@pytest.fixture
def path(tmp_path):
    Outbox.create(tmp_path / "q.db")
    return tmp_path / "q.db"


def fill(path, count):
    outbox = Outbox(path)
    outbox.add([Reading("may", START + i, {"p_total": i}) for i in range(count)], {})
    return outbox


def test_sends_oldest_first_in_batches(path):
    outbox, client = fill(path, 120), FakeClient()
    sender = SendController(None, path)
    assert [sender.send_one(outbox, client)[0] for _ in range(4)] == [50, 50, 20, 0]
    assert [row["ts"] for batch in client.payloads for row in batch] == list(range(START, START + 120))
    assert client.payloads[0][0] == {"device": "may", "ts": START, "values": {"p_total": 0}}


def test_unconfirmed_readings_stay_and_are_sent_again(path):
    outbox, client = fill(path, 10), FakeClient(["server không xác nhận"])
    sender = SendController(None, path)
    assert sender.send_one(outbox, client) == (0, "server không xác nhận")
    assert outbox.count() == 10 and outbox.state()["send_problem"] == "server không xác nhận"
    assert sender.send_one(outbox, client) == (10, None)
    assert outbox.count() == 0 and outbox.state()["send_problem"] is None
    assert client.payloads[0] == client.payloads[1]


def test_without_a_server_it_keeps_everything_and_says_so(path):
    fill(path, 3)
    stop = threading.Event()
    thread = threading.Thread(target=SendController(None, path).run, args=(stop,))
    thread.start()
    time.sleep(0.2)
    stop.set()
    thread.join(5)
    outbox = Outbox(path)
    assert outbox.count() == 3 and "gsnl-setup" in outbox.state()["server"]["reason"]


def test_run_empties_the_outbox_and_closes_the_connection(path):
    fill(path, 120)
    stop, client = threading.Event(), FakeClient()
    sender = SendController(make_server("x", 1883, "a", "b"), path, lambda *_: client)
    thread = threading.Thread(target=sender.run, args=(stop,))
    thread.start()
    deadline = time.time() + 5
    while Outbox(path).count() and time.time() < deadline:
        time.sleep(0.05)
    stop.set()
    thread.join(5)
    assert sum(map(len, client.payloads)) == 120
    assert Outbox(path).count() == 0 and client.stopped
