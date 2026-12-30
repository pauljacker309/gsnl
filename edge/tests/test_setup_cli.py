import pytest

from gsnl.config import load_server, make_server
from gsnl.views import setup_cli

SERVER = make_server("x", 1883, "cp2b-a01", "b")


class FakeClient:
    """Like the real client, reports a lost connection when it is stopped."""

    result = (True, "")

    def __init__(self, _server, on_state, trial):
        assert trial
        self.on_state = on_state

    def start(self):
        self.on_state(*self.result)

    def stop(self):
        self.on_state(False, "mất kết nối server")


@pytest.mark.parametrize("result,saved", [((True, ""), True), ((False, "sai mã CP2B hoặc mật khẩu"), False)])
def test_saves_only_a_connection_that_works(tmp_path, monkeypatch, capsys, result, saved):
    answers = iter(["x", "1883", "cp2b-a01"])
    monkeypatch.setattr(FakeClient, "result", result)
    monkeypatch.setattr(setup_cli, "MqttClient", FakeClient)
    monkeypatch.setattr(setup_cli, "SERVER_FILE", tmp_path / "server.toml")
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr("getpass.getpass", lambda _: "b")
    assert setup_cli.main() == (0 if saved else 2)
    assert load_server(tmp_path / "server.toml") == (SERVER if saved else None)
    assert result[1] in capsys.readouterr().err
