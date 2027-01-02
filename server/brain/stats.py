"""Local calendar-day aggregates. No utterances, audio or images are persisted."""
import asyncio
from collections import Counter
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
from queue import SimpleQueue
import re
import sqlite3
import time

from . import config, mqtt_stats, mqtt_reactions

DB = Path(__file__).resolve().parents[1] / "rocky-stats.sqlite3"
COUNTERS = ("words_heard", "words_spoken", "conversations", "wakeups", "awake_s", "asleep_s",
            "speaking_s", "presence_events", "presence_s", "camera_stalls", "disconnects",
            "frames", "input_tokens", "output_tokens", "cached_tokens", "estimated_usd")
snapshot = {}
events = None
pending_usage = SimpleQueue()


def words(text):
    return len(re.findall(r"\w+(?:['’-]\w+)*", text))


def save(path, rows):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS totals (period TEXT PRIMARY KEY, data TEXT NOT NULL)")
        db.executemany("INSERT OR REPLACE INTO totals VALUES (?, ?)", rows)


def summary(totals):
    result = {key: round(totals[key], 8 if key == "estimated_usd" else 1) for key in COUNTERS}
    for key in ("temperature_c", "response_s"):
        count = totals[key + "_count"]
        result["average_" + key] = round(totals[key + "_sum"] / count, 2) if count else None
    result["max_temperature_c"] = totals.get("max_temperature_c")
    moods = {k[5:]: v for k, v in totals.items() if k.startswith("mood_")}
    result["top_emotion"] = max(moods, key=moods.get) if moods else None
    return result


class Stats:
    def __init__(self):
        self.rows = {}
        self.started = self.previous = time.monotonic()
        self.connected_at = None
        self.health = {}
        self.frames = 0
        self.present = self.stalled = self.awake = False
        self.last_seen = 0

    def load(self, path):
        save(path, [])
        with closing(sqlite3.connect(path)) as db:
            for period, data in db.execute("SELECT period,data FROM totals WHERE period IN (?,?)",
                                           ("lifetime", date.today().isoformat())):
                self.rows[period] = Counter(json.loads(data))

    def periods(self):
        return [self.rows.setdefault(key, Counter()) for key in (date.today().isoformat(), "lifetime")]

    def add(self, **values):
        for row in self.periods():
            row.update(values)

    def temperature(self, value):
        for row in self.periods():
            row["max_temperature_c"] = max(value, row.get("max_temperature_c", value))
            row.update(temperature_c_count=1, temperature_c_sum=value)

    def connect(self, hello):
        self.connected_at = time.monotonic()
        self.health = {k: hello.get(k) for k in ("up_s", "rssi", "wifi_drops", "link_drops")
                       if type(hello.get(k)) is int}
        self.stalled = False

    def sample(self, eyes, state):
        global snapshot
        now = time.monotonic()
        elapsed = min(now - self.previous, 2)
        self.previous = now
        connected = state["robot"] and self.connected_at is not None
        age = time.time() - eyes.frame_at if eyes.frame_at else float("inf")
        stalled = connected and now - self.connected_at > 3 and age >= 3
        fresh = connected and age < 3
        people = (state["notices"] or {}).get("people", 0) if fresh else 0
        if people:
            self.last_seen = now
        awake = state["awake"]
        self.add(wakeups=int(awake and not self.awake), camera_stalls=int(stalled and not self.stalled),
                 presence_events=int(bool(people) and not self.present), presence_s=elapsed if people else 0,
                 frames=eyes.frames - self.frames, awake_s=elapsed if awake else 0,
                 asleep_s=0 if awake else elapsed)
        if awake:
            self.add(**{"mood_" + state["emotion"]: elapsed})
        self.present = bool(people) or (self.present and now - self.last_seen < 10)
        self.awake, self.stalled, self.frames = awake, stalled, eyes.frames
        today, lifetime = self.periods()
        uptime = self.health.get("up_s") if connected else None
        live = {k: state[k] for k in ("robot", "awake", "speaking", "thinking", "emotion", "listening")}
        live.update(activity=state.get("activity", "awake" if awake else "sleeping"),
                    animation=state.get("animation"),
                    people=people, camera_stalled=stalled, fps=eyes.fps() if fresh else 0,
                    temperature_c=eyes.temperature if connected else None, server_uptime_s=int(now - self.started),
                    robot_uptime_s=int(uptime + now - self.connected_at) if uptime is not None else None,
                    wifi_at_connect_dbm=self.health.get("rssi") if connected else None,
                    wifi_drops=self.health.get("wifi_drops") if connected else None,
                    link_drops=self.health.get("link_drops") if connected else None)
        snapshot = {"today": summary(today), "lifetime": summary(lifetime), "live": live,
                    "mqtt": mqtt_stats.status}

    def drain_usage(self):
        while not pending_usage.empty():
            self.add(**pending_usage.get())

    def checkpoint(self):
        return [(key, json.dumps(row)) for key, row in self.rows.items()]


stats = Stats()


def usage(response, model):
    usage = getattr(response, "usage", None)
    if not usage:
        return
    if hasattr(usage, "input_tokens"):
        details = getattr(usage, "input_tokens_details", None)
        inputs, outputs = usage.input_tokens, usage.output_tokens
    else:
        details = getattr(usage, "prompt_tokens_details", None)
        inputs, outputs = usage.prompt_tokens, usage.completion_tokens
    cached = getattr(details, "cached_tokens", 0) or 0
    values = dict(input_tokens=inputs, output_tokens=outputs, cached_tokens=cached)
    if model == "gpt-6-luna" and "api.openai.com" in config.LLM_BASE_URL:
        values["estimated_usd"] = ((inputs - cached) * 0.10 + cached * 0.01
                                   + outputs * 0.50) / 1_000_000
    # Model requests finish on worker threads. Only the event loop updates totals.
    pending_usage.put(values)


async def run(eyes, state, interaction_state, speak, busy, aside):
    global events
    stats.load(DB)
    consumer = None
    if os.getenv("MQTT_HOST"):
        try:
            consumer = mqtt_reactions.Consumer(DB, speak, busy, aside, lambda: (
                snapshot.get("live", {}).get("awake", False), bool(snapshot.get("live", {}).get("people"))))
        except (sqlite3.Error, ValueError) as exc:
            print(f"MQTT events unavailable ({type(exc).__name__})")
    events = consumer
    client = mqtt_stats.start(consumer.receive if consumer else None)
    tasks = []
    if client and consumer:
        tasks = [asyncio.create_task(consumer.consume()), asyncio.create_task(consumer.announce())]
    next_save = next_sample = 0
    share_text = mqtt_stats.share_text()
    try:
        while True:
            now = time.monotonic()
            connected = client and client.is_connected()
            if now >= next_sample:
                current = state()
                stats.drain_usage()
                stats.sample(eyes, current)
                next_sample = now + 1
                if connected:
                    mqtt_stats.publish(client, snapshot, share_text)
            elif connected:
                current = interaction_state()
            if connected:
                mqtt_stats.publish_live(client, current, eyes, share_text)
            if time.monotonic() >= next_save:
                try:
                    await asyncio.to_thread(save, DB, stats.checkpoint())
                    for period in list(stats.rows):
                        if period not in (date.today().isoformat(), "lifetime"):
                            del stats.rows[period]
                except sqlite3.Error as error:
                    print(f"Statistics save failed: {error}")
                next_save = time.monotonic() + 15
            await asyncio.sleep(min(0.2 if connected else 1, max(0, next_sample - time.monotonic())))
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        stats.drain_usage()
        save(DB, stats.checkpoint())
        if client:
            mqtt_stats.stop(client)
