"""``ob build-all`` on the synthetic fixture release (final review 2026-12-08, finding 3)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from opiniobench import config
from opiniobench.cli import app
from opiniobench.runner import run as runmod

# Every shipped output folder, plus the files a build could rewrite next to them.
_SHIPPED = [*config.SHIPPED.values(), config.CONFIG_DIR / "split_ledger.json"]


def _snapshot() -> dict[str, str]:
    out = {}
    for top in _SHIPPED:
        for p in sorted([top] if top.is_file() else top.rglob("*") if top.exists() else []):
            if p.is_file():
                out[str(p.relative_to(config.ROOT))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_a_fixture_build_leaves_the_shipped_files_byte_identical(
        fixture_release_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A synthetic build writes under its own output folder; the shipped public split,
    results, reports and every other shipped output keep their bytes."""
    for name, path in {**config.SHIPPED, "OUTPUT_BASE": config.ROOT}.items():
        monkeypatch.setattr(config, name, path)  # restored after the test
    fixture_out = tmp_path / "fixture"
    monkeypatch.setattr(config, "FIXTURE_OUTPUT_DIR", fixture_out)
    shared = tmp_path / "shared_runs"  # stands in for runs/: cache and spend ledger
    monkeypatch.setattr(runmod, "RUNS_DIR", shared)
    monkeypatch.setattr(runmod, "LEDGER", shared / "ledger.json")
    monkeypatch.setattr(config, "load_dotenv", lambda path=None: [])  # no API keys
    monkeypatch.setenv("OPINIOBENCH_PASSPHRASE", "fixture-test")
    before = _snapshot()
    assert any(k.startswith("dataset/public/") for k in before)
    assert any(k.startswith("results/test/") for k in before)

    out = CliRunner().invoke(app, ["build-all", "--release", str(fixture_release_path)])
    assert out.exit_code == 0, out.output

    assert _snapshot() == before
    with (fixture_out / "dataset" / "public" / "opiniobench_public.jsonl").open() as fh:
        assert json.loads(fh.readline())["synthetic_fixture"] is True
    assert json.loads((fixture_out / "reports" / "dataset_stats.json").read_text())[
        "synthetic_fixture"] is True
    results = sorted((fixture_out / "results" / "test").glob("*.json"))
    assert results and all(json.loads(f.read_text())["synthetic_fixture"] for f in results)
    assert (fixture_out / "site" / "build" / "index.html").exists()
    assert "synthetic fixture" in (fixture_out / "paper" / "build" / "paper.md").read_text()
    assert (fixture_out / "review" / "responses_template.csv").exists()
    assert (fixture_out / "runs" / "raw").is_dir() and not (shared / "raw").exists()


def test_fixture_tasks_never_go_to_the_shipped_public_split(
        monkeypatch: pytest.MonkeyPatch) -> None:
    from opiniobench.packaging import package

    monkeypatch.setattr(config, "PUBLIC_DIR", config.SHIPPED["PUBLIC_DIR"])
    with pytest.raises(ValueError, match="never written over the shipped"):
        package({}, {}, {"synthetic_fixture": True})


def test_the_outputs_follow_the_release() -> None:
    assert config.OUTPUT_BASE == config.ROOT
    try:
        assert config.use_outputs(True) == config.FIXTURE_OUTPUT_DIR
        assert config.PUBLIC_DIR == config.FIXTURE_OUTPUT_DIR / "dataset" / "public"
        assert not config.is_shipped(config.RESULTS_DIR)
    finally:
        config.use_outputs(False)
    assert config.is_shipped(config.PUBLIC_DIR) and config.is_shipped(config.RESULTS_DIR)


def test_one_check_tells_fixture_from_real_for_every_command(
        fixture_release_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-review 2026-12-08: a fixture release without its manifest is still synthetic (its
    metadata says so) for the commands that read a build as for those that open the
    release, so `ob split` cannot send its tasks to the shipped folders."""
    import shutil

    from opiniobench import cli
    from opiniobench.data.release import Release, release_is_synthetic

    bare = tmp_path / "release"
    shutil.copytree(fixture_release_path, bare)
    (bare / "manifest.json").unlink()
    for name, path in {**config.SHIPPED, "OUTPUT_BASE": config.ROOT}.items():
        monkeypatch.setattr(config, name, path)
    out = tmp_path / "fixture"
    monkeypatch.setattr(config, "FIXTURE_OUTPUT_DIR", out)
    assert Release.open(bare).is_fixture and release_is_synthetic(bare)
    cli._outputs_for(str(bare))  # what split, review and paper call
    assert out == config.OUTPUT_BASE and not config.is_shipped(config.PUBLIC_DIR)
