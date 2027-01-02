import unittest
from unittest.mock import patch

from brain import main, office


class GreetingTests(unittest.IsolatedAsyncioTestCase):
    def test_variety_and_local_time(self):
        writer = office.GreetingWriter()
        with patch.object(office.time, "localtime") as clock:
            clock.return_value.tm_hour = 19
            for period in ("morning", "night"):
                prompts = [writer.prompt(period, "", "Andrew") for _ in range(6)]
                self.assertEqual(len(set(prompts[:5])), 5)
                self.assertNotEqual(prompts[4], prompts[5])
                self.assertIn("evening", prompts[0])
            writer.remember("hi", "Crew reunited!")
            self.assertIn("Crew reunited!", writer.prompt("morning", "", "Andrew"))
            self.assertNotIn("Crew reunited!", writer.prompt("night", "Goodnight", "Andrew"))

    def test_only_standalone_phrases(self):
        for text in ("hi Rocky, what's next?", "say bye Rocky", "say good night", "hey Rocky",
                     "goodbye everyone", "bye", "good morning", "Rocky, say goodbye", "what is bedtime Rocky?"):
            self.assertIsNone(office.greeting(text))

    async def test_chat_and_office_actions(self):
        for text, arriving in (("Hi, Rocky!", True), ("Good morning Rocky", True),
                               ("Bye Rocky.", False), ("Goodnight Rocky", False), ("Bedtime, Rocky!", False),
                               ("Rocky, bed time", False),
                               ("Good night, Rocky", False), ("Goodnight!", False),
                               ("Good night.", False), ("Goodbye", False), ("Good-bye!", False),
                               ("Goodbye, Rocky!", False), ("Hey Rocky, good night", False),
                               ("Rocky, goodbye", False)):
            for enabled in (True, False):
                with self.subTest(text=text, enabled=enabled), \
                     patch.dict(main.current_settings["home_assistant"], greetings=enabled, displays=True, office_lights="light.office"), \
                     patch.object(main.sys, "platform", "win32"), patch.object(main, "awake_until", 0), patch.object(main, "tracker", None), \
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
                    if enabled:
                        lights.assert_called_once_with(arriving, "light.office")
                        displays.assert_called_once_with(arriving)
                    else:
                        lights.assert_not_called()
                        displays.assert_not_called()
