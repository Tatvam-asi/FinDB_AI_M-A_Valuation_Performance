from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from opiniobench.data.release import Release
from opiniobench.tasks.build import build_tasks
from opiniobench.tasks.schema import Task
from opiniobench.tasks.verify import verify_task


@pytest.fixture(scope="module")
def built(release: Release, tmp_path_factory: pytest.TempPathFactory) -> tuple[list[Task], list, dict]:
    return build_tasks(release, tmp_path_factory.mktemp("build"))


def test_every_task_verifies_and_has_evidence(built: tuple) -> None:
    tasks, _, stats = built
    assert stats["tasks_without_evidence"] == 0
    assert all(verify_task(t) is None for t in tasks)
    assert len({t.task_id for t in tasks}) == len(tasks)


def test_all_families_present(built: tuple) -> None:
    tasks, _, _ = built
    assert {t.family for t in tasks} == set("ABCDEFG")


def test_no_task_uses_excluded_rows(built: tuple, release: Release) -> None:
    tasks, _, _ = built
    for t in tasks:
        for e in t.evidence:
            assert release.row_exclusion(e.table, e.row_id) is None, (t.task_id, e.row_id)


def test_planted_drops_logged(built: tuple) -> None:
    _, drops, _ = built
    reasons = {(d.family, d.reason.split(":")[0]) for d in drops}
    assert ("C", "miss") in reasons
    assert ("C", "excluded") in reasons
    assert ("C", "underspecified") in reasons
    assert ("E", "incomplete_analysis_set") in reasons


def test_questions_fully_rendered(built: tuple) -> None:
    tasks, _, _ = built
    for t in tasks:
        assert "{" not in t.question and "}" not in t.question


def test_c_task_tolerance_covers_residual(built: tuple) -> None:
    tasks, _, _ = built
    for t in (t for t in tasks if t.family == "C"):
        for end in ("low", "high"):
            solver = t.reference[f"solver_{end}"]
            assert abs(solver - t.reference[end]) / t.reference[end] <= t.tolerance.relative


def test_deterministic(release: Release, tmp_path: Path) -> None:
    a, _, _ = build_tasks(release, tmp_path / "a")
    b, _, _ = build_tasks(release, tmp_path / "b")
    assert [json.loads(t.model_dump_json()) for t in a] == [json.loads(t.model_dump_json()) for t in b]


def test_verify_catches_tampering(built: tuple) -> None:
    tasks, _, _ = built
    d = next(t for t in tasks if t.family == "D").model_copy(deep=True)
    d.reference["value"] *= 1.01
    assert verify_task(d) == "computed_mismatch"
    c = next(t for t in tasks if t.family == "C").model_copy(deep=True)
    c.reference["low"] *= 1.2
    assert (verify_task(c) or "").startswith("solver_outside_tolerance")


def test_non_target_rows_and_missing_dates_dropped(fixture_release_path: Path,
                                                   tmp_path: Path) -> None:
    """Review M2 and M6: acquirer rows and undated deals never become tasks."""
    rel = Release.open(fixture_release_path)
    dcf = next(d for d in rel.rows("dcf_assumptions") if d["deal_id"].startswith("DA-9900001"))
    dcf["subject_entity"] = "acquirer"
    deal = next(d for d in rel.rows("deals") if d["deal_id"].startswith("DA-9900002"))
    deal["first_filing_date"] = None
    for f in rel.rows("filings"):
        if f["deal_id"] == deal["deal_id"]:
            f["filed_date"] = None
    tasks, drops, _ = build_tasks(rel, tmp_path / "b")
    assert not any(e.row_id == dcf["dcf_id"] for t in tasks for e in t.evidence)
    assert any(d.reason.startswith("non_target_subject") for d in drops)
    assert not any(t.deal_id == deal["deal_id"] for t in tasks)
    assert any(d.reason == "no_filing_date" for d in drops)


def test_levered_dcf_not_reproduced(fixture_release_path: Path) -> None:
    from opiniobench.solvers.fit import reproduce

    rel = Release.open(fixture_release_path)
    view = rel.deal_view(next(d for d in rel.deal_ids() if d.startswith("DA-9900001")))
    dcf = dict(view.dcfs[0], rate_type="cost_of_equity")
    assert reproduce(rel, view, dcf).reason.startswith("levered_dcf_not_supported")


def test_verify_requires_exact_stated_inputs_and_recomputes_e(built: tuple) -> None:
    tasks, _, _ = built
    c = next(t for t in tasks if t.family == "C").model_copy(deep=True)
    c.inputs["dcf"]["cash_flows"][0] += 0.04  # solver input no longer printed in the prompt
    c.reference["solver_low"] = c.reference["solver_low"]  # keep the rest unchanged
    assert (verify_task(c) or "").startswith(("input_not_stated_exactly", "solver_"))
    c = next(t for t in tasks if t.family == "C").model_copy(deep=True)
    c.stated_inputs = "\n".join(line for line in c.stated_inputs.splitlines()
                                 if "diluted shares" not in line)
    assert (verify_task(c) or "").startswith("input_not_stated_exactly")
    e = next(t for t in tasks if t.subtype == "dcf_contains_price").model_copy(deep=True)
    e.reference["value"] = not e.reference["value"]
    assert verify_task(e) == "e_recompute_mismatch"


def test_e_booleans_balanced_and_no_dcf_in_price_vs_range(built: tuple) -> None:
    tasks, drops, _ = built
    bools = [t.reference["value"] for t in tasks if t.answer_type == "boolean"]
    assert 0.3 <= sum(bools) / len(bools) <= 0.7
    assert any(d.reason == "dcf_range_is_c_answer" for d in drops)
    for t in (t for t in tasks if t.subtype == "price_vs_range"):
        assert not any(e.table == "dcf_assumptions" for e in t.evidence)


def test_hard_tier_tasks_verify_and_hide_answers(built: tuple, release: Release,
                                                  tmp_path: Path) -> None:
    """Family G: inputs are not stated, the answer is recomputable, and any written form
    of the answer is blanked out of the material the model sees."""
    from opiniobench.runner.agent_cli import prepare_workdir
    from opiniobench.runner.prompts import material, render
    from opiniobench.tasks.hard_tier import answer_forms, answer_matches, form_pattern

    tasks, _, _ = built
    g = [t for t in tasks if t.family == "G"]
    assert g, "fixtures should yield hard-tier tasks"
    assert any(t.inputs["redact"] for t in g), "fixtures should exercise the blanking"
    for i, t in enumerate(g):
        assert verify_task(t) is None
        assert t.stated_inputs is None and t.difficulty == "hard"
        wd = tmp_path / f"agent{i}"
        prepare_workdir(t, release, wd)
        rendered = {"section": render(t, release, "section")[1],
                    "document": render(t, release, "document")[1],
                    "agent_cli": (wd / "filing.txt").read_text() + (wd / "TASK.md").read_text()}
        for track, text in rendered.items():  # every track, every written variant
            for form in answer_forms(t.reference["value"], t.unit):
                assert not form_pattern(form).search(text), (t.task_id, track, form)
            assert not answer_matches(text, t.reference["value"], t.unit), (t.task_id, track)
            flat = " ".join(text.split())
            for e in t.evidence:  # the inputs stay visible
                assert " ".join(e.quote.split()) in flat, (t.task_id, track, e.quote)
        assert material(t, release, "document") in rendered["document"]


def test_hard_tier_recompute_kinds() -> None:
    from opiniobench.tasks.hard_tier import recompute

    assert recompute({"kind": "cagr", "start": 100, "end": 121, "years": 2}) == pytest.approx(10.0)
    assert recompute({"kind": "position_pct", "price": 15, "low": 10, "high": 20}) == 50.0
    assert recompute({"kind": "unaffected", "price": 13, "premium": 30}) == pytest.approx(10.0)
    assert recompute({"kind": "share_pct", "part": 3, "whole": 30}) == pytest.approx(10.0)


def test_review_fix_helpers() -> None:
    """Fixes from the 2026-11-18 review: labels, wording, fee totals."""
    from opiniobench.tasks.generate import _polish, clean_label, mentions_additional_fee

    assert clean_label("Unlevered Free Cash Flow﻿(4)", metric=True) == (
        "Unlevered Free Cash Flow")
    assert clean_label("Adjusted EBITDA 1", metric=True) == "Adjusted EBITDA"
    assert clean_label("Case 1") == "Case 1"  # a trailing digit is part of a case name
    assert clean_label(" of Leerink Partners") == " of Leerink Partners"
    assert clean_label("Slate Medicines, Inc.") == "Slate Medicines, Inc."
    assert _polish("of Stardust Power Inc.. in") == "of Stardust Power Inc. in"
    assert _polish("RBC Capital Markets's analysis") == "RBC Capital Markets' analysis"
    assert mentions_additional_fee(
        "KBCM will receive a total fee of approximately $5.3 million. In addition, a $1.5 "
        "million fee is payable in connection with the delivery of its opinion.")
    assert not mentions_additional_fee(
        "Goldman will receive a fee of $20 million. In addition, the Company has agreed to "
        "reimburse Goldman's expenses, including fees of counsel up to $50,000.")
    assert not mentions_additional_fee("Lazard will receive an aggregate fee of $12 million.")


def test_review_exclusions_are_hashed(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from opiniobench.tasks import generate as g

    tracked = tmp_path / "review_exclusions.txt"
    tracked.write_text(f"# comment\n{g.task_id_hash('OB-A-0000000001')} ai_review:task_clear\n")
    responses = tmp_path / "responses.csv"
    responses.write_text(
        "task_id,family,task_clear (yes/no),answer_correct (yes/no),realistic (yes/no)\n"
        "OB-A-0000000002,A,yes,no,yes\nOB-A-0000000003,A,yes,yes,yes\n")
    monkeypatch.setattr(g, "REVIEW_EXCLUSIONS", tracked)
    monkeypatch.setattr(g, "REVIEW_RESPONSES", responses)
    ex = g.review_exclusions()
    assert ex == {g.task_id_hash("OB-A-0000000001"): "ai_review:task_clear",
                  g.task_id_hash("OB-A-0000000002"): "review:answer_correct"}
    # the tracked file names no task id in clear text
    assert "OB-" not in (g.CONFIG_DIR / "review_exclusions.txt").read_text()


def test_review_round2_helpers() -> None:
    from opiniobench.tasks.generate import _USD_RANGE, _name_tokens, clean_label, clean_name
    from opiniobench.tasks.hard_tier import CAGR_MAX_PEAK, CAGR_MIN_BASE

    assert "opi" in _name_tokens("Office Properties Income Trust")  # ticker-like acronym
    assert "ltm" not in _name_tokens("Lazard Tower Management")  # finance abbreviation
    assert clean_name("Modine Manufacturing Company’s (“Modine”) Performance Technologies "
                      "business") == ("Modine Manufacturing Company’s Performance "
                                      "Technologies business")
    assert clean_label("Revenue ($ in millions)", metric=True) == "Revenue"
    quote = "LTM $47.75–58.50 and 2022E $51.00 to $62.50"
    assert len({m.groups() for m in _USD_RANGE.finditer(quote)}) == 2
    assert CAGR_MIN_BASE == 0.10 and CAGR_MAX_PEAK == 1.5


def test_model_miss_audit_rules() -> None:
    """Rules from auditing the Claude API misses (2026-11-19)."""
    from opiniobench.tasks.generate import mentions_additional_fee

    assert mentions_additional_fee(
        "MEI agreed to pay Torreya a fee for its services, including $500,000 of warrants "
        "upon execution of the engagement, and $2.2 million for the strategic transaction.")


def test_cap_is_stable_when_a_candidate_goes() -> None:
    """D23: removing one candidate must not reshuffle the other kept tasks."""
    from opiniobench.tasks.generate import Generated, _cap

    class T:  # minimal stand-in with the fields _cap reads
        def __init__(self, i: int, sub: str) -> None:
            self.task_id, self.subtype, self.family, self.deal_id = f"OB-G-{i:010d}", sub, "G", "D"

    pool = [T(i, s) for i, s in enumerate(["a", "a", "b", "b", "c", "c", "d"])]
    kept = _cap(pool, 3, 7, Generated())  # type: ignore[arg-type]
    gone = kept[0]
    again = _cap([t for t in pool if t is not gone], 3, 7, Generated())  # type: ignore[arg-type]
    assert set(kept) - {gone} <= set(again)  # the other two stay


def test_miss_audit_round2_rules() -> None:
    from opiniobench.tasks.generate import _PER_UNIT, range_is_one_phrase

    assert not range_is_one_phrase(
        ["a perpetual growth rate of (5.0%) for Pylarify and perpetual growth rates ranging "
         "from 4.0% to 4.5% excluding Pylarify"], -5.0, 4.5)
    assert range_is_one_phrase(["growth rates ranging from (1.0%) to 1.0%"], -1.0, 1.0)
    assert _PER_UNIT.search("WCS (CAD$/bbl)") and not _PER_UNIT.search("Adjusted EBITDA")


def test_redaction_matches_whole_numbers_only() -> None:
    from opiniobench.tasks.hard_tier import recompute, redact_forms

    text = "an 18.0x multiple, 8.0x at the low end; fees of $10 million and $0 million"
    out = redact_forms(text, ["8.0x", "0 million"])
    assert "18.0x" in out and "$10 million" in out and out.count("[...]") == 2
    assert recompute({"kind": "sum", "values": [1.5, -0.5, 2.0]}) == 3.0
    assert round(recompute({"kind": "avg_premium", "price": 11.0,
                            "ranges": [[8.0, 12.0], [9.0, 11.0]]}) or 0, 6) == 10.0
    assert recompute({"kind": "ev_minus_equity", "ev": [100.0, 140.0],
                      "equity": [80.0, 120.0]}) == 20.0


def test_subject_is_other_ignores_generic_names_and_tickers() -> None:
    from types import SimpleNamespace

    from opiniobench.tasks.generate import subject_is_other

    ctx = SimpleNamespace(view=SimpleNamespace(deal={"target_name": "First Bancshares of Texas"}))
    assert subject_is_other(ctx, "Lone Star")  # type: ignore[arg-type]
    for name in ("the Company", "FBT", "First Bancshares", "Partnership", None):
        assert not subject_is_other(ctx, name)  # type: ignore[arg-type]


def test_review_2026_11_20_rules() -> None:
    from opiniobench.tasks.generate import _usd, clean_label, document_name, single_fiscal_year

    for ok in ("2025E", "FY2026", "CY 2027", "2028", "Fiscal Year 2024E", "FY23", "‘26E"):
        assert single_fiscal_year(ok), ok
    for bad in ("2H 2025E", "1H-2025", "Q3 2024", "2028E – 2067E", "2026 through 2030",
                "Cumulative 2028E-2067E", "12 month period", "2026 (Inorganic Growth Target)"):
        assert not single_fiscal_year(bad), bad
    assert document_name("DEFM14C") == "information statement"
    assert document_name("SC 14D9/A") == "Schedule 14D-9"
    assert document_name("424B3") == "proxy statement/prospectus"
    assert document_name("DEFM14A") == "proxy statement"
    assert _usd(14.5) == "$14.50" and _usd(9.6) == "$9.60" and _usd(1.2345) == "$1.2345"
    assert clean_label("Unlevered Free Cash Flows (calculated by Centerview)") == (
        "Unlevered Free Cash Flows")


# ---- review 2026-12-06, finding 5: the gate checks every calculation family ------------


def test_verify_checks_stated_inputs_of_d_and_f(built: tuple) -> None:
    from opiniobench.tasks.generate import _num
    from opiniobench.tasks.verify import _stated

    tasks, _, _ = built
    d = next(t for t in tasks if t.subtype.startswith("ev_multiple")).model_copy(deep=True)
    shown = _num(d.inputs["denominator"])
    assert shown in d.stated_inputs
    d.stated_inputs = d.stated_inputs.replace(shown, "0")  # the prompt disagrees with the key
    assert (verify_task(d) or "").startswith("input_not_stated_exactly")
    d.inputs["denominator"] = 0
    assert verify_task(d) == "zero_denominator"
    f = next(t for t in tasks if t.family == "F").model_copy(deep=True)
    f.stated_inputs = "\n".join(line for line in f.stated_inputs.splitlines()
                                 if "Discount rates" not in line)
    assert (verify_task(f) or "").startswith("input_not_stated_exactly")
    f.stated_inputs = None
    assert verify_task(f) == "no_stated_inputs"
    # whole numbers only: "12" does not state 2, "$1,234.50" states 1234.5
    assert not _stated("deal price $12.00 per share", 2.0)
    assert _stated("deal price $1,234.50 per share", 1234.5)
    assert _stated("2026E -12.5", -12.5) and not _stated("2026E -12.5", 12.5)


def test_verify_checks_every_dcf_operand_and_the_f_change(built: tuple) -> None:
    """Round 2 of the review: the stub-period fraction, other equity adjustments and the
    sensitivity (quantity, direction, amount, from and to) must be stated as the solver
    applies them."""
    tasks, _, _ = built
    fs = [t for t in tasks if t.family == "F"]
    assert fs and all(verify_task(t) is None for t in fs)
    f = fs[0].model_copy(deep=True)
    f.inputs["dcf"]["first_period_fraction"] = 0.4123287671
    assert (verify_task(f) or "").startswith(("input_not_stated_exactly", "sensitivity_"))
    f = fs[0].model_copy(deep=True)
    f.inputs["dcf"]["other_adjustments"] = 17.5
    assert verify_task(f) is not None  # neither the key nor the prompt has it
    rate = next(t for t in fs if t.inputs["change"] == "discount_rate"
                and t.inputs["amount"] > 0).model_copy(deep=True)
    rate.question = rate.question.replace("increase the discount rate",
                                          "decrease the discount rate")
    assert verify_task(rate) == "f_change_mismatch"
    rate = next(t for t in fs if t.inputs["change"] == "discount_rate"
                and t.inputs["amount"] > 0).model_copy(deep=True)
    rate.question = rate.question.replace("by 1.0 percentage point", "by 2.0 percentage points")
    assert verify_task(rate) == "f_change_mismatch"
    rate = next(t for t in fs if t.inputs["change"] == "discount_rate").model_copy(deep=True)
    rate.question = re.sub(r"\(from [^)]*\)", "", rate.question)
    assert verify_task(rate) == "f_change_not_stated"


def test_stub_fraction_is_stated_as_the_solver_uses_it() -> None:
    from opiniobench.tasks.verify import _input_numbers, _stated

    line = "- The valuation date falls inside fiscal 2025: count 0.4123287671 of the 2025E"
    assert _stated(line, 0.4123287671) and not _stated(line.replace("0.4123287671", "0.4123"),
                                                       0.4123287671)
    d = {"cash_flows": [1.0], "discount_rates": [9.0, 10.0], "terminal_params": [2.0, 3.0],
         "diluted_shares": 5.0, "terminal_metric": None, "level": "equity", "net_debt": 0.0,
         "first_period_fraction": 0.5, "other_adjustments": -3.25}
    assert {0.5, -3.25} <= set(_input_numbers({"dcf": d}))


def test_d_multiples_use_single_fiscal_years_only(fixture_release_path: Path,
                                                  tmp_path: Path) -> None:
    """A cumulative column ("2026E - 2030E") is not that year's EBITDA or EPS."""
    rel = Release.open(fixture_release_path)
    tasks, _, _ = build_tasks(rel, tmp_path / "a")
    used = {e.row_id for t in tasks if t.subtype.startswith(("ev_multiple", "pe"))
            for e in t.evidence if e.table == "projections"}
    assert used
    for p in rel.rows("projections"):
        if p["projection_id"] in used:
            y = str(p["fiscal_period"])[:4]
            p["fiscal_period"] = f"{y}E - {int(y) + 4}E"
    tasks, _, _ = build_tasks(rel, tmp_path / "b")
    assert not any(e.row_id in used for t in tasks if t.family == "D" for e in t.evidence
                   if e.table == "projections")


# ---- review 2026-12-06, finding 6: written variants of hard-tier answers ----------------


def test_answer_variants_are_found_and_hidden() -> None:
    from opiniobench.tasks.hard_tier import answer_matches, hide_answer, redact_forms

    text = ("An 8x multiple (8.0X at the low end, 8.0 times later; 18.0x elsewhere); a 25% "
            "premium (25 percent; 125% is not it); $100mm of debt; a $1.2 billion value; "
            "1,200 million; 2.5% spread or 250 basis points.")

    def found(v: float, unit: str) -> list[str]:
        return [m.group(0) for m in answer_matches(text, v, unit)]  # type: ignore[arg-type]

    assert found(8.0, "multiple") == ["8x", "8.0X", "8.0 times"]
    assert found(25.0, "percent") == ["25%", "25 percent"]
    assert found(100.0, "usd_millions") == ["$100mm"]
    assert sorted(found(1200.0, "usd_millions")) == ["$1.2 billion", "1,200 million"]
    assert found(2.5, "percent") == ["2.5%", "250 basis points"]
    for v, unit in ((8.0, "multiple"), (25.0, "percent"), (1200.0, "usd_millions")):
        forms, why = hide_answer(text, [], v, unit, [])  # type: ignore[arg-type]
        assert why is None and not answer_matches(redact_forms(text, forms), v, unit)
    assert "18.0x" in redact_forms(text, hide_answer(text, [], 8.0, "multiple", [])[0])


def test_answer_hiding_drops_what_it_cannot_hide() -> None:
    from opiniobench.tasks.hard_tier import hide_answer

    # an input quote holds the answer: blanking it would hide an input
    assert hide_answer("x", [], 8.0, "multiple", ["traded at 8.0X EBITDA"])[1] == \
        "answer_inside_input_quote"
    # a bare table total outside the section windows still states the answer in the
    # document and agent tracks
    text = "Section text here. Appendix table: Total 1,234.5"
    assert hide_answer(text, [(0, 18)], 1234.5, "usd_millions", [])[1] == \
        "answer_stated_in_material"
    # a bare integer without a separator is only checked inside the windows (too common)
    assert hide_answer("Item 1234 of the appendix.", [(0, 4)], 1234.0, "usd_millions",
                       [])[1] is None
    # round 2: trailing zeros and grouping do not hide an equal amount, outside or inside
    # the windows; a different amount ("1,234.55", "11,234.5") is not the answer
    for written in ("1,234.50", "1234.50", "1,234.500", "$1,234.50"):
        text = f"Section text here. Appendix table: Total {written}"
        assert hide_answer(text, [(0, 18)], 1234.5, "usd_millions", [])[1] == \
            "answer_stated_in_material", written
    assert hide_answer("Total 1,235.00 here", [(0, 19)], 1234.6, "usd_millions", [])[1] == \
        "answer_stated_in_material"
    for other in ("1,234.55", "11,234.5", "1,234.5.6"):
        assert hide_answer(f"Section. Table: {other}", [(0, 8)], 1234.5, "usd_millions",
                           [])[1] is None, other
    # pass 3: an answer with cents is stated by its exact two-decimal form outside the
    # windows too, and by any finer exact form; a neighbouring amount is not the answer
    for written in ("1,234.56", "1234.560", "1,234.5600"):
        assert hide_answer(f"Section text here. Appendix: Total {written}", [(0, 18)], 1234.56,
                           "usd_millions", [])[1] == "answer_stated_in_material", written
    assert hide_answer("Section text here. Appendix: Total 1,234.567", [(0, 18)], 1234.567,
                       "usd_millions", [])[1] == "answer_stated_in_material"
    assert hide_answer("Section text here. Appendix: Total 1,234.57", [(0, 18)], 1234.567,
                       "usd_millions", [])[1] == "answer_stated_in_material"
    assert hide_answer("Section text here. Appendix: Total 1,234.55", [(0, 18)], 1234.56,
                       "usd_millions", [])[1] is None
