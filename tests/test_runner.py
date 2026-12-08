from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest

from opiniobench import config
from opiniobench.data.release import Release
from opiniobench.runner import run as runmod
from opiniobench.runner.agent_cli import AntigravityCLI, ClaudeCodeCLI, CodexCLI
from opiniobench.runner.base import NotRunnable, attested
from opiniobench.runner.baselines import CopyContext, Trivial
from opiniobench.runner.prompts import agent_task_file, render
from opiniobench.runner.stats import bootstrap
from opiniobench.tasks.build import build_tasks
from opiniobench.tasks.schema import Task

FAKE = Path(__file__).parent / "fakes" / "fake_cli.py"


@pytest.fixture(scope="module")
def tasks(release: Release, tmp_path_factory: pytest.TempPathFactory) -> list[Task]:
    return build_tasks(release, tmp_path_factory.mktemp("b"))[0]


@pytest.fixture()
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(runmod, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(runmod, "LEDGER", tmp_path / "runs" / "ledger.json")
    return tmp_path


def fake_bin(tmp_path: Path, name: str) -> str:
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    target = d / name
    shutil.copy(FAKE, target)
    target.chmod(0o755)
    return str(target)


def test_calculation_tasks_withhold_filing(tasks: list[Task], release: Release) -> None:
    for fam in "CDF":
        t = next(t for t in tasks if t.family == fam)
        _, user = render(t, release, "document")
        assert "FILING>>>" not in user and "No filing material" in user
        assert "filing.txt" not in agent_task_file(t)
    a = next(t for t in tasks if t.family == "A")
    assert "FILING>>>" in render(a, release, "document")[1]


def test_c_answer_not_in_prompt(tasks: list[Task], release: Release) -> None:
    for t in (t for t in tasks if t.family == "C"):
        _, user = render(t, release, "document")
        assert f"{t.reference['low']:.2f}" not in user


def test_baselines_run(tasks: list[Task], release: Release, isolated: Path) -> None:
    sub = tasks[:30]
    for entry in ({"name": "trivial-baseline", "kind": "baseline", "baseline": "trivial"},
                  {"name": "copy-context-baseline", "kind": "baseline",
                   "baseline": "copy_context"}):
        out = runmod.run_model(entry, "section", sub, release, "public", "r1")
        assert out["status"] == "complete" and out["n_tasks"] == 30
        assert out["bootstrap"]["macro_family_accuracy"]["ci"][0] <= \
            out["summary"]["macro_family_accuracy"] <= \
            out["bootstrap"]["macro_family_accuracy"]["ci"][1]
    assert Trivial().preflight() and CopyContext().preflight()


def test_results_are_aggregate_only(tasks: list[Task], release: Release, isolated: Path) -> None:
    entry = {"name": "copy-context-baseline", "kind": "baseline", "baseline": "copy_context"}
    runmod.run_model(entry, "section", tasks[:10], release, "test", "r1")
    summary = (isolated / "results" / "test" / "copy-context-baseline__section.json").read_text()
    assert "task_id" not in summary and '"raw"' not in summary
    raw = (isolated / "runs" / "raw" / "test" / "copy-context-baseline__section.jsonl")
    assert len(raw.read_text().splitlines()) == 10


def test_cache_makes_rerun_free(tasks: list[Task], release: Release, isolated: Path,
                                monkeypatch: pytest.MonkeyPatch) -> None:
    entry = {"name": "trivial-baseline", "kind": "baseline", "baseline": "trivial"}
    runmod.run_model(entry, "section", tasks[:5], release, "public", "r1")
    calls = []
    monkeypatch.setattr(Trivial, "answer", lambda *a, **k: calls.append(1))
    out = runmod.run_model(entry, "section", tasks[:5], release, "public", "r2")
    assert out["n_tasks"] == 5 and calls == []


def test_cli_not_run_without_terms(tasks: list[Task], release: Release, isolated: Path) -> None:
    entry = {"name": "claude-code-cli", "kind": "agent_cli", "cli": "claude", "terms_ok": False,
             "isolation_confirmed": True}
    out = runmod.run_model(entry, "agent_cli", tasks[:3], release, "public", "r1")
    assert out["status"] == "not run" and "terms_ok" in out["reason"]


def test_fake_claude_end_to_end(tasks: list[Task], release: Release, isolated: Path,
                                monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-stripped")
    t = next(t for t in tasks if t.family == "A" and t.answer_type == "number")
    monkeypatch.setenv("FAKE_CLI_ANSWER", json.dumps({"value": t.reference["value"],
                                                       "unit": t.unit}))
    entry = {"name": "claude-code-cli", "kind": "agent_cli", "cli": "claude", "terms_ok": True,
             "cli_path": fake_bin(isolated, "claude"), "model": "fake-model",
             "isolation_confirmed": True}
    out = runmod.run_model(entry, "agent_cli", [t], release, "public", "r1")
    assert out["status"] == "complete", out
    assert out["summary"]["accuracy"] == 1.0
    assert out["models_reported"] == ["fake-claude-model"]
    assert out["environment"]["cli_version"].startswith("9.9.9")
    assert out["reported_cost_estimate_usd"] == pytest.approx(0.0123)
    assert out["cost_usd"] == 0.0


def test_fake_codex_end_to_end(tasks: list[Task], release: Release, isolated: Path,
                               monkeypatch: pytest.MonkeyPatch) -> None:
    t = next(t for t in tasks if t.family == "E" and t.answer_type == "boolean")
    monkeypatch.setenv("FAKE_CLI_ANSWER", json.dumps({"value": t.reference["value"]}))
    monkeypatch.setenv("FAKE_CLI_WRITE_FILE", "0")  # answer only in the final message
    entry = {"name": "codex-cli", "kind": "agent_cli", "cli": "codex", "terms_ok": True,
             "cli_path": fake_bin(isolated, "codex"), "isolation_confirmed": True}
    out = runmod.run_model(entry, "agent_cli", [t], release, "public", "r1")
    assert out["status"] == "complete" and out["summary"]["accuracy"] == 1.0
    assert out["tokens"]["reasoning_tokens"] == 50


def test_cli_not_signed_in(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CLI_LOGGED_IN", "0")
    cli = ClaudeCodeCLI({"name": "c", "cli": "claude", "terms_ok": True,
                         "cli_path": fake_bin(isolated, "claude")})
    with pytest.raises(NotRunnable, match="not signed in"):
        cli.preflight()


@pytest.mark.parametrize(("cli", "auth", "provider"), [
    ("claude", "console", "firstParty"),      # Console login: billed per token
    ("claude", "api_key", "firstParty"),
    ("claude", "claude.ai", "bedrock"),       # a cloud provider: billed per token
    ("codex", "Logged in using an API key - sk-***", None),
    ("codex", "Logged in using access token", None),
    ("codex", "Logged in using Amazon Bedrock API key", None),
])
def test_cli_refuses_a_sign_in_that_bills_per_token(cli: str, auth: str, provider: str | None,
                                                    isolated: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 2026-12-07, pass 3: agent CLI calls are not metered by the spend ledger, so
    only the subscription sign-in may run them."""
    monkeypatch.setenv("FAKE_CLI_AUTH", auth)
    if provider:
        monkeypatch.setenv("FAKE_CLI_PROVIDER", provider)
    adapter = (ClaudeCodeCLI if cli == "claude" else CodexCLI)(
        {"name": cli, "cli": cli, "terms_ok": True, "cli_path": fake_bin(isolated, cli)})
    with pytest.raises(NotRunnable, match="must be signed in with"):
        adapter.preflight()


def test_cli_missing_flags(isolated: Path) -> None:
    path = Path(fake_bin(isolated, "codex"))
    path.write_text("#!/bin/sh\necho 'codex 0.1'\n")
    cli = CodexCLI({"name": "c", "cli": "codex", "terms_ok": True, "cli_path": str(path)})
    with pytest.raises(NotRunnable, match="lacks required flags"):
        cli.preflight()


def test_api_not_run_without_key(tasks: list[Task], release: Release, isolated: Path,
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    entry = {"name": "x", "kind": "api", "provider": "anthropic", "model": "claude-opus-5-5",
             "api_key_env": "ANTHROPIC_API_KEY", **PRICES}
    out = runmod.run_model(entry, "section", tasks[:3], release, "public", "r1")
    assert out["status"] == "not run" and "ANTHROPIC_API_KEY" in out["reason"]


def test_bootstrap_clusters_by_deal() -> None:
    rows = [{"deal_id": f"d{i % 4}", "family": "A", "correct": i % 2 == 0} for i in range(40)]
    b = bootstrap(rows, resamples=200, seed=1)
    assert b["n_deals"] == 4 and b["accuracy"]["ci"][0] <= 0.5 <= b["accuracy"]["ci"][1]


# ---- fixes from the final review (C2, C3, M1) -----------------------------------------


# prices for fake paid models: the worst-case bound of one call is about 1.0 USD (the
# 10,000-token output allowance at 100 USD per million) plus the prompt
PRICES = {"price_input_per_mtok": 1.0, "price_output_per_mtok": 100.0,
          "max_output_tokens": 10000}


class _FlakyClient:
    """Fails every call while ``down`` is true; otherwise answers 0 at a fixed cost."""

    kind = "api"
    name = "flaky"

    def __init__(self, cost: float = 0.0) -> None:
        self.down = True
        self.calls = 0
        self.cost = cost

    def preflight(self) -> dict:
        return {}

    def answer(self, task, rel, track, workdir=None):  # type: ignore[no-untyped-def]
        from opiniobench.runner.base import ModelResponse

        self.calls += 1
        if self.down:
            raise RuntimeError("service unavailable")
        return ModelResponse(text='{"value": 0}', cost_usd=self.cost)


def test_failed_calls_not_cached_and_run_incomplete(tasks: list[Task], release: Release,
                                                    isolated: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FlakyClient()
    monkeypatch.setattr(runmod, "build_client", lambda entry: client)
    entry = {"name": "flaky", "kind": "api", **PRICES}
    out = runmod.run_model(entry, "section", tasks[:3], release, "public", "r1", pilot=0)
    assert out["status"] == "incomplete" and out["run_errors"] == 3
    assert not list((isolated / "runs" / "cache" / "flaky" / "section").glob("*.json"))
    client.down = False
    out = runmod.run_model(entry, "section", tasks[:3], release, "public", "r2", pilot=0)
    assert out["status"] == "complete" and client.calls == 6  # the failures were retried


def test_budget_cap_enforced_per_call(tasks: list[Task], release: Release, isolated: Path,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FlakyClient(cost=1.0)
    client.down = False
    monkeypatch.setattr(runmod, "build_client", lambda entry: client)
    entry = {"name": "pricey", "kind": "api", **PRICES}
    out = runmod.run_model(entry, "section", tasks[:20], release, "public", "r1", pilot=100,
                           budget=5.0)
    assert out["status"] == "partial" and runmod._ledger()["spent_usd"] <= 5.0
    out = runmod.run_model(entry, "section", tasks[:20], release, "public", "r2", pilot=100,
                           budget=5.0)  # a rerun must not spend past the cap either
    assert runmod._ledger()["spent_usd"] <= 5.0


@pytest.mark.parametrize("split", ["public", "test"])
def test_agent_cli_needs_isolation_on_every_split(split: str, tasks: list[Task],
                                                  release: Release, isolated: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 2026-12-07, pass 3: a public run can read the plaintext held-out splits as
    easily as a private one, so no split launches an agent CLI without isolation. The fake
    CLI fails if it is started at all."""
    monkeypatch.setenv("FAKE_CLI_ANSWER", "launched")
    monkeypatch.setenv("FAKE_FORBIDDEN_ROOT", "/")  # any launch fails its own assertion
    entry = {"name": "claude-code-cli", "kind": "agent_cli", "cli": "claude", "terms_ok": True,
             "cli_path": fake_bin(isolated, "claude")}
    out = runmod.run_model(entry, "agent_cli", tasks[:1], release, split, "r1")
    assert out["status"] == "not run" and "isolation_confirmed" in out["reason"]
    assert not (isolated / "runs" / "sandboxes").exists()


def test_only_the_toml_boolean_true_attests() -> None:
    """Review 2026-12-07, pass 4: a quoted value in config/models.toml loads as a non-empty
    string, which Python reads as true; only the TOML boolean true counts."""
    for text in ('flag = "false"', 'flag = "true"', 'flag = "yes"', "flag = 1", "flag = false",
                 ""):
        assert not attested(tomllib.loads(text), "flag"), text
    assert attested(tomllib.loads("flag = true"), "flag")


@pytest.mark.parametrize("flag", ["isolation_confirmed", "terms_ok"])
@pytest.mark.parametrize("value", ["false", "true", "yes", 1])
def test_a_quoted_attestation_launches_nothing(flag: str, value: object, tasks: list[Task],
                                               release: Release, isolated: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 2026-12-07, pass 4: ``isolation_confirmed = "false"`` (or any value other than
    the boolean true) is refused like a missing attestation. The fake CLI fails if it is
    started at all."""
    monkeypatch.setenv("FAKE_CLI_ANSWER", "launched")
    monkeypatch.setenv("FAKE_FORBIDDEN_ROOT", "/")  # any launch fails its own assertion
    entry = {"name": "claude-code-cli", "kind": "agent_cli", "cli": "claude", "terms_ok": True,
             "isolation_confirmed": True, "cli_path": fake_bin(isolated, "claude"),
             flag: value}
    out = runmod.run_model(entry, "agent_cli", tasks[:1], release, "public", "r1")
    assert out["status"] == "not run" and flag in out["reason"]
    assert not (isolated / "runs" / "sandboxes").exists()


@pytest.mark.parametrize("flag", ["web_block_verified", "auth_verified"])
def test_agy_needs_boolean_attestations(flag: str) -> None:
    entry = {"name": "agy", "cli": "agy", "terms_ok": True, "web_block_verified": True,
             "auth_verified": True}
    AntigravityCLI(entry)._check_auth()
    with pytest.raises(NotRunnable, match=flag):
        AntigravityCLI({**entry, flag: "true"})._check_auth()


def test_a_refused_start_keeps_the_published_result(tasks: list[Task], release: Release,
                                                    isolated: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 2026-12-07, pass 3: answers brought back from an isolated worker are scored by a
    cache-only rebuild here without launching anything, and a refused start (no isolation,
    a lapsed login) never replaces a result that holds answers, nor its private rows."""
    t = next(t for t in tasks if t.family == "A" and t.answer_type == "number")
    monkeypatch.setenv("FAKE_CLI_ANSWER", json.dumps({"value": t.reference["value"],
                                                       "unit": t.unit}))
    worker = {"name": "claude-code-cli", "kind": "agent_cli", "cli": "claude", "terms_ok": True,
              "cli_path": fake_bin(isolated, "claude"), "isolation_confirmed": True}
    assert runmod.run_model(worker, "agent_cli", [t], release, "test", "r1")["status"] \
        == "complete"
    here = {k: v for k, v in worker.items() if k != "isolation_confirmed"}

    def never(entry: dict[str, object]) -> object:
        raise AssertionError("a cache-only run must not build the CLI adapter")

    with monkeypatch.context() as m:
        m.setattr(runmod, "build_client", never)
        out = runmod.run_model(here, "agent_cli", [t], release, "test", "r2", cache_only=True)
    assert out["status"] == "complete" and out["summary"]["accuracy"] == 1.0
    published = isolated / "results" / "test" / "claude-code-cli__agent_cli.json"
    rows = isolated / "runs" / "raw" / "test" / "claude-code-cli__agent_cli.jsonl"
    for refused in (here, {**worker, "terms_ok": False}):
        out = runmod.run_model(refused, "agent_cli", [t], release, "test", "r3")
        assert out["status"] == "not run"
        assert json.loads(published.read_text())["n_tasks"] == 1
        assert len(rows.read_text().splitlines()) == 1
        assert (isolated / "runs" / "not_run" / "test" / "claude-code-cli__agent_cli.json"
                ).exists()


def test_agent_task_folder_outside_project(tasks: list[Task], release: Release,
                                           isolated: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    from opiniobench.config import ROOT

    monkeypatch.setenv("FAKE_FORBIDDEN_ROOT", str(ROOT.resolve()))
    t = next(t for t in tasks if t.family == "A")
    entry = {"name": "claude-code-cli", "kind": "agent_cli", "cli": "claude", "terms_ok": True,
             "cli_path": fake_bin(isolated, "claude"), "isolation_confirmed": True}
    out = runmod.run_model(entry, "agent_cli", [t], release, "public", "r1")
    assert out["status"] == "complete", out
    audit = isolated / "runs" / "sandboxes" / "r1" / "claude-code-cli" / t.task_id
    assert (audit / "TASK.md").exists() and (audit / "answer.json").exists()


def test_clean_env_strips_host_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from opiniobench.runner.agent_cli import clean_env

    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_SOCKET", "/tmp/x.sock")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://proxy")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("OPINIOBENCH_PASSPHRASE", "archive-secret")  # loaded from .env
    monkeypatch.setenv("CUSTOM_PROVIDER_KEY", "k2")  # an api_key_env under any name
    monkeypatch.setenv("LC_ALL", "C")
    env = clean_env()
    assert not any(k.startswith(("CLAUDE", "ANTHROPIC", "OPENAI")) for k in env)
    assert "OPINIOBENCH_PASSPHRASE" not in env and "CUSTOM_PROVIDER_KEY" not in env
    assert "PATH" in env and "HOME" in env and env["LC_ALL"] == "C"
    assert clean_env(("CUSTOM_PROVIDER_KEY",))["CUSTOM_PROVIDER_KEY"] == "k2"  # opt-in only


def test_latency_summary_p90_not_below_median() -> None:
    from opiniobench.runner.run import latency_summary

    assert latency_summary([11.2, 3.0]) == {"median": 7.1, "p90": 11.2, "total": 14.2}
    s = latency_summary([float(x) for x in range(1, 11)])
    assert s["median"] == 5.5 and s["p90"] == 9.0
    assert latency_summary([])["median"] is None


def test_quota_errors_are_recognised() -> None:
    from opiniobench.runner.run import QUOTA_ERROR

    assert QUOTA_ERROR.search("Your workspace is out of credits. Add credits to continue.")
    assert QUOTA_ERROR.search("You've hit your usage limit")
    assert not QUOTA_ERROR.search("connection reset by peer")


def test_deal_grouped_order_keeps_deals_together() -> None:
    from types import SimpleNamespace

    from opiniobench.runner.run import deal_grouped_order

    tasks = [SimpleNamespace(task_id=f"T{i}", deal_id=f"D{i % 3}") for i in range(9)]
    order = deal_grouped_order(tasks, "seed")  # type: ignore[arg-type]
    deals = [t.deal_id for t in order]
    runs = [d for i, d in enumerate(deals) if i == 0 or d != deals[i - 1]]
    assert sorted(runs) == ["D0", "D1", "D2"] and len(order) == 9
    assert [t.task_id for t in deal_grouped_order(tasks, "seed")] == [t.task_id for t in order]


def test_context_exceeded_is_recorded_not_retried(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from opiniobench.runner.base import ContextExceeded
    from opiniobench.runner.run import _call

    calls = []

    class Client:
        def answer(self, *a):  # type: ignore[no-untyped-def]
            calls.append(1)
            raise ContextExceeded("prompt is too long: 1,070,000 tokens > 1,000,000 maximum")

    resp, err, _ = _call(Client(), None, None, "document", tmp_path, 3)  # type: ignore[arg-type]
    assert resp is None and str(err).startswith("context_exceeded") and len(calls) == 1


def test_no_spend_scores_cached_answers_only(tasks: list[Task], release: Release,
                                             isolated: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """`ob run --no-spend`: no call; cached answers are scored, the rest are counted as
    unanswered with an honest reason."""
    client = _FlakyClient(cost=1.0)
    client.down = False
    monkeypatch.setattr(runmod, "build_client", lambda entry: client)
    entry = {"name": "nospend", "kind": "api", **PRICES}
    runmod.run_model(entry, "section", tasks[:2], release, "public", "r1", pilot=0, budget=100.0)
    calls = client.calls
    out = runmod.run_model(entry, "section", tasks[:5], release, "public", "r2", pilot=0,
                           cache_only=True)
    assert client.calls == calls  # no new call
    assert out["n_tasks"] == 2 and out["n_unanswered_cache_only"] == 3
    assert out["status"] == "partial" and "cache-only" in out["reason"]


def test_provider_usage_limit_stops_the_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A provider's spend limit (a plain 400, not a rate limit) is a quota error: the
    runner stops at the first one instead of trying every remaining task."""
    from opiniobench.runner.run import QUOTA_ERROR, _call

    class Client:
        def answer(self, *a):  # type: ignore[no-untyped-def]
            raise RuntimeError("Error code: 400 - invalid_request_error: You have reached "
                               "your specified API usage limit")

    _, err, _ = _call(Client(), None, None, "document", tmp_path, 3)  # type: ignore[arg-type]
    assert str(err).startswith("quota:")
    assert QUOTA_ERROR.search("You have reached your specified API usage limit")
