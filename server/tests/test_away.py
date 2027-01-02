import unittest
from unittest.mock import patch

from brain import main, office


class AwayTests(unittest.IsolatedAsyncioTestCase):
    async def test_return_after_shutoff_uses_morning_once(self):
        timer = office.AwayTimer()
        empty = dict(face_checked=True, live=True, people=0)
        face = dict(empty, people=1)
        with (
            patch.dict(main.current_settings["home_assistant"], greetings=True, displays=True, office_lights="light.office"),
            patch.object(main, "_welcome_pending", False), patch.object(main, "robot_socket", object()),
            patch.object(main, "presence_blocked_until", 0), patch.object(main, "awake_until", 0),
            patch.object(main.sys, "platform", "win32"), patch.object(main, "wake_up") as wake,
            patch.object(main, "converse") as chat, patch.object(office, "lights") as lights,
            patch.object(office, "displays") as displays,
        ):
            await main.office_presence_tick(timer, 0, face, 0)
            for t in range(1, 902):
                await main.office_presence_tick(timer, t, empty, 5000)
            lights.assert_called_once_with(False, "light.office")
            displays.assert_called_once_with(False)
            await main.office_presence_tick(timer, 902, empty, 0)
            await main.office_presence_tick(timer, 903, dict(face, live=False), 1)
            chat.assert_not_awaited()
            for t in range(904, 910):
                await main.office_presence_tick(timer, t, face, 0)
            wake.assert_awaited_once()
            chat.assert_awaited_once()
            self.assertIn("Automatic welcome back", chat.await_args.args[0])
            self.assertNotIn("Good morning " + main.config.ROBOT_NAME, chat.await_args.args[0])
            lights.assert_called_with(True, "light.office")
            displays.assert_called_with(True)
            self.assertEqual((lights.call_count, displays.call_count), (2, 2))

    def test_absence(self):
        timer = office.AwayTimer()
        empty = dict(face_checked=True, people=0)
        events = []
        for t in range(4000):
            seen = dict(empty, people=int(t in (800, 3000)), face_checked=t != 1600)
            if timer.due(t, seen, t - 1700 if t >= 1700 else 5000):
                events.append(t)
        self.assertEqual(events, [2602, 3901])

    def test_camera_and_suspend_reset_countdown(self):
        for gap in (False, True):
            timer = office.AwayTimer()
            for t in range(1000):
                if gap and 500 <= t < 510:
                    continue
                self.assertFalse(timer.due(t, dict(face_checked=t != 500, people=0), 5000))

    async def test_devices(self):
        with patch.dict(main.current_settings["home_assistant"], displays=True, office_lights="light.office"), \
                patch.object(main.sys, "platform", "win32"), patch.object(office, "displays") as screens, \
                patch.object(office, "lights") as lights:
            self.assertEqual(await main.update_office(False), [])
            screens.assert_called_once_with(False)
            lights.assert_called_once_with(False, "light.office")
