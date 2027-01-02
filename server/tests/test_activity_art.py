import asyncio
import base64
from io import BytesIO
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest
from PIL import Image

from brain import activity_art as art, main


def test_gallery_and_preview():
    clips = main.console_command("action_gallery", {})["clips"]
    assert {c["name"] for c in clips} == set(art.COUNTS)
    with (
        patch.object(main, "robot_socket", object()), patch.object(main, "robot_fw", "0.4.4"),
        patch.object(main, "awake_until", 0), patch.object(main, "_action_preview", ("", 0)),
        patch.object(main, "wake_up", new_callable=AsyncMock) as wake,
        patch.object(main, "send_to_robot", new_callable=AsyncMock) as send,
        patch.object(main.time, "time", return_value=100),
    ):
        for clip in clips:
            asyncio.run(main._console_command("action_preview", {"name": clip["name"]}))
            assert main.animation_name(101) == clip["name"]
            assert main.animation_name(108) == ""
        wake.assert_awaited_once()
        send.assert_awaited_once_with({"type": "emotion", "name": "happy"})
        with pytest.raises(ValueError):
            asyncio.run(main._console_command("action_preview", {"name": "missing"}))
        with patch.object(main, "drawing_until", 110), pytest.raises(ValueError):
            asyncio.run(main._console_command("action_preview", {"name": "robot"}))


def test_fireworks_only_for_selected_successes():
    with (
        patch.object(main, "robot_socket", object()), patch.object(main, "awake_until", 0),
        patch.object(main, "wake_up"), patch.object(main, "send_to_robot"),
        patch.object(main, "say", return_value=b"audio"), patch.object(main, "celebrate") as celebrate,
    ):
        for event in ("print_started", "print_failed", "print_canceled"):
            asyncio.run(main.announce_printer(event, "Notice", ""))
        celebrate.assert_not_awaited()
        asyncio.run(main.announce_printer("print_finished", "Complete", ""))
        celebrate.assert_awaited_once()
        rule = dict(mode="speak", face="happy", fireworks=False)
        asyncio.run(main.announce_printer("print_finished", "Complete", "", rule=rule))
        celebrate.assert_awaited_once()
        rule["fireworks"] = True
        asyncio.run(main.announce_printer("milestone", "Done", "", rule=rule, is_printer=False))
        assert celebrate.await_count == 2


def test_identical_oled_and_web_frames():
    for name, count in art.COUNTS.items():
        frames, png = art.clip(name)
        strip = np.asarray(Image.open(BytesIO(base64.b64decode(png))))
        assert strip.shape == (count * 64, 128)
        assert len(set(frames)) >= 8
        for i, frame in enumerate(frames):
            bits = np.unpackbits(np.frombuffer(base64.b64decode(frame), dtype=np.uint8), bitorder="little")
            assert np.array_equal(bits.reshape(64, 128), strip[i*64:(i+1)*64])


def test_animation_priority():
    with patch.object(main, "robot_socket", object()), patch.object(main, "awake_until", 100), \
         patch.object(main, "body") as body, patch.object(main, "dancer") as dancer:
        dancer.dancing = True
        dancer.routine = "robot"
        assert main.animation_name(10) == "robot"
        dancer.routine = "groove"
        assert main.animation_name(10) == "floss"
        dancer.dancing = False
        body.activity = "chilling"
        assert main.animation_name(10) == "chilling"
        body.activity = "relaxing"
        assert main.animation_name(10) == "hammock"
        body.activity = "drawing"
        assert main.animation_name(10) == "sketch"
        assert not main.animation_name(100)
        with patch.object(main, "drawing_until", 80):
            assert not main.animation_name(10)
        with patch.object(main, "speaking_now", return_value=True):
            assert not main.animation_name(10)
        with patch.object(main, "game", playing=True):
            assert not main.animation_name(10)


def test_oled_frame_expiry():
    async def run():
        with patch.object(main, "animation_name", return_value="robot"), patch.object(main, "_animation", None), \
             patch.object(main, "robot_fw", "0.4.4"), patch.object(main, "send_to_robot", new_callable=AsyncMock) as send:
            task = asyncio.create_task(main.animation_loop())
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            sent = send.await_args.args[0]
            assert sent["type"] == "drawing" and sent["ms"] == 250
            assert len(base64.b64decode(sent["xbm"])) == 1024
    asyncio.run(run())
