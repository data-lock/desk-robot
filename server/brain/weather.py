"""Read only the weather entity chosen in the dashboard."""
import http.client
import json
import os
import re
from urllib.parse import urlsplit

from . import settings

TOOL = {"type": "function", "function": {
    "name": "home_weather",
    "description": "Check selected Home Assistant weather provider (including SMHI) and retrieve fresh conditions or forecasts.",
    "parameters": {"type": "object", "properties": {
        "period": {"type": "string", "enum": ["current", "daily", "hourly"]}
    }, "required": ["period"], "additionalProperties": False}}}


def read(args):
    period = args.get("period")
    if period not in ("current", "daily", "hourly"):
        return "Choose current, daily or hourly.", None
    entity = settings.load()["home_assistant"]["weather"]
    if not re.fullmatch(r"weather\.[a-z0-9_]+", entity):
        return "Choose a weather provider in dashboard Home Assistant settings.", None
    url = urlsplit(os.getenv("HA_URL", ""))
    token = os.getenv("HA_TOKEN")
    if not token or url.scheme not in ("http", "https") or not url.hostname or url.username:
        return "Home Assistant is not configured.", None
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    client = connection(url.hostname, url.port, timeout=8)
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    def request(path, body=None):
        client.request("GET" if body is None else "POST", url.path.rstrip("/") + "/api/" + path,
                       None if body is None else json.dumps(body), headers)
        response = client.getresponse()
        data = response.read()
        if response.status != 200:
            raise ValueError
        return json.loads(data)

    try:
        state = request("states/" + entity)
        if state["state"] in ("unknown", "unavailable"):
            return "Selected weather provider unavailable.", None
        attrs = state["attributes"]
        result = {"entity": entity, "condition": state["state"],
                  "current": {k: v for k, v in attrs.items() if k.endswith("_unit") or k in (
                      "temperature", "humidity", "wind_speed", "pressure", "attribution", "cloud_coverage")}}
        if period != "current":
            data = request("services/weather/get_forecasts?return_response", {"entity_id": entity, "type": period})
            forecast = data["service_response"][entity]["forecast"]
            result[period] = forecast[:48 if period == "hourly" else 10]
            if not result[period]:
                return "No forecast returned.", None
        return json.dumps(result, ensure_ascii=False), None
    except (OSError, ValueError, http.client.HTTPException, KeyError, TypeError):
        return "Could not retrieve " + period + " weather. Check provider access and support.", None
    finally:
        client.close()
