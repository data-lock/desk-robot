"""Read live Home Assistant MCP data and send explicit controls to Assist."""
import http.client
import json
import os
import re
from urllib.parse import urlsplit

import yaml


_PREFIX = re.compile(
    r"^(?:(?:i(?:'d| would) like you to|can you|could you|would you) )?(?:please )?"
    r"(?:(?:ask|tell|use|check) )?(?:my )?home\s*assistant\b[\s,.:!?-]*(?:(?:and|to) )?"
    r"(?:(?:find out|tell me|check) )?", re.I)

_AREA_ID = re.compile(r"\b[0-9a-f]{8}(?:-?[0-9a-f]{4}){3}-?[0-9a-f]{12}\b", re.I)
_CONTROL = re.compile(
    r"^(?:(?:can|could|would) you )?(?:please )?"
    r"(?:turn|switch|set|dim|brighten|open|close|start|stop|pause|play|resume|mute|unmute|toggle|activate|lock|unlock|run|cancel|broadcast|increase|decrease)\b", re.I)


def command(question: str, pending=False) -> str | None:
    """Keep explicit device actions on Assist. Let the conversational model handle questions."""
    text = question.strip()
    prefix = _PREFIX.match(text)
    request = text[prefix.end():].strip() if prefix else text
    if prefix and not request:
        return ""
    if not os.getenv("HA_TOKEN"):
        return request if prefix else None
    if re.search(r"\b(lights?|lamps?)\b", request, re.I):
        return None  # Resolve names and follow-ups through the conversational MCP tools.
    if _CONTROL.match(request) and (prefix or pending):
        return re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", request, flags=re.I)
    return None


TOOL_NAME = "home_assistant_live_context"
TOOL = {"type": "function", "function": {
    "name": TOOL_NAME,
    "description": "Read current Home Assistant MCP states for home questions, comparisons and follow-ups. "
                   "Includes exposed rooms, lights, sensors, printer and configured network readings. No history or control.",
    "parameters": {"type": "object", "properties": {
        "terms": {"type": "array", "items": {"type": "string"},
                  "description": "Use short singular English keywords matching any name, room, domain or device class. "
                                 "Examples: [light], [temperature, humidity], [printer, print], [wifi]. "
                                 "Use [] only for a whole-home overview."}
    }, "required": ["terms"], "additionalProperties": False},
}}


LIGHT_NAME = "home_assistant_light"
LIGHT_TOOL = {"type": "function", "function": {
    "name": LIGHT_NAME,
    "description": "Change one exposed light or named light group on explicit request. "
                   "Look up the exact name in live context first. Brightness is a percentage.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string"},
        "action": {"type": "string", "enum": ["on", "off", "set"]},
        "brightness": {"type": "integer", "minimum": 0, "maximum": 100},
        "color": {"type": "string"},
    }, "required": ["name", "action"], "additionalProperties": False},
}}


def _mcp(client, path, headers, name, arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": arguments}}
    client.request("POST", path + "/api/mcp/assist", json.dumps(body),
                   {**headers, "Accept": "application/json, text/event-stream"})
    response = client.getresponse()
    data = response.read()
    if response.status != 200:
        raise ValueError("MCP unavailable")
    result = json.loads(data)["result"]
    if result.get("isError"):
        raise ValueError("MCP request failed")
    return result["content"][0]["text"]


def _context(client, path, headers):
    content = _mcp(client, path, headers, "homeassistant__GetLiveContext", {})
    context = json.loads(content)["result"]
    devices = yaml.safe_load(context.partition("\n")[2])
    if not isinstance(devices, list):
        raise ValueError("Invalid MCP response")
    return devices


def change_light(args):
    name = args.get("name")
    action = args.get("action")
    methods = {"on": "intent__HassTurnOn", "off": "intent__HassTurnOff", "set": "light__HassLightSet"}
    if not isinstance(name, str) or not name.strip() or action not in methods:
        return "Choose one specific light and action.", None
    params = {"name": name, "domain": ["light"]}
    if action == "set":
        if "brightness" in args:
            value = args["brightness"]
            if type(value) is not int or not 0 <= value <= 100:
                return "Invalid brightness. No change made.", None
            params["brightness"] = value
        if isinstance(args.get("color"), str) and args["color"].strip():
            params["color"] = args["color"].strip()
        if len(params) == 2:
            return "Specify brightness or color.", None
    elif "brightness" in args or "color" in args:
        return "Use set for brightness or color. No change made.", None

    url = urlsplit(os.getenv("HA_URL", ""))
    token = os.getenv("HA_TOKEN")
    if not token or url.scheme not in ("http", "https") or not url.hostname or url.username:
        return "Home Assistant is not configured.", None
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    client = connection(url.hostname, url.port, timeout=8)
    path = url.path.rstrip("/")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    try:
        devices = _context(client, path, headers)
        matches = [d for d in devices if name.casefold() in
                   [alias.strip().casefold() for alias in d.get("names", "").split(",")]]
        if len(matches) != 1 or matches[0].get("domain") != "light":
            return "No unique exposed light with that name. Check live context or ask which light.", None
        return _mcp(client, path, headers, methods[action], params), None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError,
            AttributeError, IndexError, yaml.YAMLError):
        return "Could not confirm the light change. Check live context before retrying.", None
    finally:
        client.close()


def live_context(args):
    """Fixed read-only MCP operation. The model cannot select endpoints or service calls."""
    from . import settings
    terms = args.get("terms")
    if not isinstance(terms, list) or not all(isinstance(t, str) for t in terms):
        return "Provide a list of search terms.", None

    def normalize(value):
        return re.sub(r"[\W_]", "", value.casefold())

    terms = [normalize(t) for t in terms if normalize(t)]

    def matches(*values):
        haystack = normalize(" ".join(str(v) for v in values))
        return not terms or any(t in haystack for t in terms)

    token = os.getenv("HA_TOKEN")
    url = urlsplit(os.getenv("HA_URL", ""))
    if not token or url.scheme not in ("http", "https") or not url.hostname or url.username:
        return "Home Assistant is not configured.", None
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    client = connection(url.hostname, url.port, timeout=8)
    path = url.path.rstrip("/")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    errors = (OSError, http.client.HTTPException, ValueError, KeyError, TypeError,
              AttributeError, IndexError, yaml.YAMLError)
    try:
        try:
            devices = _context(client, path, headers)
        except errors:
            return "Home Assistant MCP live context unavailable. Do not guess.", None
        devices = [d for d in devices if matches(d.get("names"), d.get("areas"), d.get("domain"),
                                                (d.get("attributes") or {}).get("device_class"))]
        # Supplement MCP only with user-configured sensors.
        extra = {}
        for label, entity in (("Main Wi-Fi clients", os.getenv("HA_WIFI_CLIENTS")),
                              ("Printer status", os.getenv("HA_PRINT_STATUS")),
                              ("Print time remaining", settings.load()["home_assistant"]["print_remaining"])):
            if not matches(label, entity) or not entity or not re.fullmatch(r"sensor\.[a-z0-9_]+", entity):
                continue
            try:
                client.request("GET", path + "/api/states/" + entity, headers=headers)
                response = client.getresponse()
                data = response.read()
                if response.status == 200:
                    item = json.loads(data)
                    extra[label] = [item["state"], item["attributes"].get("unit_of_measurement")]
            except errors:
                client.close()
        return json.dumps({"exposed": devices, "configured": extra}, ensure_ascii=False, default=str), None
    finally:
        client.close()


def process(text: str) -> str:
    token = os.getenv("HA_TOKEN")
    if not token:
        return "I need a Home Assistant access token first."
    if not text:
        return "What should I ask Home Assistant?"
    try:
        url = urlsplit(os.getenv("HA_URL", ""))
        if url.scheme not in ("http", "https") or not url.hostname or url.username:
            return "Check the Home Assistant address in my settings."
        connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        client = connection(url.hostname, url.port, timeout=10)
        try:
            path = url.path.rstrip("/")
            headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
            body = json.dumps({"text": text, "language": "en", "agent_id": "conversation.home_assistant"})
            client.request("POST", path + "/api/conversation/process", body, headers)
            response = client.getresponse()
            if response.status in (401, 403):
                return "Home Assistant denied access. Check my token and permissions."
            if response.status != 200:
                return f"Home Assistant returned error {response.status}. I can't confirm the result."
            result = json.load(response)["response"]
        finally:
            client.close()
        speech = result.get("speech", {}).get("plain", {}).get("speech")
        if isinstance(speech, str) and speech.strip():
            if _AREA_ID.search(speech):
                if result.get("response_type") == "error":
                    return "Home Assistant couldn't match that request. Try the device's name."
                return _AREA_ID.sub("that room", speech.strip())
            return speech.strip()
        return "Home Assistant didn't give me a spoken result."
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return "I couldn't confirm the result with Home Assistant."
