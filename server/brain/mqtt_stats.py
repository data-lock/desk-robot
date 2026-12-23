"""Publish only aggregate statistics and selected live readings."""
import json
import os
import threading

import paho.mqtt.client as mqtt

ROOT = "desk_robot/rocky"
status = "disabled"
discover = threading.Event()
BINARY = {"robot", "awake", "speaking", "thinking", "listening", "camera_stalled"}


def start():
    global status
    host = os.getenv("MQTT_HOST")
    if not host:
        return None
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if os.getenv("MQTT_USERNAME"):
            client.username_pw_set(os.environ["MQTT_USERNAME"], os.getenv("MQTT_PASSWORD"))
        tls = os.getenv("MQTT_TLS", "").lower() in ("1", "true", "yes")
        if tls:
            client.tls_set()
        client.will_set(ROOT + "/availability", "offline", retain=True, qos=1)
        client.on_connect = connected
        client.on_disconnect = disconnected
        client.on_message = birth
        client.max_queued_messages_set(200)
        client.reconnect_delay_set(2, 60)
        client.connect_async(host, int(os.getenv("MQTT_PORT", 8883 if tls else 1883)), keepalive=30)
        status = "connecting"
        client.loop_start()
        return client
    except (ValueError, OSError, TypeError) as error:
        status = "configuration error"
        print(f"MQTT setup failed: {error}")
        return None


def connected(client, userdata, flags, reason, properties):
    global status
    if reason.is_failure:
        status = str(reason)
        if reason.value in (134, 135):  # Bad credentials or not authorized
            client.disconnect()
        return
    status = "connected"
    client.subscribe("homeassistant/status")
    discover.set()


def disconnected(client, userdata, flags, reason, properties):
    global status
    if status == "connected":
        status = "disconnected"


def birth(client, userdata, message):
    if message.payload == b"online":
        discover.set()


def publish(client, snapshot):
    if not client.is_connected():
        return
    values = {}
    for period in ("live", "today", "lifetime"):
        for key, value in snapshot[period].items():
            name = key if period == "live" else period + "_" + key
            if key in BINARY:
                value = "ON" if value else "OFF"
            values[name] = value
    if discover.is_set():
        discover.clear()
        for name in values:
            component = "binary_sensor" if name in BINARY else "sensor"
            config = {
                "name": name.replace("_", " ").capitalize(),
                "unique_id": "desk_robot_rocky_" + name,
                "device": {"identifiers": ["desk_robot_rocky"], "name": "Rocky"},
                "availability_topic": ROOT + "/availability",
                "state_topic": ROOT + "/state",
                "value_template": "{{ value_json." + name + " }}",
                "expire_after": 90,
            }
            for suffix, unit in (("_s", "s"), ("temperature_c", "°C"), ("_dbm", "dBm"),
                                 ("_usd", "USD"), ("fps", "fps")):
                if name.endswith(suffix):
                    config.update(unit_of_measurement=unit, state_class="measurement")
                    break
            topic = f"homeassistant/{component}/desk_robot_rocky/{name}/config"
            client.publish(topic, json.dumps(config), qos=1, retain=True)
        client.publish(ROOT + "/availability", "online", qos=1, retain=True)
    client.publish(ROOT + "/state", json.dumps(values))


def stop(client):
    if client.is_connected():
        client.publish(ROOT + "/availability", "offline", qos=1, retain=True)
    client.disconnect()
    client.loop_stop()
