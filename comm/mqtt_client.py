from __future__ import annotations
from typing import Optional, Any, Dict
import json
import time

try:
    import paho.mqtt.client as mqtt
except Exception:
    mqtt = None


class MqttPublisher:
    def __init__(self, broker: str, port: int, client_id: str = "lineguard-sim"):
        if mqtt is None:
            raise RuntimeError("paho-mqtt not installed. Run: pip install paho-mqtt")

        self.broker = broker
        self.port = port
        self.client_id = client_id
        self.client = mqtt.Client(client_id=client_id)
        self._connected = False

        def on_connect(client, userdata, flags, rc, properties=None):
            self._connected = (rc == 0)

        def on_disconnect(client, userdata, rc, properties=None):
            self._connected = False

        self.client.on_connect = on_connect
        self.client.on_disconnect = on_disconnect

    def connect(self, timeout_s: int = 5):
        self.client.connect(self.broker, self.port, keepalive=60)
        self.client.loop_start()

        t0 = time.time()
        while not self._connected and (time.time() - t0) < timeout_s:
            time.sleep(0.05)

    def publish_json(self, topic: str, payload: Dict[str, Any], qos: int = 0, retain: bool = False):
        data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        self.client.publish(topic, data, qos=qos, retain=retain)

    def close(self):
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:
            pass
