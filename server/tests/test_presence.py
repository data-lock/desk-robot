import unittest
from unittest.mock import patch

from brain import main
from brain.perception import Perception


class PresenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_faces_wake_and_extend(self):
        vision = Perception(None)
        vision.ready = True
        vision._frame_at = 100
        vision._people.append((100, 1))
        with patch.object(main, "presence_blocked_until", 0), patch.object(main.config, "OFFICE_AWAY", False), \
                patch.object(main, "wake_up") as wake, patch.object(main, "send_to_robot"), \
                patch.object(main, "perception", vision), patch.object(main, "awake_until", 101), \
                patch.object(main.config, "AWAKE_SECONDS", 60), patch.object(main.config, "PERCEPTION", True), \
                patch.object(main.time, "time", return_value=100) as clock:
            await main._check_presence(100)
            self.assertEqual(main.awake_until, 160)
            clock.return_value = 110
            vision._frame_at = 110
            vision._people.append((110, 0))
            await main._check_presence(110)
            self.assertEqual(main.awake_until, 160)
            vision._people.append((110, 1))
            vision._frame_at = 100
            await main._check_presence(110)
            self.assertEqual(main.awake_until, 160)
            vision._frame_at = 110
            main.awake_until = 0
            await main._check_presence(110)
            self.assertEqual(main.awake_until, 170)
            wake.assert_awaited_once()
            main._request_sleep()
            await main._check_presence(110)
            self.assertEqual(main.awake_until, 0)
            vision._people.clear()
            vision._face_check_at = vision._frame_at = clock.return_value = 171
            await main._check_presence(171)
            self.assertEqual(main.presence_blocked_until, 0)
            with patch.object(main.config, "OFFICE_AWAY", True), patch.object(main.sys, "platform", "win32"), \
                    patch.object(main.office, "windows_idle_seconds", return_value=0.5):
                await main._check_presence(172)
                self.assertEqual(main.awake_until, 231.5)
