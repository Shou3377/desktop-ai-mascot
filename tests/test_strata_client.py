import json

import pytest
import requests

from core.llm import (
    ChatTurn, LLMAPIError, LLMConfigError, LLMNetworkError, LLMRateLimitError, LLMTimeoutError,
)
from core.strata_client import StrataClient, to_json_schema


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, raw=None):
        self.status_code = status
        self._body = body
        self._raw = raw
        self.headers = headers or {}

    def json(self):
        if self._raw is not None:
            return json.loads(self._raw)
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(text, reasoning="考え中…"):
    return FakeResponse(body={"choices": [{"index": 0, "finish_reason": "stop", "message": {
        "role": "assistant", "content": text, "reasoning_content": reasoning}}]})


def models(*entries):
    return FakeResponse(body={"object": "list", "data": list(entries)})


def make(persona, responses, model="local-model", **kw):
    session = FakeSession(responses)
    sleeps = []
    client = StrataClient(persona, model=model, session=session, sleep=sleeps.append, **kw)
    return client, session, sleeps


def test_success_and_payload(persona):
    client, session, _ = make(persona, [ok('{"message": "こんにちは", "expression": "happy"}')])
    r = client.generate([ChatTurn("user", "前"), ChatTurn("model", "後")], "やあ")
    assert r.message == "こんにちは" and r.expression == "happy"

    method, url, kw = session.calls[0]
    assert method == "POST" and url == "http://127.0.0.1:8080/v1/chat/completions"
    assert "Authorization" not in kw["headers"]  # キー未設定なら送らない
    body = kw["json"]
    assert body["model"] == "local-model" and body["stream"] is False
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]
    assert body["messages"][-1]["content"] == "やあ"
    assert persona.system_prompt in body["messages"][0]["content"]
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["name"]
    schema = fmt["json_schema"]["schema"]
    assert schema["type"] == "object"
    assert schema["properties"]["expression"] == {"type": "string", "enum": list(persona.expressions)}
    assert "temperature" not in body


def test_reasoning_is_not_used_as_message(persona):
    client, _, _ = make(persona, [ok('{"message": "うん", "expression": "normal"}', reasoning="秘密の考え")])
    assert client.generate([], "hi").message == "うん"


def test_api_key_header(persona):
    client, session, _ = make(persona, [ok('{"message": "x", "expression": "normal"}')], api_key="sk-local")
    client.generate([], "hi")
    assert session.calls[0][2]["headers"]["Authorization"] == "Bearer sk-local"


def test_custom_base_url(persona):
    client, session, _ = make(persona, [ok('{"message": "x", "expression": "normal"}')],
                              base_url="http://127.0.0.1:9000/v1/")
    client.generate([], "hi")
    assert session.calls[0][1] == "http://127.0.0.1:9000/v1/chat/completions"


def test_model_is_detected_once(persona):
    client, session, _ = make(persona, [
        models({"id": "other", "status": {"value": "unloaded"}}, {"id": "loaded-one", "status": {"value": "loaded"}}),
        ok('{"message": "a", "expression": "normal"}'),
        ok('{"message": "b", "expression": "normal"}'),
    ], model="")
    client.generate([], "1")
    client.generate([], "2")
    assert [(c[0], c[1].rsplit("/", 1)[-1]) for c in session.calls] == [
        ("GET", "models"), ("POST", "completions"), ("POST", "completions")]
    assert session.calls[1][2]["json"]["model"] == "loaded-one"


def test_no_models(persona):
    client, _, _ = make(persona, [models()], model="")
    with pytest.raises(LLMConfigError, match="モデル"):
        client.generate([], "hi")


def test_engine_not_running(persona):
    client, _, _ = make(persona, [requests.ConnectionError()])
    with pytest.raises(LLMNetworkError, match="Sync-Strata"):
        client.generate([], "hi")


def test_timeout(persona):
    client, _, _ = make(persona, [requests.Timeout()])
    with pytest.raises(LLMTimeoutError):
        client.generate([], "hi")


def test_structured_failure_falls_back_to_plain_text(persona):
    failed = FakeResponse(502, body={"error": {"type": "structured_output_failed", "code": "structured_output_failed",
                                               "message": "model did not return valid JSON"}})
    client, session, _ = make(persona, [failed, ok("JSON じゃない返事")])
    r = client.generate([], "hi")
    assert r.message == "JSON じゃない返事" and r.expression == persona.default_expression
    assert "response_format" in session.calls[0][2]["json"]
    assert "response_format" not in session.calls[1][2]["json"]


def test_invalid_json_from_model_recovers(persona):
    client, _, _ = make(persona, [ok("ただの文章")])
    r = client.generate([], "hi")
    assert r.message == "ただの文章" and r.expression == "normal"


def test_busy_retries_then_succeeds(persona):
    client, _, sleeps = make(persona, [
        FakeResponse(503, headers={"Retry-After": "1"}),
        ok('{"message": "ok", "expression": "normal"}'),
    ])
    assert client.generate([], "hi").message == "ok"
    assert sleeps == [1.0]


def test_rate_limit_exhausted(persona):
    client, session, sleeps = make(persona, [FakeResponse(429)] * 3, max_retries=2)
    with pytest.raises(LLMRateLimitError):
        client.generate([], "hi")
    assert len(session.calls) == 3 and sleeps == [2.0, 4.0]


@pytest.mark.parametrize("status,exc", [(401, LLMConfigError), (403, LLMConfigError), (404, LLMConfigError),
                                        (503, LLMAPIError), (500, LLMAPIError)])
def test_http_errors(persona, status, exc):
    client, _, _ = make(persona, [FakeResponse(status, body={"error": {"message": "boom"}})], max_retries=0)
    with pytest.raises(exc):
        client.generate([], "hi")


def test_empty_and_broken_body(persona):
    client, _, _ = make(persona, [FakeResponse(body={"choices": []})])
    with pytest.raises(LLMAPIError):
        client.generate([], "hi")
    client, _, _ = make(persona, [ok("")])
    with pytest.raises(LLMAPIError):
        client.generate([], "hi")
    client, _, _ = make(persona, [FakeResponse(raw="<html>")])
    with pytest.raises(LLMAPIError):
        client.generate([], "hi")


def test_generate_trivia(persona):
    client, session, _ = make(persona, [ok('{"message": "雑学だよ", "expression": "happy", "topic": "宇宙"}')])
    r = client.generate_trivia(["カエル", "富士山"])
    assert r.message == "雑学だよ" and r.topic == "宇宙"
    body = session.calls[0][2]["json"]
    assert "カエル" in body["messages"][-1]["content"]
    assert "topic" in body["response_format"]["json_schema"]["schema"]["required"]
    assert body["temperature"] == 1.2


def test_lookup_schema(persona):
    client, session, _ = make(persona, [ok('{"message": "調べるね", "expression": "normal",'
                                           ' "lookup": {"source": "hackernews_top"}}')])
    r = client.generate([], "HNで話題のは？", allow_lookup=True)
    assert r.lookup is not None and r.lookup.source == "hackernews_top"
    lookup = session.calls[0][2]["json"]["response_format"]["json_schema"]["schema"]["properties"]["lookup"]
    assert lookup["type"] == "object" and lookup["properties"]["source"]["type"] == "string"


def test_to_json_schema_keeps_property_named_type():
    src = {"type": "OBJECT", "properties": {"type": {"type": "STRING", "enum": ["A"]}}, "required": ["type"]}
    assert to_json_schema(src) == {
        "type": "object", "properties": {"type": {"type": "string", "enum": ["A"]}}, "required": ["type"]}


def test_reasoning_limits(persona):
    client, session, _ = make(persona, [ok('{"message": "x", "expression": "normal"}')])
    client.generate([], "hi")
    body = session.calls[0][2]["json"]
    assert body["reasoning_effort"] == "low" and body["reasoning_budget_tokens"] == 1024

    client, session, _ = make(persona, [ok('{"message": "x", "expression": "normal"}')],
                              reasoning_effort="", reasoning_budget=0)
    client.generate([], "hi")
    body = session.calls[0][2]["json"]
    assert "reasoning_effort" not in body and "reasoning_budget_tokens" not in body
