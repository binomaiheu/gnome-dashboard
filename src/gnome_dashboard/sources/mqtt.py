"""Values pushed over MQTT. Needs the optional ``paho-mqtt`` package."""

from __future__ import annotations

import json

from .base import REQUIRED, Source
from ..util import sanitize_key


def parse_payload(payload: bytes):
    """A number, a JSON value, or else the text itself."""
    text = payload.decode("utf-8", errors="replace").strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        return json.loads(text)
    except ValueError:
        return text


class Mqtt(Source):
    """Subscribes to MQTT topics and publishes each message as it arrives.

    ``topics`` maps a field name to a topic: ``{temperature: lab/sensor1/temp}``.
    A numeric payload becomes the field's value; a JSON object becomes
    ``<field>.<member>``. With a wildcard topic (``+`` or ``#``) each matching
    topic gets its own key: ``<field>.<topic with underscores>``.
    """

    defaults = {
        "host": "localhost",
        "port": 1883,
        "topics": REQUIRED,
        "username": None,
        "password": None,
        "tls": False,
        "keepalive": 60,
    }

    def setup(self):
        try:
            import paho.mqtt.client as paho
        except ImportError:
            raise RuntimeError(
                "the mqtt source needs paho-mqtt: install it with  uv pip install paho-mqtt"
            ) from None
        self._paho = paho
        topics = self.params["topics"]
        if isinstance(topics, str):
            topics = [topics]
        if isinstance(topics, list):
            topics = {sanitize_key(topic): topic for topic in topics}
        if not isinstance(topics, dict) or not topics:
            raise ValueError("topics must map field names to MQTT topics")
        self._topics = {str(field): str(topic) for field, topic in topics.items()}

    def _on_connect(self, client, userdata, flags, reason, *extra):
        failed = reason.is_failure if hasattr(reason, "is_failure") else reason != 0
        if failed:
            self._refused = f"broker refused the connection: {reason}"
            return
        for topic in self._topics.values():
            client.subscribe(topic)

    def _on_message(self, client, userdata, message):
        value = parse_payload(message.payload)
        for field, subscription in self._topics.items():
            if self._paho.topic_matches_sub(subscription, message.topic):
                if "+" in subscription or "#" in subscription:
                    self.emit({field: {sanitize_key(message.topic): value}})
                else:
                    self.emit({field: value})

    def run(self):
        paho = self._paho
        if hasattr(paho, "CallbackAPIVersion"):  # paho-mqtt 2.x
            client = paho.Client(paho.CallbackAPIVersion.VERSION2)
        else:
            client = paho.Client()
        if self.params["username"]:
            client.username_pw_set(self.params["username"], self.params["password"])
        if self.params["tls"]:
            client.tls_set()
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        self._refused = None
        client.connect(self.params["host"], int(self.params["port"]), int(self.params["keepalive"]))
        try:
            while not self.stopped:
                code = client.loop(timeout=1.0)
                if self._refused:
                    raise ConnectionError(self._refused)
                if code != paho.MQTT_ERR_SUCCESS:
                    raise ConnectionError(f"lost connection to the broker ({paho.error_string(code)})")
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
