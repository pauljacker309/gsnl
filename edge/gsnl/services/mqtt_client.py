"""The one connection from this CP2B to the server."""

import json
import threading
from collections.abc import Callable

import paho.mqtt.client as mqtt

from gsnl.config import Server

NO_SUBSCRIBERS = 0x10
LOGIN_REFUSED = (0x86, 0x87)
REASONS = {
    0x87: "server không cho CP2B này gửi số liệu",
    NO_SUBSCRIBERS: "server chưa có chương trình nhận số liệu",
}


class MqttClient:
    """MQTT 5, because older versions confirm messages that the server has actually thrown away."""

    def __init__(
        self,
        server: Server,
        on_state: Callable[[bool, str], None] = lambda *_: None,
        trial: bool = False,
    ):
        """A trial only checks the connection. It must not replace or speak for the running service."""
        self._trial = trial
        self.connected = threading.Event()
        self._topic = f"dien/{server.gateway}"
        self._on_state = on_state
        self._waiting: dict[int, tuple[threading.Event, list[int]]] = {}
        self._lock = threading.Lock()
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=server.gateway + ("-thu" if trial else ""), protocol=mqtt.MQTTv5
        )
        self._client.username_pw_set(server.gateway, server.password)
        if server.tls:
            self._client.tls_set()
        if not trial:
            self._client.will_set(f"{self._topic}/trang-thai", json.dumps({"online": False}), 1, True)
        self._client.reconnect_delay_set(1, 60)
        self._client.on_connect = self._connected
        self._client.on_connect_fail = lambda *_: self._on_state(False, "không tới được server")
        self._client.on_disconnect = self._disconnected
        self._client.on_publish = self._published
        self._client.connect_async(server.host, server.port, keepalive=30)

    def start(self) -> None:
        self._client.loop_start()

    def stop(self) -> None:
        if self.connected.is_set() and not self._trial:
            self.announce("trang-thai", {"online": False}).wait_for_publish(2)
        self._client.disconnect()
        self._client.loop_stop()

    def send(self, payload: str, timeout: float = 30) -> str | None:
        """Return None once the server has the data, or the reason why it does not."""
        done, result = threading.Event(), []
        with self._lock:
            info = self._client.publish(f"{self._topic}/du-lieu", payload, qos=1)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                return "mất kết nối server"
            self._waiting[info.mid] = (done, result)
        answered = done.wait(timeout)
        with self._lock:
            self._waiting.pop(info.mid, None)
        if not answered:
            return "server không xác nhận"
        return None if result[0] == 0 else _reason(result[0])

    def announce(self, name: str, content: dict) -> mqtt.MQTTMessageInfo:
        """State rather than readings: the broker keeps the latest one for whoever connects later."""
        return self._client.publish(f"{self._topic}/{name}", json.dumps(content), qos=1, retain=True)

    def _connected(self, _client, _userdata, _flags, reason, _properties) -> None:
        if reason.is_failure:
            refused = reason.value in LOGIN_REFUSED
            self._on_state(False, "sai mã CP2B hoặc mật khẩu" if refused else _reason(reason.value))
            return
        if not self._trial:
            self.announce("trang-thai", {"online": True})
        self.connected.set()
        self._on_state(True, "")

    def _disconnected(self, _client, _userdata, _flags, reason, _properties) -> None:
        if self.connected.is_set():
            self.connected.clear()
            self._on_state(False, "mất kết nối server")

    def _published(self, _client, _userdata, mid, reason, _properties) -> None:
        with self._lock:
            waiting = self._waiting.get(mid)
        if waiting:
            done, result = waiting
            result.append(reason.value)
            done.set()


def _reason(code: int) -> str:
    return REASONS.get(code, f"server từ chối (mã {code})")
