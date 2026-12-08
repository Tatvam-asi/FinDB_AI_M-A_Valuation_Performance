# SPDX-License-Identifier: Apache-2.0
"""Phase 3: temporal, deal-level splits.

* A deal whose earliest filing date is after the held-out cutoff goes only to test.
* Pre-cutoff deals are assigned whole to public, then validation, the rest to test.
  Among seeded shuffles, the assignment that covers the most task families in public and
  validation and lands closest to the size targets is chosen (deterministic).
* Assignments are pinned in ``config/split_ledger.json``: once a deal has a split it keeps
  it in every later build, so regenerating tasks never moves a public (seen) deal into
  test. Only deals not in the ledger are assigned by the search above.
"""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from opiniobench.config import CONFIG_DIR, settings
from opiniobench.locking import locked, write_atomic
from opiniobench.tasks.schema import Task

SPLITS = ("public", "validation", "test")
LEDGER = CONFIG_DIR / "split_ledger.json"
LEDGER_NOTE = ("Pinned deal-level split assignment (DECISIONS D20). A deal listed here keeps its "
               "split in every later build; `ob split` adds new deals and never moves one. "
               "Deals shown to a model or committed in a public split stay public.")


def load_ledger(path: Path = LEDGER) -> dict[str, str]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    out: dict[str, str] = {}
    for sp in SPLITS:
        for d in data.get(sp, []):
            if out.setdefault(d, sp) != sp:
                raise ValueError(f"split ledger pins deal {d} to two splits")
    return out


class LedgerConflict(RuntimeError):
    """A plan disagrees with a pin saved meanwhile (another build pinned the deal)."""


def save_ledger(deal_split: dict[str, str], path: Path = LEDGER) -> None:
    """Add new assignments, atomically. An existing pin is never changed: a plan that
    disagrees with one raises LedgerConflict and nothing is written. Call it under
    ``locked(path)`` together with planning and packaging (``ob split``)."""
    current = load_ledger(path)
    conflicts = sorted(d for d, sp in deal_split.items() if current.get(d, sp) != sp)
    if conflicts:
        raise LedgerConflict(f"the split ledger pins {len(conflicts)} deals differently from "
                             f"this plan (first: {conflicts[0]}); rerun `ob split`")
    merged = {**deal_split, **current}
    data: dict[str, Any] = {"_note": LEDGER_NOTE}
    for sp in SPLITS:
        data[sp] = sorted(d for d, s in merged.items() if s == sp)
    write_atomic(path, json.dumps(data, indent=1) + "\n")


@dataclass
class SplitPlan:
    deal_split: dict[str, str]
    targets: dict[str, int]
    cutoff: date
    seed_used: int
    pinned: int = 0


def targets(total: int) -> dict[str, int]:
    s = settings()
    pub = min(int(s.get("splits", "public_target_tasks", 50)),
              math.ceil(float(s.get("splits", "public_max_share", 0.15)) * total))
    val = min(int(s.get("splits", "validation_target_tasks", 150)),
              math.ceil(float(s.get("splits", "validation_max_share", 0.35)) * total))
    return {"public": pub, "validation": val}


def plan_splits(tasks: list[Task], tries: int = 200,
                pinned: dict[str, str] | None = None) -> SplitPlan:
    """``pinned`` maps deal ids to fixed splits (default: the ledger)."""
    s = settings()
    cutoff = s.cutoff
    by_deal: dict[str, list[Task]] = defaultdict(list)
    for t in tasks:
        by_deal[t.deal_id].append(t)
    first = {d: min(t.first_filing_date for t in ts) for d, ts in by_deal.items()}
    pins = {d: sp for d, sp in (load_ledger() if pinned is None else pinned).items()
            if d in by_deal}
    for d, sp in pins.items():
        if sp not in SPLITS:
            raise ValueError(f"unknown split {sp!r} for pinned deal {d}")
        if first[d] > cutoff and sp != "test":
            raise ValueError(f"pinned deal {d} is after the held-out cutoff but not in test")
    pinned_n = {sp: sum(len(by_deal[d]) for d, x in pins.items() if x == sp)
                for sp in ("public", "validation")}
    held = sorted(d for d in by_deal if d not in pins and first[d] > cutoff)
    pool = sorted(d for d in by_deal if d not in pins and first[d] <= cutoff)
    tg = targets(len(tasks))
    base_seed = int(s.get("splits", "seed", 0))
    best: tuple[tuple[Any, ...], dict[str, str], int] | None = None
    for k in range(tries):
        rng = random.Random(base_seed + k)
        order = pool[:]
        rng.shuffle(order)
        assign: dict[str, str] = {**pins, **{d: "test" for d in held}}
        counts = dict(pinned_n)
        for d in order:
            n = len(by_deal[d])
            if counts["public"] < tg["public"] and counts["public"] + n <= tg["public"] * 1.5:
                assign[d], counts["public"] = "public", counts["public"] + n
            elif (counts["validation"] < tg["validation"]
                  and counts["validation"] + n <= tg["validation"] * 1.5):
                assign[d], counts["validation"] = "validation", counts["validation"] + n
            else:
                assign[d] = "test"

        def fams(split: str, assign: dict[str, str] = assign) -> int:
            return len({t.family for d, sp in assign.items() if sp == split for t in by_deal[d]})

        score = (fams("public"), fams("validation"), fams("test"),
                 -abs(counts["public"] - tg["public"]),
                 -abs(counts["validation"] - tg["validation"]))
        if best is None or score > best[0]:
            best = (score, assign, base_seed + k)
    assert best is not None
    return SplitPlan(deal_split=best[1], targets=tg, cutoff=cutoff, seed_used=best[2],
                     pinned=len(pins))


def apply_plan(tasks: list[Task], plan: SplitPlan) -> dict[str, list[Task]]:
    out: dict[str, list[Task]] = {s: [] for s in SPLITS}
    for t in tasks:
        sp = plan.deal_split[t.deal_id]
        out[sp].append(t.model_copy(update={"split": sp}))
    return out


def plan_pin_publish(tasks: list[Task], publish: Callable[[SplitPlan, dict[str, list[Task]]], Any],
                     path: Path = LEDGER, pin: bool = True
                     ) -> tuple[SplitPlan, dict[str, list[Task]], Any]:
    """Plan, pin and publish as one step under the ledger's file lock, so another build
    cannot pin a deal in between and the published split files always agree with the
    saved ledger. ``publish(plan, splits)`` writes the split files. Raises ValueError on a
    failed split check and LedgerConflict when the ledger disagrees with the plan."""
    with locked(path):
        plan = plan_splits(tasks, pinned=load_ledger(path))
        splits = apply_plan(tasks, plan)
        problems = check_disjoint(splits, plan.cutoff)
        if problems:
            raise ValueError("split check failed: " + "; ".join(problems))
        if pin:
            save_ledger(plan.deal_split, path)
            pins = load_ledger(path)
            moved = sorted(d for d, sp in plan.deal_split.items() if pins.get(d) != sp)
            if moved:
                raise LedgerConflict(f"saved ledger disagrees with the plan: {moved[:3]}")
        return plan, splits, publish(plan, splits)


def check_disjoint(splits: dict[str, list[Task]], cutoff: date) -> list[str]:
    """Problems: a deal in two splits, or a post-cutoff deal outside test."""
    problems = []
    seen: dict[str, str] = {}
    for sp, ts in splits.items():
        for t in ts:
            if seen.setdefault(t.deal_id, sp) != sp:
                problems.append(f"deal {t.deal_id} in {seen[t.deal_id]} and {sp}")
            if t.first_filing_date > cutoff and sp != "test":
                problems.append(f"post-cutoff deal {t.deal_id} in {sp}")
    return sorted(set(problems))


def split_stats(splits: dict[str, list[Task]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for sp, ts in splits.items():
        dates = [t.first_filing_date for t in ts]
        fam: dict[str, int] = defaultdict(int)
        diff: dict[str, int] = defaultdict(int)
        for t in ts:
            fam[t.family] += 1
            diff[t.difficulty] += 1
        out[sp] = dict(
            tasks=len(ts), deals=len({t.deal_id for t in ts}), by_family=dict(sorted(fam.items())),
            by_difficulty=dict(diff), first_filing_min=str(min(dates)) if dates else None,
            first_filing_max=str(max(dates)) if dates else None,
            sectors=len({t.sector for t in ts}),
        )
    return out
