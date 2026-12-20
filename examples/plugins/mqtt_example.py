"""Example plugin: a custom MQTT source.

For topics that carry a number or JSON you do not need this: the built-in
`mqtt` source handles them.

    sources:
      lab: {type: mqtt, params: {host: broker.local, topics: {temp: lab/sensor1/temp}}}

Write your own, like below, when messages need decoding first. This one
unpacks a binary payload of three little-endian floats:

    sources:
      rig: {type: mqtt_example.binary_frames, params: {host: broker.local, topic: rig/frames}}

It needs paho-mqtt:  uv pip install paho-mqtt
"""

import struct

from gnome_dashboard import REQUIRED, Source


class BinaryFrames(Source):
    """Decodes frames of three floats (pressure, temperature, flow) from one topic."""

    defaults = {"host": "localhost", "port": 1883, "topic": REQUIRED}

    def setup(self):
        import paho.mqtt.client as paho

        self._paho = paho

    def run(self):
        paho = self._paho
        client = paho.Client(paho.CallbackAPIVersion.VERSION2)
        client.on_connect = lambda c, *_: c.subscribe(self.params["topic"])
        client.on_message = self._on_message
        client.connect(self.params["host"], int(self.params["port"]))
        try:
            # loop() returns after at most a second, so shutdown is noticed promptly.
            while not self.stopped:
                if client.loop(timeout=1.0) != paho.MQTT_ERR_SUCCESS:
                    # Raising makes the dashboard dim the widgets and retry with backoff.
                    raise ConnectionError("lost connection to the broker")
        finally:
            client.disconnect()

    def _on_message(self, client, userdata, message):
        if len(message.payload) != 12:
            self.log.warning("ignoring a frame of %d bytes", len(message.payload))
            return
        pressure, temperature, flow = struct.unpack("<3f", message.payload)
        self.emit({"pressure": pressure, "temperature": temperature, "flow": flow})
