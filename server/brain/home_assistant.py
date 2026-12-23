"""Pass direct user commands to Home Assistant's built-in Assist agent."""
import http.client
import json
import os
import re
from urllib.parse import urlsplit

import yaml


_PREFIX = re.compile(
    r"^(?:(?:i(?:'d| would) like you to|can you|could you|would you) )?(?:please )?"
    r"(?:(?:ask|tell|use|check) )?home\s*assistant\b[\s,.:!?-]*(?:(?:and|to) )?"
    r"(?:(?:find out|tell me|check) )?", re.I)
_PRINT_TIME = re.compile(r"\b(?:how (?:much )?(?:longer?|long|time)|remaining time|time (?:left|remaining))\b", re.I)


def print_time_query(text):
    return (os.getenv("HA_PRINT_REMAINING") and _PRINT_TIME.search(text)
            and re.search(r"\b(?:print|printer|printing|3d print)\b", text, re.I))
_TEMPERATURE = re.compile(
    r"\b(?:how (?:warm|hot|cold|cool)|(?:what(?:'s| is)|check|tell me|read|find out)\b.*\btemp(?:erature)?)\b",
    re.I)
_AREA_ID = re.compile(r"\b[0-9a-f]{8}(?:-?[0-9a-f]{4}){3}-?[0-9a-f]{12}\b", re.I)
_LIGHTS = re.compile(
    r"^(?:please |can you |could you )?(?:turn|switch|set|dim|brighten|is|are)\b"
    r".*\b(?:lights?|lamps?)\b", re.I)


def command(question: str) -> str | None:
    text = question.strip()
    prefix = _PREFIX.match(text)
    request = text[prefix.end():].strip() if prefix else text
    if print_time_query(request):
        return request
    if os.getenv("HA_TOKEN") and (_TEMPERATURE.search(text) or re.search(r"\bhumid(?:ity)?\b", text, re.I)):
        room = re.search(r"\bin (?:my |the )?([\w '’-]+?)(?: right now)?[?.!]*$", request, re.I)
        if room:
            kind = "humidity" if "humid" in text.lower() else "temperature"
            return f"What is the {kind} in the {room[1]}?"
        if re.search(r"\b(?:office|bedroom|greenhouse|outside|living room)\b", request, re.I):
            return request
    if prefix:
        return request
    if os.getenv("HA_TOKEN") and _LIGHTS.match(text):
        return re.sub(r"^(?:please |can you |could you )", "", text, flags=re.I)
    return None


def _tokens(text):
    text = re.sub(r"['’]s\b", "", text.casefold())
    return set(re.findall(r"\w+", text)) - {"the", "my", "sensor", "temperature", "humidity"}


def _reading(client, path, headers, text):
    """Resolve a single exposed sensor locally using HA's stateless MCP endpoint."""
    kind = "humidity" if "humid" in text.casefold() else "temperature"
    if kind == "temperature" and not _TEMPERATURE.search(text):
        return None
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "homeassistant__GetLiveContext", "arguments": {}}}
    client.request("POST", path + "/api/mcp/assist", json.dumps(body),
                   {**headers, "Accept": "application/json, text/event-stream"})
    response = client.getresponse()
    data = response.read()
    if response.status != 200:
        return None
    content = json.loads(data)["result"]["content"][0]["text"]
    context = json.loads(content)["result"]
    devices = yaml.safe_load(context.partition("\n")[2])
    query = _tokens(text)
    matches = []
    for device in devices:
        attrs = device.get("attributes") or {}
        if device.get("domain") != "sensor" or attrs.get("device_class") != kind:
            continue
        name = device["names"].split(",")[0]
        area = device.get("areas") or ""
        area_words = _tokens(area)
        names = _tokens(name)
        if names and names <= query:
            score = len(names) + 1
        elif area_words and all(word in query or word + "s" in query for word in area_words):
            score = len(area_words)
        elif area and area.casefold().endswith(" office") and "office" in query:
            # Use a short room name only if there is a single best match.
            score = 1
        else:
            continue
        state = device.get("state")
        if state in ("unknown", "unavailable", None):
            answer = f"{name} is unavailable."
        else:
            answer = f"{name} is {state} {attrs.get('unit_of_measurement', '')}."
        matches.append((score, answer))
    matches.sort(reverse=True)
    if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
        return None
    print(f"Home Assistant MCP: matched {kind} sensor")
    return matches[0][1]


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
            if print_time_query(text):
                sensor = os.environ["HA_PRINT_REMAINING"]
                client.request("GET", path + "/api/states/" + sensor, headers=headers)
                response = client.getresponse()
                if response.status != 200:
                    return "I couldn't read the printer's remaining time."
                result = json.load(response)
                scale = {"h": 60, "min": 1, "s": 1 / 60}.get(result["attributes"].get("unit_of_measurement"))
                if not scale or result["state"] in ("unknown", "unavailable"):
                    return "The printer has no time estimate right now."
                minutes = round(float(result["state"]) * scale)
                if minutes <= 0:
                    return "The printer reports zero minutes remaining."
                unit = "minute" if minutes == 1 else "minutes"
                return f"About {minutes} {unit} left on your print."
            try:
                reading = _reading(client, path, headers, text)
                if reading:
                    return reading
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError,
                    AttributeError, IndexError, yaml.YAMLError):
                client.close()
            if _TEMPERATURE.search(text):
                if "office" in _tokens(text) and os.getenv("HA_OFFICE_TEMPERATURE"):
                    text = f"What is the {os.environ['HA_OFFICE_TEMPERATURE']}?"
                elif os.getenv("HA_BEDROOM_ALIAS") and re.search(r"\b" + re.escape(os.environ["HA_BEDROOM_ALIAS"]) + r"(?:['’]?s)?\s+bedroom\b", text, re.I) and os.getenv("HA_BEDROOM_TEMPERATURE"):
                    text = f"What is the {os.environ['HA_BEDROOM_TEMPERATURE']}?"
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
