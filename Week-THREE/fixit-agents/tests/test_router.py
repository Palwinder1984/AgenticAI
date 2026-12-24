from unittest.mock import Mock

import httpx
import pytest
from langgraph.graph import END, START, StateGraph
from openai import APIStatusError
from pydantic import ValidationError

from fixit import models, router


@pytest.fixture
def routing_graph(monkeypatch):
    monkeypatch.setattr(router, "load_model_env", lambda: None)
    monkeypatch.setenv("FIXIT_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("FIXIT_LLM_MODEL", "specialist-model")
    monkeypatch.setenv("NEBIUS_API_KEY", "dummy-nebius-key")
    monkeypatch.setenv("NEBIUS_BASE_URL", "https://nebius.example/v1")
    monkeypatch.setenv("NEBIUS_MODEL", "test-nebius-model")
    monkeypatch.setenv("OPENAI_API_KEY", "dummy-openai-key")
    nebius = Mock()
    openai = Mock()
    monkeypatch.setattr(router, "ChatOpenAI", nebius)
    monkeypatch.setattr(models, "ChatOpenAI", openai)

    graph = StateGraph(router.RouterState)
    graph.add_node("router", router.router)
    graph.add_edge(START, "router")
    graph.add_edge("router", END)
    return graph.compile(), nebius, openai


def invoke(graph):
    return graph.invoke({"messages": [{"role": "user", "content": "How much is a battery?"}]})


def test_router_uses_configured_nebius_model_first(routing_graph):
    graph, nebius, openai = routing_graph
    structured = nebius.return_value.with_structured_output.return_value
    structured.invoke.return_value = {"route": "quote", "reason": "Asking for price", "confidence": .95}

    result = invoke(graph)

    assert result["route"].model_dump() == structured.invoke.return_value
    assert result["router_model_used"] == "nebius:test-nebius-model"
    nebius.return_value.with_structured_output.assert_called_once_with(
        router.Route, method="function_calling"
    )
    assert nebius.call_args.kwargs["base_url"] == "https://nebius.example/v1"
    assert nebius.call_args.kwargs["api_key"] == "dummy-nebius-key"
    openai.assert_not_called()


@pytest.mark.parametrize("failure", ["empty_key", "402", "invalid_result"])
def test_router_falls_back_to_openai(routing_graph, monkeypatch, failure):
    graph, nebius, openai = routing_graph
    attempt = nebius.return_value.with_structured_output.return_value.invoke
    if failure == "empty_key":
        monkeypatch.setenv("NEBIUS_API_KEY", " ")
    elif failure == "402":
        attempt.side_effect = APIStatusError(
            "credit_balance_exhausted",
            response=httpx.Response(402, request=httpx.Request("POST", "https://nebius.example")),
            body={"code": "credit_balance_exhausted"},
        )
    else:
        attempt.return_value = {"route": "unknown", "reason": "Invalid route", "confidence": .95}
    openai.return_value.with_structured_output.return_value.invoke.return_value = {
        "route": "quote", "reason": "Asking for price", "confidence": .9,
    }

    result = invoke(graph)

    assert result["route"].route == "quote"
    assert result["router_model_used"] == "openai:gpt-4o-mini"
    openai.assert_called_once_with(
        model="gpt-4o-mini", api_key="dummy-openai-key", base_url="https://api.openai.com/v1",
        temperature=0, timeout=router.ROUTER_TIMEOUT, max_retries=0,
    )
    if failure == "empty_key":
        nebius.assert_not_called()
    else:
        attempt.assert_called_once()


def test_router_handles_both_providers_unavailable(routing_graph):
    graph, nebius, openai = routing_graph
    nebius.side_effect = RuntimeError("Nebius failed")
    openai.side_effect = RuntimeError("OpenAI failed")

    result = invoke(graph)

    assert result["route"].route == "fallback"
    assert result["router_model_used"] is None


def test_route_validates_confidence():
    with pytest.raises(ValidationError):
        router.Route(route="quote", reason="Asking for price", confidence=1.1)
