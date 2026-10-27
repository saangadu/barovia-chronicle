import httpx
import pytest
from pydantic import BaseModel

from barovia_chronicle import llm as llm_mod
from barovia_chronicle.llm import OllamaLLM


class Out(BaseModel):
    answer: str


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass

    def json(self):
        return {"message": {"content": self.content}}


@pytest.fixture
def calls(monkeypatch):
    replies, sent = [], []

    def post(url, json, timeout):
        sent.append(json)
        return FakeResponse(replies.pop(0))

    monkeypatch.setattr(llm_mod.httpx, "post", post)
    return replies, sent


def test_generate_json_sends_schema_and_disables_thinking(calls):
    replies, sent = calls
    replies.append('{"answer": "Strahd"}')
    out = OllamaLLM("http://x", "qwen3:8b").generate_json("¿quién?", Out)
    assert out.answer == "Strahd"
    assert sent[0]["format"]["properties"]["answer"]["type"] == "string"
    assert sent[0]["think"] is False and sent[0]["options"]["num_ctx"] == 8192


def test_generate_json_retries_once_on_invalid_json(calls):
    replies, sent = calls
    replies.extend(["no es json", '{"answer": "Ireena"}'])
    assert OllamaLLM("http://x", "m").generate_json("p", Out).answer == "Ireena"
    assert len(sent) == 2


def test_generate_text_strips_think_blocks(calls):
    replies, _ = calls
    replies.append("<think>pensando...</think>\nHola Barovia")
    assert OllamaLLM("http://x", "m").generate_text("p") == "Hola Barovia"


def test_httpx_is_the_transport():
    assert llm_mod.httpx is httpx
