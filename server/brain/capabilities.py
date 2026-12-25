"""Build the searchable inventory from the tools actually offered this turn."""
import json
import re

from . import settings

TOOL = {"type": "function", "function": {
    "name": "search_capabilities",
    "description": "Find available tools and selected sources before saying something is missing. Empty query lists all.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                   "required": ["query"], "additionalProperties": False}}}


def search(args, tools):
    ha = settings.load()["home_assistant"]
    hints = {
        "home_weather": "weather forecast rain umbrella temperature " + (ha["weather"] or "(no provider selected)"),
        "home_assistant_live_context": "Home Assistant exposed devices sensors " + ha["print_remaining"],
        "home_assistant_light": "Home Assistant lights " + ha["office_lights"],
    }
    words = set(re.findall(r"\w+", str(args.get("query", "")).casefold()))
    matches = {}
    for tool in tools:
        fn = tool.get("function", {})
        name = fn.get("name")
        if not name or name == "search_capabilities":
            continue
        description = (hints.get(name, "") + " " + fn.get("description", "")[:150]).strip()
        if not words or any(w in (name + " " + description).casefold() for w in words):
            matches[name] = description
    return json.dumps({"configured_tools": matches, "live_status": "Requires a fresh query"}), None
