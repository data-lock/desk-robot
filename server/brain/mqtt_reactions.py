"""Local reaction rules for validated Home Assistant events. Never execute publisher text."""
import asyncio
from collections import deque
from contextlib import closing
from datetime import datetime
import json
import logging
import os
import re
import sqlite3
import time

from . import config, mqtt_events, printer

log = logging.getLogger(__name__)
BUILTINS = {("printer", printer.DEVICE, name) for name in printer.JOB | printer.DEVICE_EVENTS}
MODES = ("silent", "speak", "ai", "face", "gesture")
MAX_RULES = 256


def defaults(key):
    mode, face = "silent", "curious"
    if key in BUILTINS and key[2] in printer.ALERTS:
        mode, face = "speak", "sad"
        if key[2] in ("print_started", "print_finished"):
            mode, face = "ai", "happy" if key[2] == "print_finished" else "excited"
    return dict(mode=mode, face=face, fireworks=key in BUILTINS and key[2] == "print_finished",
                text="", instruction="", cooldown=0, awake=False,
                presence=False, start="", end="", priority="normal")


def validate(key, changes):
    rule = defaults(key)
    if not isinstance(changes, dict) or changes.keys() - rule.keys():
        raise ValueError("Invalid MQTT settings")
    rule.update(changes)
    if rule["mode"] not in MODES or rule["face"] not in config.EMOTIONS:
        raise ValueError("Choose a reaction and expression")
    if rule["priority"] not in ("normal", "high"):
        raise ValueError("Invalid priority")
    if type(rule["cooldown"]) is not int or not 0 <= rule["cooldown"] <= 86400:
        raise ValueError("Cooldown must be 0 to 86400 seconds")
    if any(type(rule[k]) is not bool for k in ("awake", "presence", "fireworks")):
        raise ValueError("Invalid condition")
    for field in ("text", "instruction"):
        value = rule[field]
        if not isinstance(value, str) or len(value) > 240 or (value and not value.isprintable()):
            raise ValueError("Use up to 240 printable characters per line")
        rule[field] = value.strip()
    for field in ("start", "end"):
        if not isinstance(rule[field], str) or not re.fullmatch(r"(?:(?:[01]\d|2[0-3]):[0-5]\d)?", rule[field]):
            raise ValueError("Use 24-hour times")
    if bool(rule["start"]) != bool(rule["end"]) or (rule["start"] and rule["start"] == rule["end"]):
        raise ValueError("Set two different quiet times or clear both")
    return rule


def blocked(rule, now, last, awake, present):
    if rule["mode"] == "silent":
        return "Silent"
    if last and now - last < rule["cooldown"]:
        return "Cooldown"
    if rule["awake"] and not awake:
        return "Asleep"
    if rule["presence"] and not present:
        return "No presence"
    start, end = rule["start"], rule["end"]
    clock = datetime.fromtimestamp(now).strftime("%H:%M")
    if start and (start <= clock < end if start < end else clock >= start or clock < end):
        return "Quiet hours"
    return ""


class Consumer:
    """One ordered state writer and a separate, bounded priority queue for reactions."""
    def __init__(self, path, speak, busy, aside=None, conditions=lambda: (False, False)):
        try:
            freshness = max(0, int(os.getenv("MQTT_EVENT_FRESHNESS_SECONDS", "300")))
        except ValueError:
            freshness = 300
        self.path = path
        self.printer = printer.monitor = printer.Printer(path, freshness)
        self.loop = asyncio.get_running_loop()
        self.pending = asyncio.Queue(256)
        self.alerts = asyncio.PriorityQueue(32)
        self.speak, self.busy, self.aside, self.conditions = speak, busy, aside, conditions
        self.rules = {key: defaults(key) for key in sorted(BUILTINS)}
        self.seen = deque(maxlen=512)
        self.last = {}
        self.fired = {}
        self.history = deque(maxlen=80)
        self.sequence = 0
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS mqtt_rules (key TEXT PRIMARY KEY, rule TEXT, seen REAL, fired REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS mqtt_recent (uid TEXT PRIMARY KEY)")
            for raw, rule, seen, fired in db.execute("SELECT * FROM mqtt_rules"):
                key = tuple(json.loads(raw))
                self.rules[key] = validate(key, json.loads(rule)) if rule else defaults(key)
                self.last[key], self.fired[key] = seen, fired
            self.seen.extend(row[0] for row in db.execute("SELECT uid FROM mqtt_recent ORDER BY rowid"))

    def persist(self, key, field, value, uid=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(f"INSERT INTO mqtt_rules(key,{field}) VALUES (?,?) "
                       f"ON CONFLICT(key) DO UPDATE SET {field}=excluded.{field}", (json.dumps(key), value))
            if uid:
                db.execute("INSERT OR REPLACE INTO mqtt_recent VALUES (?)", (uid,))
                db.execute("DELETE FROM mqtt_recent WHERE rowid NOT IN "
                           "(SELECT rowid FROM mqtt_recent ORDER BY rowid DESC LIMIT 512)")

    async def dashboard(self, payload):
        if "key" in payload:
            raw = payload["key"]
            if not isinstance(raw, list) or not all(isinstance(s, str) for s in raw) or tuple(raw) not in self.rules:
                raise ValueError("Unknown event")
            key = tuple(raw)
            rule = validate(key, payload.get("rule"))
            await asyncio.to_thread(self.persist, key, "rule", json.dumps(rule))
            self.rules[key] = rule
        return dict(events=[dict(key=k, rule=r, default=defaults(k), last=self.last.get(k))
                            for k, r in self.rules.items()], log=list(self.history), faces=list(config.EMOTIONS))

    def receive(self, message):
        event = mqtt_events.decode(message)
        if event and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.enqueue, event)

    def enqueue(self, event):
        try:
            self.pending.put_nowait(event)
        except asyncio.QueueFull:
            log.warning("MQTT event queue full")

    async def consume(self):
        while True:
            event = await self.pending.get()
            try:
                await self.route(event)
            except Exception as exc:
                log.warning("MQTT event processing failed (%s)", type(exc).__name__)
            finally:
                self.pending.task_done()

    async def route(self, event):
        key = (event.domain, event.device, event.name)
        now = time.time()
        self.sequence += 1
        row = dict(key=key, at=event.at, received=now, result="Processing")
        self.history.appendleft(row)
        if key not in self.rules and len(self.rules) >= MAX_RULES:
            row["result"] = "Discovery limit"
            return
        if event.uid in self.seen or event.at > now + 30:
            row["result"] = "Duplicate" if event.uid in self.seen else "Future timestamp"
            return
        if self.last.get(key) and self.last[key] > event.at:
            row["result"] = "Older event"
            return
        rule = self.rules.setdefault(key, defaults(key))
        if key in BUILTINS:
            line = await asyncio.to_thread(self.printer.accept, event, now, configured=True)
        else:
            # Unknown payloads are never spoken or sent to a model.
            line = " ".join(re.findall(r"[^\W_]+", event.name))[:100] + "."
        await asyncio.to_thread(self.persist, key, "seen", event.at, event.uid)
        self.seen.append(event.uid)
        self.last[key] = event.at
        reason = blocked(rule, now, self.fired.get(key), *self.conditions())
        if event.retained:
            reason = "Retained"
        elif now - event.at > self.printer.freshness:
            reason = "Stale"
        elif not line and not reason:
            reason = "Repeated or superseded"
        if reason or rule != self.rules[key]:
            row["result"] = reason or "Rule changed"
            return
        if self.alerts.full():
            row["result"] = "Queue full"
            return
        layers = self.printer.snapshot(now)["last_job"].get("total_layers") if key in BUILTINS else None
        row["result"] = "Queued"
        self.alerts.put_nowait((rule["priority"] != "high", self.sequence, row, rule, rule["text"] or line, layers))

    async def announce(self):
        while True:
            _, _, row, rule, line, layers = await self.alerts.get()
            key = row["key"]
            deadline = row["at"] + self.printer.freshness
            try:
                def skip():
                    if rule != self.rules[key]:
                        return "Rule changed"
                    if time.time() > deadline:
                        return "Expired"
                    return blocked(rule, time.time(), self.fired.get(key), *self.conditions())

                while self.busy() and not skip():
                    await asyncio.sleep(.25)
                reason = skip()
                if reason:
                    row["result"] = reason
                    continue
                aside = ""
                if rule["mode"] == "ai" and self.aside:
                    row["result"] = "Preparing dialogue"
                    try:
                        aside = await asyncio.wait_for(asyncio.to_thread(
                            self.aside, key[2], layers, rule["instruction"], key in BUILTINS, rule["text"]), 5)
                    except Exception as exc:
                        log.warning("MQTT commentary skipped (%s)", type(exc).__name__)
                while self.busy() and not skip():
                    await asyncio.sleep(.25)
                reason = skip()
                if reason:
                    row["result"] = reason
                    continue
                row["result"] = "Reacting"
                ok = await self.speak(key[2], line, aside, rule=rule, is_printer=key in BUILTINS)
                if ok is False:
                    row["result"] = "Unavailable"
                    continue
                row["result"] = {"silent": "Silent", "speak": "Spoken", "face": "Expression",
                                 "gesture": "Gesture", "ai": "AI dialogue" if aside else "Spoken fallback"}[rule["mode"]]
                self.fired[key] = time.time()
                await asyncio.to_thread(self.persist, key, "fired", self.fired[key])
            except Exception as exc:
                row["result"] = "Failed"
                log.warning("MQTT reaction failed (%s)", type(exc).__name__)
            finally:
                self.alerts.task_done()
