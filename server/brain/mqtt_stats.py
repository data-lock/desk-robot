"""Publish statistics and live interaction data with optional conversation text."""
import json
import os
import threading
import time

import paho.mqtt.client as mqtt

from . import mqtt_events

ROOT = "desk_robot/rocky"
status = "disabled"
subscription = "pending"
discover = threading.Event()
AVAILABILITY_INTERVAL = 30
next_availability = 0.0
BINARY = {"robot", "awake", "speaking", "thinking", "listening", "camera_stalled"}


def start(on_event=None):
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
        if on_event:
            client.message_callback_add(mqtt_events.TOPIC, lambda client, userdata, msg: on_event(msg))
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
    global status, subscription
    if reason.is_failure:
        status = str(reason)
        if reason.value in (134, 135):  # Bad credentials or not authorized
            client.disconnect()
        return
    status = "connected"
    subscription = "pending"
    client.subscribe("homeassistant/status")
    rc, event_mid = client.subscribe(mqtt_events.TOPIC, qos=1)
    if rc != mqtt.MQTT_ERR_SUCCESS:
        subscription = "failed"
        print("MQTT event subscription could not be sent")

    def subscribed(client, userdata, mid, reasons, properties):
        global subscription
        if mid == event_mid:
            if not reasons or reasons[0].is_failure:
                subscription = "rejected"
                print("MQTT event subscription rejected; check broker read permissions")
            else:
                subscription = "active"
                print(f"MQTT event subscription active (QoS {reasons[0].value})")

    client.on_subscribe = subscribed
    discover.set()


def disconnected(client, userdata, flags, reason, properties):
    global status
    if status == "connected":
        status = "disconnected"


def birth(client, userdata, message):
    if message.topic == "homeassistant/status" and message.payload == b"online":
        discover.set()


LIVE = ("hearing", "level_recent", "voice_recent", "speech", "focus")
TEXT = ("last_heard", "last_said")
LIVE_TOPIC = ROOT + "/live"
FACE_TOPIC = ROOT + "/face_pack"
face_payload = None
face_pending = False


def set_face_pack(pack):
    global face_payload, face_pending
    payload = json.dumps({"pack": pack}, ensure_ascii=False)
    if payload != face_payload:
        face_payload = payload
        face_pending = True


def share_text():
    return os.getenv("MQTT_SHARE_TEXT", "").lower() in ("1", "true", "yes")


def publish_live(client, state, eyes, include_text):
    data = {key: state[key] for key in LIVE}
    data["focus"] = {"active": state["focus"]["active"]}
    if include_text:
        data.update(last_heard=eyes.last_heard, last_said=eyes.last_said)
    elif data["speech"] is not None:
        data["speech"] = {k: data["speech"][k] for k in ("pos", "given", "level")}
    client.publish(LIVE_TOPIC, json.dumps(data, ensure_ascii=False))


def publish(client, snapshot, include_text=False):
    global face_pending, next_availability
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
        next_availability = 0.0
        face_pending = True
        config = {
            "name": "Face pack",
            "unique_id": "desk_robot_rocky_face_pack",
            "device": {"identifiers": ["desk_robot_rocky"], "name": "Rocky"},
            "state_topic": FACE_TOPIC,
            "value_template": "{{ value_json.pack.name }}",
            "json_attributes_topic": FACE_TOPIC,
        }
        client.publish("homeassistant/sensor/desk_robot_rocky/face_pack/config",
                       json.dumps(config), qos=1, retain=True)
        for name in (*values, *LIVE, *TEXT):
            if name == "animation":
                continue  # carried as an attribute, never as a long sensor state
            binary = name in BINARY or name in ("hearing", "voice_recent", "focus", "speech")
            component = "binary_sensor" if binary else "sensor"
            config = {
                "name": name.replace("_", " ").capitalize(),
                "unique_id": "desk_robot_rocky_" + name,
                "device": {"identifiers": ["desk_robot_rocky"], "name": "Rocky"},
                "availability_topic": ROOT + "/availability",
                "state_topic": ROOT + "/state",
                "value_template": "{{ value_json." + name + " }}",
                "expire_after": 90,
            }
            if name == "activity":
                config.update(json_attributes_topic=ROOT + "/state",
                              json_attributes_template="{{ {'animation': value_json.animation | default(none)} | tojson }}")
            if name in LIVE or name in TEXT:
                config["state_topic"] = LIVE_TOPIC
                if binary:
                    condition = "value_json." + name
                    if name == "focus":
                        condition += ".active"
                    elif name == "speech":
                        condition += " is not none"
                    config["value_template"] = "{{ 'ON' if " + condition + " else 'OFF' }}"
                if name in TEXT:
                    config["value_template"] = "{{ value_json." + name + "[:255] or '-' }}"
                if name in TEXT or name == "speech":
                    config.update(json_attributes_topic=LIVE_TOPIC,
                                  json_attributes_template="{{ {'" + name + "': value_json." + name + "} | tojson }}")
            for suffix, unit in (("_s", "s"), ("temperature_c", "°C"), ("_dbm", "dBm"),
                                 ("_usd", "USD"), ("fps", "fps")):
                if name.endswith(suffix):
                    config.update(unit_of_measurement=unit, state_class="measurement")
                    break
            topic = f"homeassistant/{component}/desk_robot_rocky/{name}/config"
            # Clear retained text discovery when sharing is switched off.
            payload = "" if name in TEXT and not include_text else json.dumps(config)
            client.publish(topic, payload, qos=1, retain=True)
    # Refresh the retained state even if a delayed last will overwrote it.
    now = time.monotonic()
    if now >= next_availability:
        result = client.publish(ROOT + "/availability", "online", qos=1, retain=True)
        if result.rc == mqtt.MQTT_ERR_SUCCESS:
            next_availability = now + AVAILABILITY_INTERVAL
    if face_pending and face_payload:
        result = client.publish(FACE_TOPIC, face_payload, qos=1, retain=True)
        face_pending = result.rc != mqtt.MQTT_ERR_SUCCESS
    client.publish(ROOT + "/state", json.dumps(values))


def stop(client):
    if client.is_connected():
        client.publish(ROOT + "/availability", "offline", qos=1, retain=True)
    client.disconnect()
    client.loop_stop()
