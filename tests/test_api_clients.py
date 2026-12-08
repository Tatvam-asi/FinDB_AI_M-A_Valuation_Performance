"""API clients parse the documented response shapes (no live calls)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from opiniobench.data.release import Release
from opiniobench.runner.api import GeminiAPI, OpenAIAPI
from opiniobench.runner.base import TransientError
from opiniobench.tasks.build import build_tasks
from opiniobench.tasks.schema import Task


@pytest.fixture(scope="module")
def task(release: Release, tmp_path_factory: pytest.TempPathFactory) -> Task:
    return next(t for t in build_tasks(release, tmp_path_factory.mktemp("b"))[0]
                if t.family == "A")


def fake_post(status: int, payload: dict[str, Any], seen: dict[str, Any]):  # type: ignore[no-untyped-def]
    def post(url: str, json: dict[str, Any], timeout: float, headers: dict[str, str]):  # type: ignore[no-untyped-def]
        seen.update(url=url, body=json, headers=headers)
        return httpx.Response(status, json=payload, request=httpx.Request("POST", url))
    return post


def test_openai_parse(task: Task, release: Release, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    seen: dict[str, Any] = {}
    payload = {"id": "r1", "model": "gpt-6-astra", "status": "completed", "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "content": [{"type": "output_text", "text": '{"value": 1}'}]}],
        "usage": {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400},
                  "output_tokens": 300, "output_tokens_details": {"reasoning_tokens": 200}}}
    monkeypatch.setattr(httpx, "post", fake_post(200, payload, seen))
    c = OpenAIAPI({"name": "o", "model": "gpt-6-astra", "api_key_env": "OPENAI_API_KEY",
                   "price_input_per_mtok": 10, "price_output_per_mtok": 50})
    r = c.answer(task, release, "section")
    assert r.text == '{"value": 1}' and r.model_reported == "gpt-6-astra"
    assert r.reasoning_tokens == 200 and r.cost_usd == pytest.approx((600 * 10 + 300 * 50 + 400 * 1) / 1e6)
    assert "tools" not in seen["body"] and seen["body"]["store"] is False
    assert seen["headers"]["Authorization"] == "Bearer k"


def test_openai_errors(task: Task, release: Release, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    c = OpenAIAPI({"name": "o", "model": "m", "api_key_env": "OPENAI_API_KEY"})
    monkeypatch.setattr(httpx, "post", fake_post(429, {"error": {"code": "rate_limit"}}, {}))
    with pytest.raises(TransientError):
        c.answer(task, release, "section")
    monkeypatch.setattr(httpx, "post", fake_post(429, {"error": {"code": "insufficient_quota"}}, {}))
    with pytest.raises(RuntimeError, match="quota"):
        c.answer(task, release, "section")


def test_gemini_parse(task: Task, release: Release, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    seen: dict[str, Any] = {}
    payload = {"responseId": "x", "modelVersion": "gemini-4-carbon-001", "candidates": [
        {"finishReason": "STOP", "content": {"parts": [{"text": "thinking...", "thought": True},
                                                       {"text": '{"value": 2}'}]}}],
        "usageMetadata": {"promptTokenCount": 800, "candidatesTokenCount": 20,
                          "thoughtsTokenCount": 180, "totalTokenCount": 1000}}
    monkeypatch.setattr(httpx, "post", fake_post(200, payload, seen))
    c = GeminiAPI({"name": "g", "model": "gemini-4-carbon", "api_key_env": "GOOGLE_API_KEY"})
    r = c.answer(task, release, "document")
    assert r.text == '{"value": 2}' and r.model_reported == "gemini-4-carbon-001"
    assert r.output_tokens == 200 and r.meta["grounding_present"] is False
    assert "tools" not in seen["body"] and seen["headers"]["x-goog-api-key"] == "g"


def test_openai_failed_status_is_not_an_answer(task: Task, release: Release,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP 200 with a failed or cancelled response: the runner treats it as a failed call
    (review 2026-12-06), after booking the usage it reports."""
    from opiniobench.runner.run import provider_failed

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    c = OpenAIAPI({"name": "o", "model": "m", "api_key_env": "OPENAI_API_KEY",
                   "price_input_per_mtok": 10, "price_output_per_mtok": 50})
    for status, want in (("failed", "failed:server_error"), ("cancelled", "cancelled:server_error"),
                         (None, "failed:server_error")):
        payload = {"status": status, "error": {"code": "server_error"}, "output": [],
                   "usage": {"input_tokens": 100, "output_tokens": 0}}
        monkeypatch.setattr(httpx, "post", fake_post(200, payload, {}))
        r = c.answer(task, release, "section")
        assert r.stop_reason == want and provider_failed(r) and r.cost_usd == pytest.approx(1e-3)
    payload = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
               "output": [], "usage": {}}
    monkeypatch.setattr(httpx, "post", fake_post(200, payload, {}))
    r = c.answer(task, release, "section")  # the model's own output limit: graded (D10)
    assert r.stop_reason == "incomplete:max_output_tokens" and not provider_failed(r)


def test_gemini_blocked_prompt_is_a_refusal(task: Task, release: Release,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    from opiniobench.runner.run import provider_failed

    monkeypatch.setenv("GEMINI_API_KEY", "g")
    c = GeminiAPI({"name": "g", "model": "m", "api_key_env": "GOOGLE_API_KEY"})
    monkeypatch.setattr(httpx, "post", fake_post(200, {"promptFeedback": {
        "blockReason": "SAFETY"}}, {}))
    r = c.answer(task, release, "section")
    assert r.stop_reason == "blocked:SAFETY" and not provider_failed(r) and r.text == ""
    monkeypatch.setattr(httpx, "post", fake_post(200, {}, {}))
    assert provider_failed(c.answer(task, release, "section"))


def test_http_errors_say_whether_they_may_be_billed() -> None:
    from opiniobench.runner.api import _http_error, _transport_error
    from opiniobench.runner.base import Rejected

    def resp(code: int, body: str = "{}") -> httpx.Response:
        return httpx.Response(code, text=body, request=httpx.Request("POST", "https://x"))

    for code, billed in ((429, False), (408, False), (503, False), (500, True), (504, True)):
        with pytest.raises(TransientError) as e:
            _http_error(resp(code))
        assert e.value.maybe_billed is billed, code
    with pytest.raises(Rejected):
        _http_error(resp(400))
    with pytest.raises(Rejected, match="quota"):
        _http_error(resp(429, '{"error": {"code": "insufficient_quota"}}'))
    assert _transport_error(httpx.ConnectError("x")).maybe_billed is False
    assert _transport_error(httpx.ReadTimeout("x")).maybe_billed is True


def test_unknown_usage_is_none_not_zero(task: Task, release: Release,
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 2 of the review: a reply without final usage (queued, in progress, or no usage
    block) reports cost None, so the runner holds the call's reservation."""
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    c = OpenAIAPI({"name": "o", "model": "m", "api_key_env": "OPENAI_API_KEY",
                   "price_input_per_mtok": 10, "price_output_per_mtok": 50})
    for body in ({"status": "in_progress", "output": []},
                 {"status": "queued", "output": [], "usage": {"input_tokens": 5,
                                                             "output_tokens": 0}},
                 {"status": "completed", "output": []}):
        monkeypatch.setattr(httpx, "post", fake_post(200, body, {}))
        assert c.answer(task, release, "section").cost_usd is None, body
    monkeypatch.setattr(httpx, "post", fake_post(200, {"status": "failed", "output": [], "usage": {
        "input_tokens": 1000, "output_tokens": 0}}, {}))
    assert c.answer(task, release, "section").cost_usd == pytest.approx(0.01)
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    g = GeminiAPI({"name": "g", "model": "x", "api_key_env": "GOOGLE_API_KEY"})
    monkeypatch.setattr(httpx, "post", fake_post(200, {"candidates": []}, {}))
    assert g.answer(task, release, "section").cost_usd is None
    # pass 3: counters that do not account for the total leave the cost unknown
    reply = {"candidates": [{"finishReason": "STOP",
                             "content": {"parts": [{"text": '{"value": 1}'}]}}]}
    g = GeminiAPI({"name": "g", "model": "x", "api_key_env": "GOOGLE_API_KEY",
                   "price_input_per_mtok": 1, "price_output_per_mtok": 10})
    for usage, cost in (({"promptTokenCount": 1000, "totalTokenCount": 5000}, None),
                        ({"promptTokenCount": 1000, "candidatesTokenCount": 3000,
                          "totalTokenCount": 5000}, None),
                        ({"promptTokenCount": 1000, "candidatesTokenCount": 3000,
                          "thoughtsTokenCount": 1000}, None),
                        ({"promptTokenCount": 1000, "candidatesTokenCount": 3000,
                          "thoughtsTokenCount": 1000, "totalTokenCount": 5000}, 0.041)):
        monkeypatch.setattr(httpx, "post", fake_post(200, {**reply, "usageMetadata": usage},
                                                     {}))
        got = g.answer(task, release, "section").cost_usd
        assert got == (pytest.approx(cost) if cost is not None else None), usage


# ---- final review 2026-12-08, finding 1: long-context and cache-write rates -------------

ASTRA = {"name": "o", "model": "gpt-6-astra", "api_key_env": "OPENAI_API_KEY",
         "price_input_per_mtok": 10.0, "price_output_per_mtok": 50.0,
         "price_cache_read_per_mtok": 1.0, "price_cache_write_per_mtok": 12.5,
         "long_context_threshold_tokens": 272000, "long_context_input_multiplier": 2.0,
         "long_context_output_multiplier": 1.5}


def test_configured_astra_prices_match_the_published_ones() -> None:
    """config/models.toml carries OpenAI's published GPT-6 Astra rates and long-context rule
    (developers.openai.com/api/docs/pricing, read 2026-12-08)."""
    from opiniobench.runner.run import model_entries, prices_problem

    entry = model_entries(["gpt-6-astra-api"])[0]
    assert {k: entry[k] for k in ASTRA if k.startswith(("price", "long"))} == {
        k: v for k, v in ASTRA.items() if k.startswith(("price", "long"))}
    assert prices_problem(entry) is None


def test_rates_switch_to_long_context_above_the_threshold() -> None:
    from opiniobench.runner.base import Rates, rates

    assert rates(ASTRA, 272000) == Rates(10.0, 1.0, 12.5, 50.0)
    assert rates(ASTRA, 272001) == Rates(20.0, 2.0, 25.0, 75.0)
    flat = {"price_input_per_mtok": 4.0, "price_output_per_mtok": 20.0}
    assert rates(flat, 900000) == Rates(4.0, 0.4, 5.0, 20.0)  # no threshold: one rate


@pytest.mark.parametrize(("usage", "cost"), [
    # above 272K input tokens: 2x input, cache reads and writes, 1.5x output, whole request
    ({"input_tokens": 400000, "input_tokens_details": {"cache_write_tokens": 300000},
      "output_tokens": 1000}, (100000 * 20 + 300000 * 25 + 1000 * 75) / 1e6),
    ({"input_tokens": 200000, "input_tokens_details": {"cached_tokens": 50000,
                                                       "cache_write_tokens": 100000},
      "output_tokens": 1000}, (50000 * 10 + 50000 * 1 + 100000 * 12.5 + 1000 * 50) / 1e6),
    # usage that cannot establish the charge: the reservation is kept (cost None)
    ({"input_tokens": 1000, "input_tokens_details": {"cache_write_tokens": 900,
                                                     "cached_tokens": 200},
      "output_tokens": 10}, None),
    ({"input_tokens": 1000, "input_tokens_details": {
        "cache_write_tokens": 500, "cache_write_tokens_details": {"ttl_12h_tokens": 500}},
      "output_tokens": 10}, None),
])
def test_openai_settles_at_the_billed_rates(usage: dict[str, Any], cost: float | None,
                                            task: Task, release: Release,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    payload = {"status": "completed", "usage": usage, "output": [
        {"type": "message", "content": [{"type": "output_text", "text": '{"value": 1}'}]}]}
    monkeypatch.setattr(httpx, "post", fake_post(200, payload, {}))
    r = OpenAIAPI(ASTRA).answer(task, release, "document")
    assert r.cost_usd == (None if cost is None else pytest.approx(cost))
