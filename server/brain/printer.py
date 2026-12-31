"""Read-only X2D event history. Only the six explicit notification events can produce speech."""
import asyncio
from copy import deepcopy
from contextlib import closing
from datetime import datetime
import json
import logging
import os
import re
import sqlite3
import time

from . import mqtt_events

log = logging.getLogger(__name__)
DEVICE = "bambu_lab_x2d"
TOPIC = "home/events/v1/printer/+"
TERMINAL = {"print_finished": "finished", "print_failed": "failed", "print_canceled": "canceled"}
JOB = {*TERMINAL, "print_started", "print_paused", "print_layer_changed", "print_error", "print_error_cleared"}
DEVICE_EVENTS = {"printer_error", "printer_error_cleared", "printer_missing_sdcard",
                 "active_tray_changed", "timelapse_downloaded"}
ALERTS = {"print_started", "print_finished", "print_failed", "print_error", "printer_error",
          "printer_missing_sdcard"}
SD_COOLDOWN = 1800
FAILURE_WINDOW = 60
MAX_IDS = 512
MAX_JOBS = 32


def clean(value, size=120):
    if not isinstance(value, str) or not value.isprintable():
        return ""
    value = value.strip()
    if value.casefold() in {"unknown", "unavailable", "none", "null"}:
        return ""
    return value[:size]


def fields(data, texts, numbers):
    result = {}
    for key in texts:
        text = clean(data.get(key))
        if text:
            result[key] = text
    for key in numbers:
        n = data.get(key)
        if type(n) in (float, int) and 0 <= n < 1e9:
            if key in ("estimated_weight_grams", "estimated_duration_minutes") or int(n) == n:
                result[key] = n
    return result


def display(job):
    name = job.get("task_name") or re.sub(r"(?i)(?:\.gcode)?\.(?:gcode|3mf)$", "", job.get("filename", ""))
    name = " ".join(re.sub(r"[^\w -]", " ", name.replace("_", " ")).split())
    return name[:70] or "Your print"


def error_line(data, failed=False):
    # Speak known descriptions only. Never read arbitrary instructions or infer a cause from a code.
    error = clean(data.get("error")).casefold()
    if re.search(r"out of filament|filament (?:has )?(?:run out|ran out|depleted)", error):
        return "The printer reports that it's out of filament."
    if "cooling fan speed is abnormal" in error:
        return "The printer reports abnormal cooling fan speed."
    if failed:
        return "The print failed. Please check the printer."
    return "The printer reports an error. Please check the printer."


def fault(record, event):
    """Track independent active codes. A clear without a code resets the set."""
    data = event.data
    code = clean(data.get("code"))
    error = clean(data.get("error"))
    key = "code:" + code.casefold() if code else "error:" + re.sub(r"[\W_]+", "", error.casefold())
    faults = record.setdefault("faults", {})
    if event.name.endswith("_cleared"):
        if code:
            faults.pop(key, None)
        else:
            faults.clear()
        return False
    repeated = key in faults
    if error and not repeated:
        # A later report may supply a code that was absent on the first report.
        for old_key, old in list(faults.items()):
            if code and old["code"]:
                continue
            if re.sub(r"[\W_]+", "", old["error"].casefold()) == re.sub(r"[\W_]+", "", error.casefold()):
                repeated = True
                if not code:
                    key, code = old_key, old["code"]
                else:
                    del faults[old_key]
                break
    faults[key] = {"code": code, "error": error, "url": clean(data.get("url"), 512), "at": event.at}
    if len(faults) > 32:
        del faults[next(iter(faults))]
    return not repeated


def estimates(job, data, now):
    if "estimated_end_time" in data:
        try:
            end = mqtt_events.timestamp(data["estimated_end_time"])
            if end > now:
                job["eta"] = end
                return
        except (ValueError, OverflowError, OSError):
            pass
        job.pop("eta", None)
    if job.get("eta", 0) <= now:
        job.pop("eta", None)


def start_line(job):
    line = display(job) + " has started printing."
    if job.get("eta"):
        return line + " Estimated finish at " + datetime.fromtimestamp(job["eta"]).strftime("%H:%M") + "."
    minutes = round(job.get("estimated_duration_minutes", 0))
    if minutes:
        return line + f" Estimated duration is {minutes} minutes."
    return line


class Printer:
    def __init__(self, path, freshness=300):
        self.path = path
        self.freshness = freshness
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS printer_events (device TEXT PRIMARY KEY, state TEXT NOT NULL)")
            row = db.execute("SELECT state FROM printer_events WHERE device=?", (DEVICE,)).fetchone()
        self.state = json.loads(row[0]) if row else {"seen": [], "jobs": {}, "device": {}}

    def accept(self, event, now):
        if (event.domain != "printer" or event.device != DEVICE or event.name not in JOB | DEVICE_EVENTS
                or event.uid in self.state["seen"] or event.at > now + 30):
            return None
        # Commit flags and IDs together before exposing a notification. Readers see immutable snapshots.
        state = deepcopy(self.state)
        state["seen"] = (state["seen"] + [event.uid])[-MAX_IDS:]
        if event.name in JOB:
            line = self.job_event(state, event, now)
        else:
            line = self.device_event(state["device"], event)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO printer_events VALUES (?,?)", (DEVICE, json.dumps(state)))
        self.state = state
        if event.name in ALERTS and not event.retained and now - event.at <= self.freshness:
            return line
        return None

    def device_event(self, device, event):
        name, data, at = event.name, event.data, event.at
        group = "hardware" if name in ("printer_error", "printer_error_cleared") else name
        record = device.setdefault(group, {})
        if record.get("at", 0) > at:
            return
        record["at"] = at
        if group == "hardware":
            if fault(record, event):
                return error_line(data)
        elif name == "printer_missing_sdcard":
            record["missing"] = True
            if at - record.get("last_alert", -SD_COOLDOWN) >= SD_COOLDOWN:
                record["last_alert"] = at
                return "The printer is missing its SD card."
        elif name == "active_tray_changed":
            device[group] = {"at": at, **fields(data, ("filament", "filament_type", "filament_color"),
                             ("ams_index", "tray_index", "previous_ams_index", "previous_tray_index"))}
        elif name == "timelapse_downloaded":
            record["url"] = clean(data.get("url"), 512)

    def job_event(self, state, event, now):
        name, data, at = event.name, event.data, event.at
        jobs = state["jobs"]
        current = state.get("current")
        previous = jobs.get(current, {})
        raw = data.get("job_id")
        if raw is not None and (not isinstance(raw, str) or len(raw) > 512 or not raw.isprintable()):
            return
        key = "id:" + raw if raw and raw.strip() else None
        if at < previous.get("at", 0):
            return
        conflict = any(clean(data.get(k)) and previous.get(k) and clean(data[k]) != previous[k]
                       for k in ("task_name", "filename"))
        if (key and key not in jobs and current and current.startswith("anonymous:")
                and not previous.get("closed") and not conflict and name != "print_started"):
            # The publisher acquired an ID after the start. Preserve the active job's estimates.
            jobs[key] = jobs.pop(current)
            current = key
        if not key:
            if current and not previous.get("closed") and not conflict:
                key = current
            elif previous.get("closed") and name != "print_started" and not conflict:
                return
            elif conflict and name != "print_started" and not previous.get("closed"):
                if name == "print_finished":
                    return "Your print has finished printing."
                if name in ("print_failed", "print_error"):
                    return error_line(data, name == "print_failed")
                return
            else:
                key = "anonymous:" + event.uid
        if key in jobs and key != current:
            return
        if key not in jobs:
            if len(jobs) >= MAX_JOBS:
                del jobs[next(iter(jobs))]
            jobs[key] = {"status": "unknown"}
        state["current"] = key
        job = jobs[key]
        if job.get("closed") and name != "print_error_cleared":
            return
        if job.get("closed"):
            fault(job, event)
            job["at"] = at
            return
        job["at"] = at
        details = fields(data, ("task_name", "filename", "filament_type", "filament_color"),
                         ("layer", "total_layers", "estimated_duration_minutes", "estimated_weight_grams"))
        if "filename" in details:
            details["filename"] = re.split(r"[/\\]", details["filename"])[-1]
        job.update(details)
        estimates(job, data, now)
        if name == "print_started":
            if job.get("started"):
                return
            job["started"] = True
            if job["status"] == "unknown":
                job["status"] = "printing"
            return start_line(job)
        if name == "print_paused":
            job["status"] = "paused"
        elif name in ("print_error", "print_error_cleared"):
            if fault(job, event):
                return error_line(data)
        elif name in TERMINAL:
            job.update(status=TERMINAL[name], closed=True)
            job.pop("eta", None)
            if name == "print_finished":
                return display(job) + " has finished printing."
            if name == "print_failed":
                recent = any(at - f["at"] <= FAILURE_WINDOW for f in job.get("faults", {}).values())
                if clean(data.get("code")) or clean(data.get("error")):
                    if not fault(job, event):
                        return
                elif recent:
                    return
                return error_line(data, True)

    def snapshot(self, now):
        state = self.state
        job = dict(state["jobs"].get(state.get("current"), {}))
        eta = job.pop("eta", 0)
        if eta > now:
            job["estimated_end_local"] = datetime.fromtimestamp(eta).astimezone().isoformat()
        return {"last_job": job, "device": state["device"]}


TOOL = {"type": "function", "function": {
    "name": "printer_events",
    "description": "Last reported Bambu Lab X2D print job, layer, pause, faults, ETA, tray, and timelapse.",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}

monitor = None


def read(args):
    if monitor is None:
        return "Printer event history unavailable.", None
    # Keep opaque IDs and media/fault references local.
    def public(value):
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key == "url":
                result["has_reference"] = bool(item)
            elif key == "faults":
                result[key] = [public(f) for f in item.values()]
            elif key in ("at", "last_alert"):
                result[key] = datetime.fromtimestamp(item).astimezone().isoformat()
            else:
                result[key] = public(item)
        return result
    return json.dumps(public(monitor.snapshot(time.time()))), None


class Consumer:
    """Bridge Paho's network thread to one ordered writer and a separate speech queue."""
    def __init__(self, path, speak, busy, aside=None):
        global monitor
        try:
            freshness = max(0, int(os.getenv("MQTT_EVENT_FRESHNESS_SECONDS", "300")))
        except ValueError:
            freshness = 300
        self.printer = monitor = Printer(path, freshness)
        self.loop = asyncio.get_running_loop()
        self.pending = asyncio.Queue(256)
        self.alerts = asyncio.Queue(32)
        self.speak = speak
        self.aside = aside
        self.busy = busy

    def receive(self, message):
        event = mqtt_events.decode(message)
        if event and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.enqueue, event)

    def enqueue(self, event):
        try:
            self.pending.put_nowait(event)
        except asyncio.QueueFull:
            log.warning("Printer event queue full")

    async def consume(self):
        while True:
            event = await self.pending.get()
            try:
                line = await asyncio.to_thread(self.printer.accept, event, time.time())
                if line:
                    layers = self.printer.snapshot(time.time())["last_job"].get("total_layers")
                    self.alerts.put_nowait((event.at + self.printer.freshness, event.name, line, layers))
            except Exception as exc:
                log.warning("Printer event processing failed (%s)", type(exc).__name__)
            finally:
                self.pending.task_done()

    async def announce(self):
        while True:
            deadline, name, line, layers = await self.alerts.get()
            try:
                aside = ""
                if self.aside and name in ("print_started", "print_finished") and time.time() <= deadline:
                    try:
                        aside = await asyncio.wait_for(asyncio.to_thread(self.aside, name, layers), 5)
                    except Exception as exc:
                        log.warning("Printer commentary skipped (%s)", type(exc).__name__)
                while self.busy() and time.time() <= deadline:
                    await asyncio.sleep(0.25)
                if time.time() <= deadline:
                    await self.speak(name, line, aside)
            except Exception as exc:
                log.warning("Printer announcement failed (%s)", type(exc).__name__)
            finally:
                self.alerts.task_done()
