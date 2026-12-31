import json
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

import openai

from brain import news, thinking


def test_roundup_reports_missing_sources():
    with patch.object(news, "headlines", side_effect=lambda n: [] if n == "BBC" else [{"title": n}]):
        data = json.loads(news.read({})[0])
    assert list(data["headlines"]) == ["CBC", "BBC", "SVT"]
    assert data["unavailable"] == ["BBC"]


def test_topic_fallback_and_invalid_source():
    with patch.object(news, "search", return_value=None) as search, patch.object(news, "headlines", return_value=[]) as feeds:
        data = json.loads(news.read({"sources": ["SVT"], "topic": "rail"})[0])
        assert "warning" in data
        search.assert_called_once_with(["SVT"], "rail")
        feeds.assert_called_once_with("SVT")
        assert "Unknown" in news.read({"sources": ["example.org"]})[0]


def test_search_rejects_unrelated_citations():
    citation = Obj(type="url_citation", url="https://fakebbc.com/story")
    message = Obj(content=[Obj(annotations=[citation])])
    with patch.dict(news.os.environ, OPENAI_API_KEY="test"), patch.object(openai, "OpenAI") as client:
        create = client.return_value.__enter__.return_value.responses.create
        create.return_value = Obj(output=[message], output_text="news", status="completed")
        assert news.search(["BBC"], "rail") is None
        assert create.call_args.kwargs["tools"][0]["filters"]["allowed_domains"] == ["bbc.com", "bbc.co.uk"]
        citation.url = "https://www.bbc.com/story"
        assert news.search(["BBC"], "rail")["report"] == "news"


def test_external_results_end_tool_access():
    def stream(content, names):
        calls = [Obj(index=i, id=str(i), function=Obj(name=name, arguments="{}")) for i, name in enumerate(names)]
        delta = Obj(tool_calls=calls, content=content)
        result = Mock()
        result.__iter__ = Mock(return_value=iter([Obj(choices=[Obj(delta=delta)])]))
        return result

    dance = Mock()
    brain = thinking.RobotBrain(actions={"dance": dance})
    with patch.object(news, "read", return_value=("external data", None)), patch.object(thinking.memory, "recall", return_value=[]), patch.object(brain.client.chat.completions, "create", side_effect=[
        stream("", ["check_news", "dance"]), stream("[neutral] News summary.", [])
    ]) as create:
        list(brain.reply("Check the news", allow_home=True))
    dance.assert_not_called()
    assert create.call_count == 2
    assert create.call_args.kwargs["tools"] is openai.NOT_GIVEN
    assert "external data" not in str(brain.history)
