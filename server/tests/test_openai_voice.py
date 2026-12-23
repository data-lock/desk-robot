import base64
import json
import threading
import unittest
from unittest.mock import patch

from brain import mouth, openai_voice, settings


class VoiceTests(unittest.TestCase):
    def test_roundtrip(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder, patch.object(settings, "PATH", Path(folder) / "settings.json"):
            settings.update({"rocky": {"speech_voice": "marin"}})
            settings.PATH.write_text('{"rocky": {"volume": 0.5}}')
            self.assertEqual(settings.load()["rocky"]["speech_voice"], "marin")
            with self.assertRaises(ValueError):
                settings.update({"rocky": {"speech_voice": "invalid"}})
            self.assertEqual(settings.load()["rocky"]["speech_voice"], "marin")

    @patch.dict("os.environ", OPENAI_API_KEY="test")
    @patch.object(openai_voice, "connect")
    def test_odd_chunks_and_verbatim(self, connect):
        socket = connect.return_value.__enter__.return_value
        chunks = [b"\0" * 1001, b"\0" * 46999]
        events = [{"type": "response.output_audio.delta", "delta": base64.b64encode(c).decode()} for c in chunks]
        events.extend([{"type": "response.output_audio_transcript.done", "transcript": "Twenty two minutes."},
                       {"type": "response.done", "response": {"status": "completed"}}])
        socket.recv.side_effect = [json.dumps(e) for e in events * 2]
        self.assertEqual(len(openai_voice.synthesize("22 minutes", "cedar")), 32000)
        with self.assertRaises(ValueError):
            openai_voice.synthesize("23 minutes", "cedar")

    @patch.object(mouth, "retry_at", 0)
    @patch.object(mouth, "voice_error", "")
    @patch.object(mouth, "_synthesize_builtin", return_value=b"\0" * 32000)
    @patch.object(openai_voice, "synthesize", side_effect=TimeoutError)
    def test_preview_cancel_and_fallback(self, remote, local):
        with self.assertRaises(ValueError):
            list(mouth.stream("Preview", voice="cedar", preview=True))
        cancel = threading.Event()
        cancel.set()
        self.assertFalse(list(mouth.stream("Stop", voice="cedar", cancel=cancel)))
        local.assert_not_called()
        self.assertTrue(list(mouth.stream("Speak", voice="cedar")))
        local.assert_called_once()
        self.assertEqual(remote.call_count, 2)

    @patch.object(mouth, "retry_at", 0)
    @patch.object(openai_voice, "connection")
    @patch.object(mouth, "stream", return_value=())
    def test_connection_ready_before_first_sentence_and_shared(self, stream, connection):
        import asyncio
        import time
        from brain import main
        with asyncio.Runner() as runner:
            reply = main.SpokenReply(runner.get_loop(), main.Timeline(time.time()))
            reply.voice = "cedar"
            def ready(*args):
                reply.sentences.put("Hello.")
                reply.sentences.put("Welcome back.")
                reply.sentences.put(None)
                return socket
            original_get = reply.sentences.get
            socket = object()
            connection.return_value.__enter__.side_effect = ready
            with patch.object(reply, "track"), patch.object(reply.sentences, "get", wraps=lambda: original_get(timeout=1)):
                reply._voice()
            connection.assert_called_once()
            self.assertEqual([call.kwargs["socket"] for call in stream.call_args_list], [socket, socket])
            connection.return_value.__exit__.assert_called_once()
