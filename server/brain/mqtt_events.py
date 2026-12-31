"""Transport validation shared by Home Assistant MQTT event consumers."""
from dataclasses import dataclass
from datetime import datetime
import json
import logging

log = logging.getLogger(__name__)
TOPIC = "home/events/v1/#"


@dataclass(frozen=True)
class Event:
    domain: str
    device: str
    name: str
    uid: str
    at: float
    data: dict
    retained: bool


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError
    return stamp.timestamp()


def decode(message):
    """Keep broker metadata outside the JSON trust boundary."""
    try:
        if len(message.payload) > 65536:
            raise ValueError
        body = json.loads(message.payload.decode("utf-8"))
        if not isinstance(body, dict) or type(body.get("schema_version")) is not int:
            raise ValueError
        if body["schema_version"] != 1 or body["source"] != "home_assistant":
            return None
        domain, name = body["domain"], body["event"]
        device, uid = body["device"]["id"], body["event_id"]
        if not all(isinstance(s, str) and s.strip() and len(s) <= 512 and s.isprintable()
                   for s in (domain, name, device, uid)):
            raise ValueError
        if "/" in domain + name or message.topic != f"home/events/v1/{domain}/{name}":
            raise ValueError
        if not all(isinstance(body["device"][k], str) for k in ("name", "area")):
            raise ValueError
        if not isinstance(body["data"], dict) or not isinstance(body["message"], str):
            raise ValueError
        if body["priority"] not in ("low", "normal", "high"):
            raise ValueError
        return Event(domain, device, name, uid, timestamp(body["timestamp"]), body["data"], bool(message.retain))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError, OSError):
        log.warning("Ignoring malformed or mismatched Home Assistant MQTT event")
        return None
