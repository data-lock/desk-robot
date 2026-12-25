import json
import unittest
from unittest.mock import patch, Mock

from brain import home_assistant as ha


@patch.dict("os.environ", HA_TOKEN="test", HA_WIFI_CLIENTS="sensor.clients",
            HA_PRINT_STATUS="sensor.printer", HA_URL="http://example.test")
class HomeReadings(unittest.TestCase):
    def test_questions_reach_conversation(self):
        for question in ("Ask Home Assistant which lights are on?", "How warm is the office?",
                         "Use Home Assistant to compare printer and room temperatures.",
                         "How many devices are on WiFi?", "What about upstairs?"):
            self.assertIsNone(ha.command(question))
        self.assertEqual(ha.command("Use my Home Assistant."), "")
        self.assertIsNone(ha.command("Please turn on the lights"))
        self.assertEqual(ha.command("Ask Home Assistant to pause music"), "pause music")

    @patch("brain.settings.load", return_value={"home_assistant": {"print_remaining": ""}})
    @patch.object(ha.http.client, "HTTPConnection")
    def test_mcp_query_and_filter(self, connection, settings):
        client = connection.return_value
        context = "Live Context:\n- names: Office\n  domain: sensor\n  state: '21'\n  attributes:\n    device_class: temperature\n- names: Door\n  domain: lock"
        content = {"text": json.dumps({"result": context})}
        data = json.dumps({"result": {"content": [content]}})
        client.getresponse.return_value = Mock(status=200, read=lambda: data)
        result = json.loads(ha.live_context({"terms": ["temperature"]})[0])
        self.assertEqual([d["names"] for d in result["exposed"]], ["Office"])
        method, path, body, headers = client.request.call_args.args
        self.assertEqual((method, path), ("POST", "/api/mcp/assist"))
        self.assertEqual(json.loads(body)["params"], {"name": "homeassistant__GetLiveContext", "arguments": {}})
        self.assertNotIn("Bearer", str(result))
        client.request.assert_called_once()

    @patch.object(ha.http.client, "HTTPConnection")
    def test_mcp_failure(self, connection):
        client = connection.return_value
        client.getresponse.return_value = Mock(status=401)
        self.assertIn("unavailable", ha.live_context({"terms": []})[0])
        client.request.assert_called_once()
        client.close.assert_called_once()

    @patch.object(ha, "_mcp", return_value="OK")
    @patch.object(ha, "_context", return_value=[{"names": "Office Ceiling", "domain": "light"}])
    def test_explicit_light_target(self, context, mcp):
        args = {"name": "Office Ceiling", "action": "set", "brightness": 50}
        ha.change_light(dict(args, brightness=101))
        ha.change_light(dict(args, name="Office"))
        mcp.assert_not_called()
        self.assertEqual(ha.change_light(args), ("OK", None))
        self.assertEqual(mcp.call_args.args[-2:], ("light__HassLightSet",
                         {"name": "Office Ceiling", "domain": ["light"], "brightness": 50}))
        for action in ("on", "off"):
            ha.change_light({"name": "Office Ceiling", "action": action})
            self.assertEqual(mcp.call_args.args[-2], "intent__HassTurn" + action.title())
            self.assertEqual(mcp.call_args.args[-1]["domain"], ["light"])
