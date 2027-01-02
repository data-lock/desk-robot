import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from brain import config, main
from brain.body import Body


@patch.object(config, "BODY_LANGUAGE", True)
class IdleTests(unittest.IsolatedAsyncioTestCase):
    async def test_routines_return_to_rest(self):
        for name in ("chilling", "relaxing", "looking around", "dancing"):
            sent = []
            body = Body(AsyncMock(side_effect=sent.append))
            with patch("asyncio.sleep", new_callable=AsyncMock):
                await body._idle_move(name)
            self.assertEqual(sent[0]["type"], "emotion")
            for axis in ("pan", "tilt"):
                positions = [m["deg"] for m in sent if m["type"] == axis]
                if positions:
                    self.assertEqual(positions[-1], 0)
            self.assertTrue(any(m["type"] == "tilt" for m in sent))

    async def test_dance_yields_and_respects_cooldown(self):
        body = Body(AsyncMock())
        body._next_dance = 0
        body.idle(True)
        await asyncio.sleep(0)
        with patch.object(main, "body", body), patch.object(main, "awake_until", 100):
            self.assertEqual(main.activity_name(90), "dancing")
            with patch.object(main, "thinking", True):
                self.assertEqual(main.activity_name(90), "thinking")
        body.idle(False)
        await asyncio.sleep(0)
        self.assertIsNone(body._sent)
        body.idle(True)
        self.assertFalse(body.activity)

    async def test_head_owned_elsewhere(self):
        body = Body(AsyncMock())
        body.allowed = lambda: False
        body.idle(True)
        self.assertFalse(body.activity)
        body.send.assert_not_called()
