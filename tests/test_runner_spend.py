"""Runner fixes from the 2026-12-06 independent review: spend reservations, cache-only runs,
failed provider replies, published error categories, limited runs, quota across runs and
the agent CLI preflight."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from opiniobench import config
from opiniobench.data.release import Release
from opiniobench.runner import run as runmod
from opiniobench.runner.base import ModelResponse, TransientError
from opiniobench.tasks.build import build_tasks
from opiniobench.tasks.schema import Task

from .test_runner import PRICES, fake_bin


@pytest.fixture(scope="module")
def tasks(release: Release, tmp_path_factory: pytest.TempPathFactory) -> list[Task]:
    return build_tasks(release, tmp_path_factory.mktemp("b"))[0]


@pytest.fixture()
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(runmod, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(runmod, "LEDGER", tmp_path / "runs" / "ledger.json")
    monkeypatch.setattr(runmod.time, "sleep", lambda s: None)  # retries without waiting
    return tmp_path


class Scripted:
    """A fake paid client: each call takes the next item of ``script`` (an exception to
    raise, or a ModelResponse to return); the last item repeats."""

    kind = "api"
    name = "scripted"

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.calls = 0

    def preflight(self) -> dict[str, Any]:
        return {"fake": True}

    def answer(self, task, rel, track, workdir=None):  # type: ignore[no-untyped-def]
        item = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        if isinstance(item, BaseException):
            raise item
        return item


def ok(cost: float = 0.5, **kw: Any) -> ModelResponse:
    return ModelResponse(text='{"value": 0}', cost_usd=cost, **kw)


def api_entry(name: str = "paid", **kw: Any) -> dict[str, Any]:
    return {"name": name, "kind": "api", "provider": "anthropic",
            "api_key_env": "FAKE_KEY", **PRICES, **kw}


def use(monkeypatch: pytest.MonkeyPatch, client: Any) -> None:
    monkeypatch.setattr(runmod, "build_client", lambda entry: client)


# ---- finding 1: budget ------------------------------------------------------------------


def test_no_spend_is_cache_only_whatever_the_prices(tasks: list[Task], release: Release,
                                                    isolated: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    def never(entry: dict[str, Any]) -> Any:
        raise AssertionError("a cache-only run must not build a model client")

    monkeypatch.setattr(runmod, "build_client", never)
    for entry in (api_entry(price_input_per_mtok=0, price_output_per_mtok=0),
                  {"name": "cli", "kind": "agent_cli", "cli": "claude", "terms_ok": True}):
        out = runmod.run_model(entry, "section", tasks[:3], release, "public", "r1",
                               budget=1000.0, cache_only=True)
        assert out["status"] == "partial" and out["n_unanswered_cache_only"] == 3
    assert not (isolated / "runs" / "ledger.json").exists()


def test_paid_model_without_prices_is_not_run(tasks: list[Task], release: Release,
                                             isolated: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    client = Scripted(ok())
    use(monkeypatch, client)
    out = runmod.run_model(api_entry(price_output_per_mtok=0), "section", tasks[:2], release,
                           "public", "r1", budget=1000.0)
    assert out["status"] == "not run" and "price" in out["reason"] and client.calls == 0


def test_every_attempt_is_reserved_and_the_cap_holds(tasks: list[Task], release: Release,
                                                     isolated: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """Timeouts that may have been billed keep their reservation; retries reserve again,
    so a task's retries cannot run past the cap."""
    client = Scripted(TransientError("read timeout", maybe_billed=True))
    use(monkeypatch, client)
    bound = runmod.worst_case_cost(api_entry(), tasks[0], release, "section")
    budget = bound * 2.5  # room for two reservations
    out = runmod.run_model(api_entry(), "section", tasks[:1], release, "public", "r1",
                           pilot=0, budget=budget)
    led = runmod._ledger()
    assert client.calls == 2 and len(led["held"]) == 2 and led["reservations"] == {}
    assert runmod.committed_usd(led) <= budget
    assert out["status"] == "partial" and "budget cap" in out["reason"]


def test_rejections_release_the_reservation(tasks: list[Task], release: Release,
                                            isolated: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    client = Scripted(TransientError("429 rate limit", maybe_billed=False), ok(cost=0.25))
    use(monkeypatch, client)
    out = runmod.run_model(api_entry(), "section", tasks[:1], release, "public", "r1",
                           pilot=0, budget=100.0)
    led = runmod._ledger()
    assert out["status"] == "complete" and client.calls == 2
    assert led["held"] == [] and led["reservations"] == {} and led["spent_usd"] == 0.25


def test_settle_replaces_holds_by_the_billed_amount(isolated: Path) -> None:
    guard = runmod.SpendGuard("m", 10.0, lambda: 2.0)
    rid = guard.reserve()
    assert rid is not None
    guard.close(rid, None, TransientError("timeout", maybe_billed=True))
    assert runmod.committed_usd(runmod._ledger()) == 2.0
    led = runmod.settle_unreconciled(0.3, "provider console", [rid])
    assert led["held"] == [] and led["spent_usd"] == 0.3
    assert led["entries"][-1]["replaces_bound_usd"] == 2.0


# ---- round 2: unknown usage, settlement by id, non-finite amounts --------------------------


@pytest.mark.parametrize("stop", ["queued", "in_progress", "end_turn"])
def test_a_reply_without_usage_keeps_its_reservation(stop: str, tasks: list[Task],
                                                     release: Release, isolated: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """A reply whose usage is unknown (cost None) may still be billed: its reservation
    stays as a hold, so three such replies cannot pass a cap with room for one."""
    client = Scripted(ModelResponse(text='{"value": 0}', cost_usd=None, stop_reason=stop,
                                    meta={"response_id": "resp_1"}))
    use(monkeypatch, client)
    bound = runmod.worst_case_cost(api_entry(), tasks[0], release, "section")
    out = runmod.run_model(api_entry(), "section", tasks[:3], release, "public", "r1",
                           pilot=0, budget=bound * 1.5)
    led = runmod._ledger()
    assert client.calls == 1 and out["status"] == "partial"
    assert len(led["held"]) == 1 and led["held"][0]["reason"] == "usage_unknown"
    assert led["held"][0]["ref"] == "resp_1" and runmod.committed_usd(led) <= bound * 1.5


def test_settlement_names_its_holds_and_cannot_repeat(isolated: Path) -> None:
    guard = runmod.SpendGuard("m", 10.0, lambda: 2.0)
    first = guard.reserve()
    assert first is not None
    guard.close(first, None, TransientError("timeout", maybe_billed=True))
    # a parallel timeout adds a hold after the operator read the ledger
    later = guard.reserve()
    assert later is not None
    guard.close(later, None, TransientError("timeout", maybe_billed=True))
    led = runmod.settle_unreconciled(0.3, "console", [first])
    assert [h["id"] for h in led["held"]] == [later] and led["spent_usd"] == 0.3
    with pytest.raises(ValueError, match="not open"):
        runmod.settle_unreconciled(0.3, "console", [first])  # a repeated command
    with pytest.raises(ValueError, match="name the holds"):
        runmod.settle_unreconciled(0.3, "console", [])
    assert runmod._ledger()["spent_usd"] == 0.3


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0])
def test_non_finite_amounts_never_disable_the_cap(bad: float, isolated: Path) -> None:
    guard = runmod.SpendGuard("m", 10.0, lambda: 2.0)
    rid = guard.reserve()
    assert rid is not None
    guard.close(rid, None, TransientError("timeout", maybe_billed=True))
    with pytest.raises(ValueError, match="finite"):
        runmod.settle_unreconciled(bad, "console", [rid])
    # a bound or a ledger total that is not finite refuses every attempt
    assert runmod.SpendGuard("m", 10.0, lambda: bad).reserve() is None
    led = runmod._ledger()
    led["spent_usd"] = float("nan")
    runmod._save_ledger(led)
    assert runmod.SpendGuard("m", 10.0, lambda: 0.01).reserve() is None
    assert runmod.SpendGuard("m", float("nan"), lambda: 0.0).reserve() is None
    # a reply whose reported cost is not finite is held, not booked
    led["spent_usd"] = 0.0
    runmod._save_ledger(led)
    rid2 = runmod.SpendGuard("m", 10.0, lambda: 2.0).reserve()
    assert rid2 is not None
    runmod.SpendGuard("m", 10.0, lambda: 2.0).close(rid2, float("nan"), None)
    led = runmod._ledger()
    assert led["spent_usd"] == 0.0 and rid2 in {h["id"] for h in led["held"]}


def test_concurrent_reservations_never_pass_the_cap(isolated: Path) -> None:
    granted: list[str] = []

    def worker() -> None:
        rid = runmod.SpendGuard("m", 5.0, lambda: 1.0).reserve()
        if rid:
            granted.append(rid)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(granted) == 5
    assert runmod.committed_usd(runmod._ledger()) == pytest.approx(5.0)


def test_worst_case_bound_counts_two_characters_per_token(tasks: list[Task],
                                                          release: Release) -> None:
    entry = api_entry(price_output_per_mtok=1e-9, max_output_tokens=1)
    system, user = runmod.render(tasks[0], release, "section")
    expected = (len(system) + len(user)) / 2 * 1.25 / 1e6
    assert runmod.worst_case_cost(entry, tasks[0], release, "section") == pytest.approx(
        expected, rel=1e-6)


def test_old_ledger_format_is_read(isolated: Path) -> None:
    (isolated / "runs").mkdir()
    (isolated / "runs" / "ledger.json").write_text(json.dumps(
        {"spent_usd": 1.5, "entries": [{"model": "m", "usd": 1.5, "at": "x"}]}))
    assert runmod.committed_usd(runmod._ledger()) == 1.5


# ---- finding 2: failed provider replies; refusals stay answers ----------------------------


def test_failed_reply_is_booked_but_not_cached(tasks: list[Task], release: Release,
                                               isolated: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    client = Scripted(ok(cost=0.2, stop_reason="failed:server_error"))
    use(monkeypatch, client)
    out = runmod.run_model(api_entry(), "section", tasks[:1], release, "public", "r1",
                           pilot=0, budget=100.0)
    assert out["status"] == "incomplete"
    assert out["run_error_categories"] == {"provider_failed:failed": 1}
    assert runmod._ledger()["spent_usd"] == 0.2
    assert not list((isolated / "runs" / "cache").rglob("*.json"))


def test_failed_cache_entries_are_rejected_on_read(tasks: list[Task], release: Release,
                                                   isolated: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    client = Scripted(ok(stop_reason="end_turn"))
    use(monkeypatch, client)
    entry = api_entry()
    t = tasks[0]
    cfile = isolated / "runs" / "cache" / "paid" / "section" / \
        f"{runmod._cache_key(entry, t, 'section')}.json"
    cfile.parent.mkdir(parents=True)
    cfile.write_text(json.dumps({"response": ok(stop_reason="cancelled").to_dict()}))
    out = runmod.run_model(entry, "section", [t], release, "public", "r1", pilot=0,
                           budget=100.0)
    assert client.calls == 1 and out["status"] == "complete"
    assert json.loads(cfile.read_text())["response"]["stop_reason"] == "end_turn"


def test_refusal_is_the_models_answer(tasks: list[Task], release: Release, isolated: Path,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """DECISIONS D10: no fallback model; a refusal is graded (wrong) and cached."""
    client = Scripted(ModelResponse(text="I can't help with that.", cost_usd=0.1,
                                    stop_reason="refusal"))
    use(monkeypatch, client)
    out = runmod.run_model(api_entry(), "section", tasks[:1], release, "public", "r1",
                           pilot=0, budget=100.0)
    assert out["status"] == "complete" and out["summary"]["accuracy"] == 0.0
    out = runmod.run_model(api_entry(), "section", tasks[:1], release, "public", "r2",
                           pilot=0, budget=100.0)
    assert client.calls == 1  # the refusal was cached


# ---- finding 8: only error categories are published ----------------------------------------


def test_results_carry_error_categories_not_text(tasks: list[Task], release: Release,
                                                 isolated: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "held-out answer 123.45 and a filing excerpt"
    client = Scripted(ValueError(f"could not parse model output: {secret}"))
    use(monkeypatch, client)
    out = runmod.run_model(api_entry(), "section", tasks[:2], release, "test", "r1",
                           pilot=0, budget=100.0)
    published = (isolated / "results" / "test" / "paid__section.json").read_text()
    assert out["status"] == "incomplete" and secret not in published
    assert "error:ValueError: 2" in out["reason"]
    raw = (isolated / "runs" / "raw" / "test" / "paid__section.jsonl").read_text()
    assert secret in raw  # the private rows keep the full text


def test_error_category() -> None:
    cat = runmod.error_category
    assert cat("quota:{'message': 'out of credits'}") == "quota"
    assert cat("transient:HTTP 500: secret") == "transient"
    assert cat("skipped:quota:x") == "skipped_after_quota"
    assert cat("error:RuntimeError:claude output is not JSON: 42") == "error:RuntimeError"
    assert cat("error:Bad Class:x") == "error:other"
    assert cat("provider_failed:cancelled") == "provider_failed:cancelled"
    assert cat(None) is None


# ---- finding 11: --limit runs are smoke tests ---------------------------------------------


def test_limited_run_never_replaces_a_full_result(tasks: list[Task], release: Release,
                                                  isolated: Path) -> None:
    entry = {"name": "trivial-baseline", "kind": "baseline", "baseline": "trivial",
             "tracks": ["section"]}
    runmod.run_many([entry], ["public"], {"section"}, lambda sp: tasks[:6], release, "r1")
    full = isolated / "results" / "public" / "trivial-baseline__section.json"
    before = full.read_text()
    outs = runmod.run_many([entry], ["public"], {"section"}, lambda sp: tasks[:6], release,
                           "r2", limit=2, echo=lambda s: None)
    assert full.read_text() == before
    limited = json.loads((isolated / "runs" / "limited" / "public" /
                          "trivial-baseline__section.json").read_text())
    assert limited["rankable"] is False and limited["limited"] == {"tasks": 2, "of": 6}
    assert outs[0]["n_tasks"] == 2
    # round 2: a limit that covers the whole split is still a smoke test
    runmod.run_many([entry], ["public"], {"section"}, lambda sp: tasks[:6], release, "r3",
                    limit=50, echo=lambda s: None)
    assert full.read_text() == before
    whole = json.loads((isolated / "runs" / "limited" / "public" /
                        "trivial-baseline__section.json").read_text())
    assert whole["rankable"] is False and whole["limited"] == {"tasks": 6, "of": 6}


def test_incomplete_cache_only_run_never_replaces_a_result(tasks: list[Task],
                                                           release: Release, isolated: Path,
                                                           monkeypatch: pytest.MonkeyPatch
                                                           ) -> None:
    """`ob build-all` scores cached answers only: with part of the cache missing, its
    partial result must not overwrite the complete one (round 2)."""
    use(monkeypatch, Scripted(ok(cost=0.1)))
    entry = api_entry()
    runmod.run_model(entry, "section", tasks[:3], release, "public", "r1", pilot=0,
                     budget=100.0)
    full = isolated / "results" / "public" / "paid__section.json"
    raw = isolated / "runs" / "raw" / "public" / "paid__section.jsonl"
    before, raw_before = full.read_text(), raw.read_text()
    out = runmod.run_model(entry, "section", tasks[:5], release, "public", "r2",
                           cache_only=True)
    assert out["status"] == "partial" and out["rankable"] is False
    assert full.read_text() == before and raw.read_text() == raw_before
    assert (isolated / "runs" / "cache_only" / "public" / "paid__section.json").exists()
    # a cache-only run that answers everything is a full result
    out = runmod.run_model(entry, "section", tasks[:3], release, "public", "r3",
                           cache_only=True)
    assert out["status"] == "complete" and json.loads(full.read_text())["run_id"] == "r3"


# ---- finding 12: a quota error stops the credentials for the whole invocation -------------


def test_quota_stops_every_later_run_on_the_same_credentials(
        tasks: list[Task], release: Release, isolated: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    client = Scripted(RuntimeError("Your credit balance is too low to access the API"))
    use(monkeypatch, client)
    entry = api_entry(tracks=["section", "document"])
    lines: list[str] = []
    outs = runmod.run_many([entry], ["public", "validation"], {"section", "document"},
                           lambda sp: tasks[:3], release, "r1", pilot=0, echo=lines.append)
    assert client.calls == 1 and len(outs) == 1 and outs[0]["quota_exhausted"]
    assert sum("skipped" in line for line in lines) == 3


# ---- finding 3: agent CLI probes and the held-out gate ------------------------------------


def test_held_out_gate_runs_before_any_probe(tasks: list[Task], release: Release,
                                             isolated: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    def never(entry: dict[str, Any]) -> Any:
        raise AssertionError("no adapter or probe before the isolation gate")

    monkeypatch.setattr(runmod, "build_client", never)
    entry = {"name": "codex-cli", "kind": "agent_cli", "cli": "codex", "terms_ok": True}
    out = runmod.run_model(entry, "agent_cli", tasks[:1], release, "validation", "r1")
    assert out["status"] == "not run" and "isolation_confirmed" in out["reason"]


@pytest.mark.parametrize("cli", ["claude", "codex"])
def test_cli_probes_get_no_api_keys(cli: str, tasks: list[Task], release: Release,
                                    isolated: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake CLI exits with an error on any invocation that sees an API key, so a
    leaking --version or --help probe makes preflight fail."""
    from opiniobench.runner.agent_cli import CLI_ADAPTERS

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    # round 2: the archive passphrase and a key under a custom api_key_env name, both loaded
    # from .env, reach no probe and no answer run either
    monkeypatch.setenv("OPINIOBENCH_PASSPHRASE", "archive-secret")
    monkeypatch.setenv("CUSTOM_PROVIDER_KEY", "sk-should-not-leak")
    adapter = CLI_ADAPTERS[cli]({"name": cli, "cli": cli, "terms_ok": True,
                                 "cli_path": fake_bin(isolated, cli)})
    env = adapter.preflight()  # --version, --help and the login check
    assert env["cli_version"].startswith("9.9.9")
    t = next(t for t in tasks if t.answer_type == "number")
    resp = adapter.answer(t, release, "agent_cli", isolated / "wd")
    assert '"value"' in resp.text


# ---- finding 13: an oversized answer does not abort a run, nor its resume -----------------


def test_oversized_answer_does_not_abort_the_run(tasks: list[Task], release: Release,
                                                 isolated: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    t = next(t for t in tasks if t.answer_type == "number")
    client = Scripted(ModelResponse(text='{"value": ' + "9" * 400 + "}", cost_usd=0.1))
    use(monkeypatch, client)
    for run_id in ("r1", "r2"):  # the second run reads the cached response
        out = runmod.run_model(api_entry(), "section", [t], release, "public", run_id,
                               pilot=0, budget=100.0)
        assert out["status"] == "complete" and out["summary"]["accuracy"] == 0.0
    assert client.calls == 1
    row = runmod.load_rows("public", "paid", "section")[0]
    assert row["error"] == "number_out_of_range"


def test_cached_answers_are_reused_only_under_the_same_output_limit(
        tasks: list[Task], release: Release, isolated: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Round 2: the output limit is part of an answer's identity. A changed limit re-asks;
    an entry written before limits were recorded counts only where a legacy-settings file
    establishes its limit."""
    client = Scripted(ok(cost=0.1))
    use(monkeypatch, client)
    t = tasks[:1]
    runmod.run_model(api_entry(max_output_tokens=16000), "section", t, release, "public",
                     "r1", pilot=0, budget=100.0)
    runmod.run_model(api_entry(max_output_tokens=16000), "section", t, release, "public",
                     "r2", pilot=0, budget=100.0)
    assert client.calls == 1  # same limit: cached
    runmod.run_model(api_entry(max_output_tokens=32000), "section", t, release, "public",
                     "r3", pilot=0, budget=100.0)
    assert client.calls == 2  # raised limit: asked again
    # a legacy entry (no settings recorded)
    cache = isolated / "runs" / "cache" / "paid" / "section"
    for f in cache.glob("*.json"):
        d = json.loads(f.read_text())
        d.pop("settings")
        f.write_text(json.dumps(d))
    out = runmod.run_model(api_entry(max_output_tokens=32000), "section", t, release,
                           "public", "r4", cache_only=True)
    assert out["n_unanswered_cache_only"] == 1  # limit not established: not reused
    (cache / runmod.LEGACY_SETTINGS).write_text(json.dumps(
        {"settings": {"max_output_tokens": 32000}}))
    out = runmod.run_model(api_entry(max_output_tokens=32000), "section", t, release,
                           "public", "r5", cache_only=True)
    assert out["status"] == "complete" and client.calls == 2


# ---- 2026-12-07: a definite context-window rejection is asked once -------------------------


def test_a_context_window_rejection_is_not_asked_again(tasks: list[Task], release: Release,
                                                       isolated: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """Material the provider refused as too long is kept as a marker: later runs count the
    task as excluded without a call, so it needs no reservation (whose worst case can exceed
    the room left under the cap and stop the run for budget), also in cache-only runs. A
    task whose material changes has a new cache key and is tried again."""
    from opiniobench.runner.base import ContextExceeded

    client = Scripted(ContextExceeded("prompt is too long: 1,070,000 tokens > 1,000,000"),
                      ok())
    use(monkeypatch, client)
    entry = api_entry(tracks=["document"])
    first = runmod.run_model(entry, "document", tasks[:2], release, "public", "r1", pilot=0,
                             budget=1000.0)
    assert client.calls == 2 and first["n_excluded_context_window"] == 1
    for budget, cache_only in ((0.001, False), (1000.0, True)):
        out = runmod.run_model(entry, "document", tasks[:2], release, "public", "r2",
                               pilot=0, budget=budget, cache_only=cache_only)
        assert client.calls == 2, (budget, cache_only)
        assert out["n_excluded_context_window"] == 1 and out["n_tasks"] == 1
        assert out["n_unanswered_budget"] == 0 and out["n_unanswered_cache_only"] == 0
    changed = tasks[0].model_copy(update={"question": tasks[0].question + " (reworded)"})
    runmod.run_model(entry, "document", [changed], release, "public", "r3", pilot=0,
                     budget=1000.0)
    assert client.calls == 3


def test_a_long_context_call_just_below_the_cap_is_refused_then_settled_in_full(
        tasks: list[Task], release: Release, isolated: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Final review 2026-12-08, finding 1: the reservation uses the long-context rates, so a
    call that the flat rates would admit is refused when the ledger is just below the cap;
    with room, the call is booked at what the provider bills for it."""
    import httpx

    from opiniobench.runner.api import OpenAIAPI

    from .test_api_clients import ASTRA, fake_post

    entry = {**ASTRA, "name": "astra", "kind": "api", "provider": "openai",
             "max_output_tokens": 1000, "long_context_threshold_tokens": 100}
    flat = {k: v for k, v in entry.items() if not k.startswith("long_context")}
    task = tasks[0]
    long_bound = runmod.worst_case_cost(entry, task, release, "document")
    flat_bound = runmod.worst_case_cost(flat, task, release, "document")
    assert long_bound > 1.5 * flat_bound > 0  # 2x input or write, 1.5x output
    usage = {"input_tokens": 2000, "input_tokens_details": {"cache_write_tokens": 1500},
             "output_tokens": 800}
    billed = (500 * 20 + 1500 * 25 + 800 * 75) / 1e6
    sent: dict[str, Any] = {}
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setattr(httpx, "post", fake_post(200, {"status": "completed", "usage": usage,
                                                       "output": []}, sent))
    use(monkeypatch, OpenAIAPI(entry))
    cap = 100.0
    (isolated / "runs").mkdir(parents=True, exist_ok=True)
    spent = cap - (flat_bound + long_bound) / 2  # room for the flat bound, not the long one
    runmod._save_ledger({"spent_usd": spent, "entries": [], "held": [], "reservations": {}})
    out = runmod.run_model(entry, "document", [task], release, "public", "r1", pilot=0,
                           budget=cap)
    assert out["status"] == "partial" and "budget cap" in out["reason"] and not sent
    assert runmod._ledger()["spent_usd"] == pytest.approx(spent)
    spent = cap - long_bound  # exactly room for the long-context bound
    runmod._save_ledger({"spent_usd": spent, "entries": [], "held": [], "reservations": {}})
    runmod.run_model(entry, "document", [task], release, "public", "r2", pilot=0, budget=cap)
    led = runmod._ledger()
    assert sent and led["reservations"] == {} and led["held"] == []
    assert led["spent_usd"] == pytest.approx(spent + billed)


def test_the_tier_is_reserved_from_an_upper_bound_on_tokens(
        tasks: list[Task], release: Release, isolated: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-review 2026-12-08: a prompt whose 2-characters-per-token estimate is below the
    long-context threshold can still be billed above it (dense numbers). The tier comes
    from the prompt's bytes plus a framing allowance, which no token count can exceed."""
    import httpx

    from opiniobench.runner.api import OpenAIAPI
    from opiniobench.runner.prompts import render

    from .test_api_clients import ASTRA

    task = tasks[0]
    system, user = render(task, release, "document")
    chars = len(system) + len(user)
    between = int(0.75 * chars)  # above the chars/2 estimate, below the byte count
    entry = {**ASTRA, "name": "astra", "kind": "api", "provider": "openai",
             "max_output_tokens": 1000, "long_context_threshold_tokens": between}
    tokens, out = chars / 2, 1000
    long_bound = tokens * 25 / 1e6 + out * 75 / 1e6  # 2x the 12.50 cache write; 1.5x output
    short_bound = tokens * 12.5 / 1e6 + out * 50 / 1e6
    assert runmod.worst_case_cost(entry, task, release, "document") == pytest.approx(long_bound)
    beyond = {**entry, "long_context_threshold_tokens": runmod.tier_tokens(system, user)}
    assert runmod.worst_case_cost(beyond, task, release, "document") == pytest.approx(short_bound)
    # with room for the lower tier only, the call is refused before any request
    sent: dict[str, Any] = {}
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: sent.setdefault("called", True))
    use(monkeypatch, OpenAIAPI(entry))
    cap = 100.0
    (isolated / "runs").mkdir(parents=True, exist_ok=True)
    runmod._save_ledger({"spent_usd": cap - (short_bound + long_bound) / 2, "entries": [],
                         "held": [], "reservations": {}})
    res = runmod.run_model(entry, "document", [task], release, "public", "r1", pilot=0,
                           budget=cap)
    assert res["status"] == "partial" and "budget cap" in res["reason"] and not sent
