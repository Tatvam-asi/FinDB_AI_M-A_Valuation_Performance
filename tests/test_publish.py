"""Results are published (site, results.json, reports) only through ``publishable``:
legacy reasons that quoted a failure's raw text never reach a public file (review
2026-12-06, round 2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opiniobench import analysis, config, site
from opiniobench.data.release import Release
from opiniobench.runner.run import ISOLATION_REASON, publishable

MARKER = "HELDOUT-EXCERPT-7731"


def legacy(status: str, reason: str, **kw: object) -> dict[str, object]:
    return {"model": "m", "kind": "api", "track": "section", "split": "test", "status": status,
            "reason": reason, "n_tasks": 10, "run_errors": 3, **kw}


def test_runner_reasons_pass_unchanged() -> None:
    for status, reason in [
        ("partial", "budget cap 133.50 USD reached; 3 tasks left unanswered for a later run "
                    "(cached answers are scored)"),
        ("partial", "cache-only run (--no-spend): 4 tasks without a cached answer were not "
                    "sent to the model"),
        ("partial", "budget cap 5.00 USD already reached (committed 5.10, including holds and "
                    "reservations)"),
        ("not run", ISOLATION_REASON), ("not run", "OPENAI_API_KEY is not set"),
        ("not run", "codex 0.174.0 lacks required flags ['--json']; update the CLI"),
    ]:
        assert publishable({"status": status, "reason": reason})["reason"] == reason


def test_legacy_reasons_are_rebuilt_or_withheld() -> None:
    inc = publishable(legacy("incomplete", f"3 of 10 task calls failed (first: parse: {MARKER})"))
    assert inc["reason"] == "3 of 10 task calls failed; rerun to retry them"
    inc = publishable(legacy("incomplete", f"x {MARKER}",
                             run_error_categories={"quota": 1, "skipped_after_quota": 2}))
    assert inc["reason"] == ("3 of 10 task calls failed (quota: 1, skipped_after_quota: 2); "
                             "rerun to retry them")
    part = publishable(legacy("partial", f"budget cap 1.00 USD reached {MARKER}"))
    assert MARKER not in part["reason"] and "withheld" in part["reason"]
    bad_cat = publishable(legacy("incomplete", "x", run_error_categories={MARKER: 1}))
    assert MARKER not in bad_cat["reason"]


def test_site_build_never_republishes_legacy_text(release: Release, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    results = tmp_path / "results" / "test"
    results.mkdir(parents=True)
    (results / "m__section.json").write_text(json.dumps(
        legacy("incomplete", f"3 of 10 task calls failed (first: {MARKER})")))
    (results / "n__section.json").write_text(json.dumps(
        legacy("partial", f"stopped: {MARKER}", model="n")))
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(analysis, "taxonomy", lambda rel, split: {})
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(config, "SITE_DIR", tmp_path / "site")
    (tmp_path / "reports").mkdir()
    index = site.build_site(release)
    for f in (index, index.parent / "results.json", tmp_path / "reports" / "analysis.json",
              tmp_path / "reports" / "analysis.md"):
        assert f.exists() and MARKER not in f.read_text(), f
