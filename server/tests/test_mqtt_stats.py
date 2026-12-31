import json
from types import SimpleNamespace
from unittest.mock import Mock

from brain import mqtt_stats as mqtt


def test_live_text_and_timing():
    client = Mock()
    eyes = SimpleNamespace(last_heard="private question", last_said="å" * 300)
    speech = dict(lines=[["private answer", 0, None]], pos=0.2, given=1, level=0.4)
    state = dict(hearing=True, voice_recent=False, level_recent=0.03,
                 speech=speech, focus=dict(active=True, error="private error"), unrelated=42)
    mqtt.publish_live(client, state, eyes, False)
    topic, payload = client.publish.call_args.args
    assert topic == "desk_robot/rocky/live"
    assert "private" not in payload
    assert json.loads(payload) == dict(hearing=True, voice_recent=False, level_recent=0.03,
                                       speech=dict(pos=0.2, given=1, level=0.4), focus=dict(active=True))
    mqtt.publish_live(client, state, eyes, True)
    data = json.loads(client.publish.call_args.args[1])
    assert data["speech"]["lines"][0][0] == "private answer"
    assert data["last_said"] == eyes.last_said
    assert data["last_heard"] == eyes.last_heard
    state["speech"] = None
    mqtt.publish_live(client, state, eyes, False)
    assert json.loads(client.publish.call_args.args[1])["speech"] is None


def test_discovery_and_disable_text():
    client = Mock()
    snapshot = dict(live=dict(awake=True), today={}, lifetime={})
    for enabled in (True, False):
        client.reset_mock()
        mqtt.discover.set()
        mqtt.publish(client, snapshot, enabled)
        configs = {c.args[0].split("/")[-2]: c.args[1] for c in client.publish.call_args_list
                   if c.args[0].endswith("/config") and c.kwargs["retain"]}
        for key in mqtt.LIVE + mqtt.TEXT:
            if key in mqtt.TEXT and not enabled:
                assert configs[key] == ""
            else:
                assert json.loads(configs[key])["state_topic"] == mqtt.LIVE_TOPIC
        assert json.loads(configs["awake"])["state_topic"] == mqtt.ROOT + "/state"
        assert json.loads(client.publish.call_args.args[1]) == {"awake": "ON"}


def test_availability_refresh_without_discovery(monkeypatch):
    client = Mock()
    monkeypatch.setattr(mqtt, "next_availability", 0.0)
    monkeypatch.setattr(mqtt, "face_pending", False)
    monkeypatch.setattr(mqtt, "time", Mock())
    mqtt.discover.clear()
    for now, rc, expected in [(1, 0, True), (30, 0, False), (31, 1, True), (32, 0, True)]:
        client.reset_mock()
        client.publish.return_value.rc = rc
        mqtt.time.monotonic.return_value = now
        mqtt.publish(client, dict(live={}, today={}, lifetime={}))
        if expected:
            client.publish.assert_any_call(mqtt.ROOT + "/availability", "online", qos=1, retain=True)
        assert client.publish.call_count == 1 + int(expected)
    client.reset_mock()
    mqtt.discover.set()
    mqtt.publish(client, dict(live={}, today={}, lifetime={}))
    client.publish.assert_any_call(mqtt.ROOT + "/availability", "online", qos=1, retain=True)


def test_face_pack_retained_on_change_and_rediscovery(monkeypatch):
    client = Mock()
    client.publish.return_value.rc = 0
    monkeypatch.setattr(mqtt, "face_pending", False)
    monkeypatch.setattr(mqtt, "face_payload", None)
    snapshot = dict(live={}, today={}, lifetime={})
    for name, discover, expected in [("Default", True, 1), ("Default", False, 0),
                                     ("Bean", False, 1), ("Bean", True, 1)]:
        client.reset_mock()
        if discover:
            mqtt.discover.set()
        mqtt.set_face_pack({"name": name})
        mqtt.publish(client, snapshot)
        calls = [c for c in client.publish.call_args_list if c.args[0] == mqtt.FACE_TOPIC]
        assert len(calls) == expected
        if calls:
            assert calls[0].kwargs == {"retain": True, "qos": 1}
            assert json.loads(calls[0].args[1]) == {"pack": {"name": name}}
