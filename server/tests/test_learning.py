import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from brain import capabilities, memory, settings, weather


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = patch.object(memory, "DB", Path(tmp.name) / "memory.db")
        db.start()
        self.addCleanup(db.stop)

    def test_correct_and_forget(self):
        args = dict(operation="save", topic="Favorite color", value="teal")
        memory.manage(args, "Remember my favorite color is teal")
        args["value"] = "amber"
        memory.manage(args, "That's wrong.")
        self.assertEqual(memory.recall("color"), [["favorite color", "teal"]])
        memory.manage(args, "It's amber", followup=True)
        self.assertEqual(memory.recall("color"), [["favorite color", "amber"]])
        args["operation"] = "forget"
        memory.manage(args, "Don't forget my favorite color")
        self.assertEqual(len(memory.edit()), 1)
        memory.manage(args, "Forget my favorite color")
        self.assertEqual(memory.edit(), [])

    def test_ordinary_requests_do_not_teach(self):
        for question in ("Do you remember my favorite color?", "What time is it?",
                         "Don't remember this", "Remember my password is xyz"):
            memory.manage(dict(operation="save", topic="color", value="yellow"), question)
        self.assertEqual(memory.recall("color"), [])

    def test_topic_validation(self):
        with self.assertRaises(ValueError):
            memory.edit("save", "", "abc")
        with self.assertRaises(ValueError):
            memory.edit("save", "test", "x" * 241)

    def test_search_only_advertised_tools(self):
        args = {"query": "rain"}
        self.assertIn("home_weather", capabilities.search(args, [weather.TOOL])[0])
        self.assertNotIn("home_weather", capabilities.search(args, [memory.TOOL])[0])

    @patch.dict("os.environ", HA_TOKEN="test", HA_URL="http://example.test")
    @patch("brain.weather.http.client.HTTPConnection")
    @patch("brain.weather.settings.load")
    def test_weather_scope(self, load, connection):
        load.return_value = {"home_assistant": {"weather": ""}}
        weather.read({"period": "current"})
        connection.assert_not_called()
        load.return_value["home_assistant"]["weather"] = "weather.test"
        client = connection.return_value
        response = Mock(status=200)
        client.getresponse.return_value = response
        response.read.side_effect = [json.dumps({"state": "sunny", "attributes": {}}),
            json.dumps({"service_response": {"weather.test": {"forecast": [{"temperature": 5}]}}})]
        result = weather.read({"period": "daily", "entity_id": "weather.other"})[0]
        self.assertEqual(json.loads(result)["daily"][0]["temperature"], 5)
        self.assertEqual(json.loads(client.request.call_args.args[2])["entity_id"], "weather.test")
        client.close.assert_called_once()

    def test_weather_setting(self):
        with self.assertRaises(ValueError):
            settings.clean_value("home_assistant", "weather", "light.test")

    def test_speech_corrections(self):
        memory.phrases("save", "Robin is my doctor", "Robin is my daughter")
        self.assertEqual(memory.correct_speech("And ROBIN is my doctor."), "And Robin is my daughter.")
        for text in ("Call my doctor", "Robin is my doctorate advisor", "Doctor", "My doctor is here"):
            self.assertEqual(memory.correct_speech(text), text)
        self.assertEqual(memory.edit(), [])
        memory.phrases("save", "Robin is my doctor", "My child")
        self.assertEqual(memory.correct_speech("Robin is my doctor"), "My child")
        memory.phrases("forget", "Robin is my doctor")
        self.assertEqual(memory.correct_speech("Robin is my doctor"), "Robin is my doctor")
        with self.assertRaises(ValueError):
            memory.phrases("save", "doctor", "daughter")
