from __future__ import annotations

from pathlib import Path

import pytest

from opiniobench import config
from opiniobench.config import PAPER_DIR
from opiniobench.data.release import Release
from opiniobench.paper import _MARK, TABLES
from opiniobench.review import stratified_sample
from opiniobench.tasks.build import build_tasks


def test_review_sample_is_stratified(release: Release, tmp_path_factory: pytest.TempPathFactory) -> None:
    tasks = build_tasks(release, tmp_path_factory.mktemp("b"))[0]
    sample = stratified_sample(tasks)
    strata = {(t.family, t.difficulty) for t in tasks}
    assert {(t.family, t.difficulty) for t in sample} == strata
    assert 0.10 * len(tasks) <= len(sample) <= 0.10 * len(tasks) + len(strata)
    assert stratified_sample(tasks) == sample  # deterministic


def test_paper_markers_known() -> None:
    markers = _MARK.findall((PAPER_DIR / "paper.md").read_text())
    assert markers and set(markers) <= set(TABLES)


def test_the_paper_states_where_its_tables_come_from(tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """The status line is generated from the same reports and results as the tables: a real
    build is never called synthetic, nor a fixture build real (review 2026-12-08)."""
    import json

    from opiniobench import paper

    (tmp_path / "reports").mkdir()
    (tmp_path / "results" / "test").mkdir(parents=True)
    stats = tmp_path / "reports" / "dataset_stats.json"
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    assert "run `ob generate`" in paper.table_provenance()
    stats.write_text(json.dumps({"total": 593, "release_version": "0.2.0",
                                 "synthetic_fixture": False}))
    real = paper.table_provenance()
    assert "593 tasks from DealAssumptions release 0.2.0" in real and "fixture" not in real
    result = tmp_path / "results" / "test" / "m.json"
    result.write_text(json.dumps({"synthetic_fixture": False, "status": "complete"}))
    assert paper.table_provenance() == real
    # a leftover fixture row next to real scores stops the build (re-review 2026-12-08)
    result.write_text(json.dumps({"synthetic_fixture": True, "status": "not run"}))
    with pytest.raises(ValueError, match=r"real build but these results are not: \['m.json'\]"):
        paper.table_provenance()
    stats.write_text(json.dumps({"total": 9, "synthetic_fixture": True}))
    assert "synthetic fixture" in paper.table_provenance()
    result.unlink()
    assert "synthetic fixture" in paper.table_provenance()
    result.write_text(json.dumps({"synthetic_fixture": False}))
    with pytest.raises(ValueError, match="fixture build"):
        paper.table_provenance()
    src = (PAPER_DIR / "paper.md").read_text()
    assert "<!-- TABLE:provenance -->" in src and "synthetic fixture" not in src.lower()
