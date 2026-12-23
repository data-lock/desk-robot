import os
import unittest
from unittest.mock import patch

from brain import main, office


class GreetingTests(unittest.IsolatedAsyncioTestCase):
    def test_only_standalone_phrases(self):
        for text in ("hi Rocky, what's next?", "say bye Rocky", "good night", "hey Rocky"):
            self.assertIsNone(office.greeting(text))

    async def test_chat_and_office_actions(self):
        for text, arriving in (("Hi, Rocky!", True), ("Good morning Rocky", True),
                               ("Bye Rocky.", False), ("Goodnight Rocky", False),
                               ("Good night, Rocky", False)):
            for enabled in (True, False):
                with self.subTest(text=text, enabled=enabled), \
                     patch.dict(os.environ, HA_OFFICE_LIGHTS="light.office" if enabled else ""), \
                     patch.object(main, "awake_until", 0), patch.object(main, "tracker", None), \
                     patch.object(main, "telemetry"), patch.object(main, "eyes"), \
                     patch.object(main, "home_followups"), patch.object(main, "converse") as chat, \
                     patch.object(main, "wake_up") as wake, patch.object(main, "fall_asleep") as sleep, \
                     patch.object(office, "lights") as lights, patch.object(office, "displays") as displays:
                    await main._handle_heard((text, 1, 2, 3))
                    chat.assert_awaited_once()
                    self.assertIn(text, chat.await_args.args[0])
                    self.assertEqual(wake.await_count, int(arriving))
                    self.assertEqual(sleep.await_count, int(not arriving))
                    self.assertEqual(main.awake_until > 0, arriving)
                    for device in (lights, displays):
                        if enabled:
                            device.assert_called_once_with(arriving)
                        else:
                            device.assert_not_called()
