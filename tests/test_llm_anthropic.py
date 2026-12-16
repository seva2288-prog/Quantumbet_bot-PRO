"""Провайдер anthropic (Claude): запросы уходят в Anthropic API в нужном формате."""
from types import SimpleNamespace as NS

import pytest

import app.llm as llm


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses):
        self.messages = FakeMessages(responses)
        self.beta = NS(messages=self.messages)


def _text(t, stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="thinking", thinking=""), NS(type="text", text=t)])


@pytest.fixture
def claude(monkeypatch):
    def install(responses, model="claude-opus-5-5"):
        fake = FakeClient(responses)
        monkeypatch.setattr(llm.Config, "LLM_PROVIDER", "anthropic", raising=False)
        monkeypatch.setattr(llm.Config, "LLM_MODEL", model, raising=False)
        monkeypatch.setattr(llm.Config, "LLM_ENABLED", True, raising=False)
        monkeypatch.setattr(llm, "_anthropic_client", fake)
        return fake.messages
    return install


def test_generate_reason_uses_claude(claude):
    msgs = claude([_text("Хозяева в форме, гости без лидеров.")])
    out = llm.llm_generate_reason({"home": "A", "away": "B", "best_bet": {"label": "П1", "odds": 1.9}})
    assert out == "Хозяева в форме, гости без лидеров."
    call = msgs.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert "temperature" not in call
    assert call["fallbacks"] == "default"
    assert call["messages"][0]["role"] == "user"
    assert isinstance(call["system"], str)


def test_pick_best_parses_json_with_fences(claude):
    claude([_text('```json\n{"index": 2, "reason": "стабильнее"}\n```')])
    ms = [{"home": "A", "away": "B", "best_bet": {}, "total_xg": 2.0},
          {"home": "C", "away": "D", "best_bet": {}, "total_xg": 2.5}]
    out = llm.llm_pick_best(ms)
    assert out["match"]["home"] == "C" and out["reason"] == "стабильнее"


def test_refusal_returns_empty(claude):
    claude([NS(stop_reason="refusal", content=[])])
    assert llm.llm_generate_reason({"home": "A", "away": "B"}) == ""


def test_tool_loop(claude, monkeypatch):
    monkeypatch.setattr(llm, "_execute_tool", lambda name, args: {"news": ["ok"]})
    tool_resp = NS(stop_reason="tool_use", content=[
        NS(type="tool_use", id="tu_1", name="get_news", input={"team_name": "A"})])
    final = _text('{"home_win": 0.5, "draw": 0.3, "away_win": 0.2, "confidence": 0.6}')
    msgs = claude([tool_resp, final])
    llm.llm_analyze_with_tools({"home": "A", "away": "B"})
    second = msgs.calls[1]["messages"]
    assert second[1]["role"] == "assistant"
    assert second[2]["content"][0]["type"] == "tool_result"
    assert second[2]["content"][0]["tool_use_id"] == "tu_1"
    assert {t["name"] for t in msgs.calls[0]["tools"]} == {"get_news", "get_injuries", "get_odds_history"}


def test_non_fallback_model_uses_plain_endpoint(claude):
    msgs = claude([_text("ok")], model="claude-haiku-5-5")
    llm.llm_generate_reason({"home": "A", "away": "B"})
    assert "fallbacks" not in msgs.calls[0]
