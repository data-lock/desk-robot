"""Fixed voice routines for the desk. No command arguments come from speech."""
import ctypes
import http.client
import json
import os
import random
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit


def greeting(text: str) -> str | None:
    phrase = re.sub(r"[\s,!.?-]+", " ", text.lower()).strip()
    if re.fullmatch(r"(?:bed ?time rocke?y|(?:hey )?rocke?y bed ?time)", phrase):
        return "night"
    named = re.fullmatch(r"(hi|good ?morning|bye) rocke?y", phrase)
    if named:
        return "morning" if named[1].startswith("good") else named[1]
    # Only complete farewells can control devices without Rocky's name.
    farewell = re.fullmatch(r"(?:(?:hey )?rocke?y )?good ?(night|bye)(?: rocke?y)?", phrase)
    return farewell[1] if farewell else None


class GreetingWriter:
    """Shuffle creative directions and keep recent replies in memory only."""
    ideas = {
        "welcome": (
            "Give a delighted, slightly surprised reunion in a few words.",
            "Playfully report that the desk crew is complete again.",
            "Give a quiet, affectionate greeting between old friends.",
            "Make a tiny engineering joke about how much better a team of two works.",
            "If you remember a real shared project, nod to it briefly. Otherwise just sound glad.",
        ),
        "night": (
            "Wish them a good dream with one whimsical detail.",
            "Sign off like two crewmates finishing a shift.",
            "Give a soft, sincere goodnight with no joke.",
            "Make a sleepy little joke about your own robot bedtime.",
            "Leave them with a cozy image of tomorrow together.",
        ),
        "bye": ("Give a breezy send-off.", "Offer a warm farewell.", "Sign off with a tiny desk-crew joke."),
    }

    def __init__(self):
        self.remaining = {}
        self.last = {}
        self.recent = {}

    @staticmethod
    def kind(period):
        return "welcome" if period in ("morning", "hi") else period

    def prompt(self, period, text, human):
        kind = self.kind(period)
        bag = self.remaining.setdefault(kind, [])
        if not bag:
            bag.extend(self.ideas[kind])
            random.shuffle(bag)
            if bag[-1] == self.last.get(kind):
                bag[0], bag[-1] = bag[-1], bag[0]
        self.last[kind] = bag.pop()
        hour = time.localtime().tm_hour
        when = ("morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 18
                else "evening" if 18 <= hour < 23 else "late night")
        event = {"welcome": "is here", "night": "is saying goodnight", "bye": "is leaving"}[kind]
        opening = f"{text}\n(" if text else "(Automatic welcome back. No one spoke. "
        recent = self.recent.get(kind, [])
        avoid = " Avoid the openings, jokes and phrasing of these recent lines: " + repr(recent) if recent else ""
        return (f"{opening}{human} {event}. It is {when} locally. Match that time without announcing it. "
                f"{self.last[kind]} Speak in character in one or two short sentences. "
                "No questions, invented events, abilities or device updates. "
                f"Vary the opening and don't always use their name.{avoid})")

    def remember(self, period, line):
        if isinstance(line, str) and line.strip():
            lines = self.recent.setdefault(self.kind(period), [])
            lines.append(line[:240])
            del lines[:-4]


AWAY_SECONDS = 15 * 60


def windows_idle_seconds() -> float:
    class LastInput(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("tick", ctypes.c_uint32)]

    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) / 1000


class AwayTimer:
    def __init__(self):
        self.since = None
        self.previous = None
        self.fired = False

    def due(self, now, seen, idle):
        if self.previous is None or now - self.previous > 5 or not seen["face_checked"]:
            self.since = None
        self.previous = now
        if seen["people"] or idle < 2:
            self.since = None
            self.fired = False
            return False
        if self.fired or not seen["face_checked"]:
            return False
        if self.since is None:
            self.since = now
        if now - self.since < AWAY_SECONDS or idle < AWAY_SECONDS:
            return False
        self.fired = True
        return True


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
