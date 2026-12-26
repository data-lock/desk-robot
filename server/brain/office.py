"""Fixed voice routines for the desk. No command arguments come from speech."""
import ctypes
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit


def greeting(text: str) -> str | None:
    phrase = re.sub(r"[\s,!.?-]+", " ", text.lower()).strip()
    named = re.fullmatch(r"(hi|good ?morning|bye) rocke?y", phrase)
    if named:
        return "morning" if named[1].startswith("good") else named[1]
    # Only complete farewells can control devices without Rocky's name.
    farewell = re.fullmatch(r"(?:(?:hey )?rocke?y )?good ?(night|bye)(?: rocke?y)?", phrase)
    return farewell[1] if farewell else None


def displays(on: bool) -> None:
    if on:
        # A one-time display idle timer reset lets Windows resume normal power management.
        if not ctypes.windll.kernel32.SetThreadExecutionState(0x00000002):  # ES_DISPLAY_REQUIRED
            raise OSError("Windows rejected display wake")
        return
    script = Path.home() / "Documents" / "ScreenOff.cmd"
    if not script.is_file():
        raise FileNotFoundError(script)
    subprocess.run([os.environ["COMSPEC"], "/d", "/c", "ScreenOff.cmd"], cwd=script.parent,
                   creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=12)


def lights(on: bool, entity: str) -> None:
    url = urlsplit(os.getenv("HA_URL", ""))
    token = os.getenv("HA_TOKEN")
    if not token or not url.hostname or url.scheme not in ("https", "http") or not re.fullmatch(r"light\.\w+", entity):
        raise ValueError("Check HA_URL, HA_TOKEN and the office light selection")
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    client = connection(url.hostname, url.port, timeout=10)
    path = url.path.rstrip("/") + "/api/"
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    target = "on" if on else "off"
    try:
        client.request("POST", path + "services/light/turn_" + target, json.dumps({"entity_id": entity}), headers)
        response = client.getresponse()
        response.read()
        if response.status != 200:
            raise OSError(f"Light service returned {response.status}")
        for delay in (0.25, 0.5, 1, 1):
            time.sleep(delay)
            client.request("GET", path + "states/" + entity, headers=headers)
            response = client.getresponse()
            if response.status != 200:
                break
            if json.load(response).get("state") == target:
                return
        raise OSError("Office light state unconfirmed")
    finally:
        client.close()
