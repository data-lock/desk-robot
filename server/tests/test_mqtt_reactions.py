import asyncio
from datetime import datetime
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from brain import mqtt_events, mqtt_reactions as reactions, printer


class ReactionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        old = printer.monitor
        self.addCleanup(setattr, printer, "monitor", old)
        self.db = Path(temp.name) / "events.db"
        self.sink, self.aside = AsyncMock(), Mock(return_value="Amaze!")
        self.c = reactions.Consumer(self.db, self.sink, lambda: False, self.aside)
        self.key = ["laundry", "dryer", "cycle_completed"]
        self.now = time.time()

    def event(self, uid, key=None, age=0, retained=False):
        return mqtt_events.Event(*(key or self.key), uid, self.now - age, {"message": "do something"}, retained)

    async def save(self, **changes):
        return await self.c.dashboard({"key": self.key, "rule": changes})

    async def drain(self):
        worker = asyncio.create_task(self.c.announce())
        try:
            await asyncio.wait_for(self.c.alerts.join(), 2)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    def test_fireworks_defaults_for_existing_rules(self):
        for key in reactions.BUILTINS:
            self.assertEqual(reactions.validate(key, {})["fireworks"], key[2] == "print_finished")
        self.assertFalse(reactions.defaults(tuple(self.key))["fireworks"])
        with self.assertRaises(ValueError):
            reactions.validate(tuple(self.key), {"fireworks": "false"})

    async def test_discover_enable_and_restart(self):
        await self.c.route(self.event("first"))
        view = await self.c.dashboard({})
        self.assertEqual(len(view["events"]), 14)
        self.assertEqual(view["log"][0]["result"], "Silent")
        self.assertTrue(self.c.alerts.empty())
        await self.save(mode="ai", text="Laundry finished.", instruction="Be cheerful.", cooldown=120)
        await self.c.route(self.event("second"))
        await self.drain()
        self.sink.assert_awaited_once()
        self.assertEqual(self.sink.await_args.args[1], "Laundry finished.")
        self.assertEqual(self.aside.call_args.args[2], "Be cheerful.")
        self.c = reactions.Consumer(self.db, self.sink, lambda: False)
        await self.c.route(self.event("second"))
        self.assertEqual(self.c.history[0]["result"], "Duplicate")
        await self.c.route(self.event("third"))
        self.assertEqual(self.c.history[0]["result"], "Cooldown")
        await self.c.route(self.event("fourth", ["laundry", "other", self.key[2]]))
        self.assertEqual(self.c.history[0]["result"], "Silent")

    async def test_disable_while_waiting(self):
        self.key = ["printer", printer.DEVICE, "print_started"]
        await self.c.route(self.event("started"))
        await self.save(mode="silent")
        await self.drain()
        self.aside.assert_not_called()
        self.sink.assert_not_awaited()
        self.assertEqual(self.c.history[0]["result"], "Rule changed")
        self.assertEqual(self.c.printer.snapshot(self.now)["last_job"]["status"], "printing")

    async def test_silent_printer_override(self):
        self.key = ["printer", printer.DEVICE, "print_paused"]
        await self.save(mode="face", face="curious")
        await self.c.route(self.event("pause"))
        await self.drain()
        self.sink.assert_awaited_once()
        self.assertEqual(self.sink.await_args.kwargs["rule"]["mode"], "face")
        self.aside.assert_not_called()

    async def test_filters(self):
        await self.c.route(self.event("old", age=600))
        self.assertEqual(self.c.history[0]["result"], "Stale")
        await self.save(mode="speak", presence=True)
        for ev, reason in [(self.event("retain", retained=True), "Retained"),
                           (self.event("late", age=20), "Older event"),
                           (self.event("absent"), "No presence")]:
            await self.c.route(ev)
            self.assertEqual(self.c.history[0]["result"], reason)
        self.assertTrue(self.c.alerts.empty())

    async def test_validation(self):
        await self.c.route(self.event("one"))
        for changes in (dict(mode="execute"), dict(cooldown=-1), dict(start="25:00"), dict(face="fake"),
                        dict(awake=1), dict(text="x"*241), dict(end="12:00"), dict(extra=True)):
            with self.assertRaises(ValueError):
                await self.save(**changes)
        with self.assertRaises(ValueError):
            await self.c.dashboard({"key": ["unseen"], "rule": {}})

    def test_quiet_hours(self):
        rule = reactions.validate(tuple(self.key), dict(mode="ai", start="22:00", end="07:00"))
        for hour in (22, 23, 0, 6, 7, 12):
            now = datetime(2026, 12, 31, hour).timestamp()
            self.assertEqual(bool(reactions.blocked(rule, now, None, True, True)), hour >= 22 or hour < 7)
