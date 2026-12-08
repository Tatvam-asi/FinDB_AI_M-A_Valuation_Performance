# SPDX-License-Identifier: Apache-2.0
"""Paper skeleton: fill ``<!-- TABLE:name -->`` markers in paper/paper.md from results.

Writes paper/build/paper.md (gitignored; build/fixture/paper/build/ for a fixture build).
Every table is regenerated from the tracked aggregate reports and results, so the paper
never carries a hand-typed number.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from opiniobench import config
from opiniobench.config import PAPER_DIR
from opiniobench.reporting import md_table
from opiniobench.tasks.schema import FAMILY_NAMES

_MARK = re.compile(r"<!-- TABLE:([a-z_]+) -->")


def _json(p: Path) -> dict:
    return json.loads(p.read_text()) if p.exists() else {}


def table_provenance() -> str:
    """One sentence on where the tables come from, read from the same reports and results as
    the tables, so the paper never calls real results synthetic or the reverse. Real and
    fixture inputs together stop the build: no single sentence would be true (review
    2026-12-08)."""
    s = _json(config.REPORTS_DIR / "dataset_stats.json")
    if not s:
        return "No dataset has been built yet: run `ob generate`."
    fixture = bool(s.get("synthetic_fixture"))
    odd = [f.name for f in sorted((config.RESULTS_DIR / "test").glob("*.json"))
           if bool(_json(f).get("synthetic_fixture")) != fixture]
    if odd:
        raise ValueError(
            f"the dataset is a {'fixture' if fixture else 'real'} build but these results are "
            f"not: {odd}; rebuild or remove them before `ob paper`")
    if fixture:
        return ("The tables below come from the **synthetic fixture release** (fictional deals), "
                "not from the DealAssumptions database: rerun the pipeline on a real release.")
    return (f"The tables below are filled by `ob paper` from the tracked reports and results of "
            f"this build ({s.get('total', 0)} tasks from DealAssumptions release "
            f"{s.get('release_version')}).")


def table_dataset() -> str:
    s = _json(config.REPORTS_DIR / "dataset_stats.json")
    if not s:
        return "_(run `ob generate`)_"
    rows = [[f"{f} {n}", *[s["by_family_difficulty"].get(f"{f}/{d}", 0)
                           for d in ("easy", "medium", "hard")], s["by_family"].get(f, 0)]
            for f, n in FAMILY_NAMES.items()]
    rows.append(["Total", "", "", "", s["total"]])
    return md_table(["Family", "Easy", "Medium", "Hard", "Total"], rows)


def table_splits() -> str:
    from opiniobench.loader import current_version

    m = config.RELEASES_DIR / f"v{current_version()}" / "MANIFEST.json"
    if not m.exists():
        return "_(run `ob split`)_"
    st = _json(m)["split_stats"]
    return md_table(["Split", "Tasks", "Deals", "Sectors", "First filing from", "to"],
                    [[k, v["tasks"], v["deals"], v["sectors"], v["first_filing_min"],
                      v["first_filing_max"]] for k, v in st.items()])


def table_solver() -> str:
    text = (config.REPORTS_DIR / "solver_report.md").read_text() if (
        config.REPORTS_DIR / "solver_report.md").exists() else ""
    m = re.search(r"## Residual distribution.*?\n\n(\|.*?)\n\n", text, re.S)
    return m.group(1) if m else "_(run `ob solve`)_"


def table_leaderboard() -> str:
    rows = []
    for f in sorted((config.RESULTS_DIR / "test").glob("*.json")):
        r = json.loads(f.read_text())
        s = r.get("summary") or {}
        b = (r.get("bootstrap") or {}).get("macro_family_accuracy") or {}
        if r["status"] != "complete":
            rows.append([r["model"], r["track"], r["status"], "", "", ""])
            continue
        ci = b.get("ci") or [None, None]
        rows.append([r["model"], r["track"], f"{100 * s['macro_family_accuracy']:.1f}",
                     f"{100 * ci[0]:.1f}–{100 * ci[1]:.1f}", f"{100 * s['accuracy']:.1f}",
                     f"{r.get('cost_usd') or 0:.2f}"])
    rows.sort(key=lambda x: (x[2] in ("not run", "partial", "incomplete"), x[0], x[1]))
    return md_table(["Model", "Track", "Macro %", "95% CI", "Micro %", "Cost $"], rows)


def table_families() -> str:
    rows = []
    for f in sorted((config.RESULTS_DIR / "test").glob("*.json")):
        r = json.loads(f.read_text())
        if r["status"] != "complete":
            continue
        fam = (r.get("summary") or {}).get("by_family") or {}
        rows.append([r["model"], r["track"], *[
            f"{100 * fam[k]['accuracy']:.1f}" if k in fam else "" for k in FAMILY_NAMES]])
    return md_table(["Model", "Track", *FAMILY_NAMES], rows)


def table_taxonomy() -> str:
    a = _json(config.REPORTS_DIR / "analysis.json")
    tax = (a.get("taxonomy") or {}).get("test") or {}
    cats = list(a.get("categories") or {})
    return md_table(["Entry", "Sampled", *cats],
                    [[k, t["sampled_failures"], *[t["counts"].get(c, "") for c in cats]]
                     for k, t in tax.items()]) if tax else "_(run `ob site`)_"


TABLES = {"provenance": table_provenance, "dataset": table_dataset, "splits": table_splits, "solver": table_solver,
          "leaderboard": table_leaderboard, "families": table_families,
          "taxonomy": table_taxonomy}


def build_paper() -> Path:
    src = (PAPER_DIR / "paper.md").read_text()
    missing = [m for m in _MARK.findall(src) if m not in TABLES]
    if missing:
        raise ValueError(f"unknown table markers: {missing}")
    out = _MARK.sub(lambda m: TABLES[m.group(1)](), src)
    dest = config.PAPER_BUILD_DIR / "paper.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(out)
    return dest
