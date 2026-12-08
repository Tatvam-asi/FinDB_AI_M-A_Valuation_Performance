"""Adversarial suite of formatted answers (Phase 4 acceptance: at least 100 cases)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from opiniobench.grader.grade import grade
from opiniobench.tasks.schema import ContextRef, Option, Task, Tolerance, answer_schema

EXACT = Tolerance(relative=1e-6)
C_TOL = Tolerance(relative=0.02)
D_TOL = Tolerance(relative=0.005, absolute=0.005)
P_TOL = Tolerance(relative=0.005, absolute=0.05)
OPTS = [Option(id="A", text="Discounted cash flow analysis"),
        Option(id="B", text="Selected Public Companies Analysis"),
        Option(id="C", text="Selected Precedent Transactions Analysis"),
        Option(id="D", text="Premiums Paid Analysis")]
ADV = [Option(id="A", text="Whitcombe Securities LLC"), Option(id="B", text="Lindqvist Capital Markets, Inc."),
       Option(id="C", text="Both used the same top-end discount rate")]
REF = ContextRef(accession="x", filename="x", kind="document", heading="x", char_start=0,
                 char_end=1)


def mk(answer_type: str, unit: str, reference: dict[str, Any], tol: Tolerance = EXACT,
       options: list[Option] | None = None) -> Task:
    return Task(
        task_id="T", family="A", subtype="t", difficulty="easy", deal_id="d",
        first_filing_date=date(2024, 1, 1), sector=None, question="q", answer_type=answer_type,  # type: ignore[arg-type]
        unit=unit, answer_schema=answer_schema(answer_type, unit,  # type: ignore[arg-type]
                                                [o.id for o in options] if options else None),
        reference=reference, tolerance=tol, context=[REF], document=REF, source_accessions=[],
        evidence=[], template_id="t", provenance={}, canary="c", options=options)


PCT_RANGE = mk("range", "percent", {"low": 9.5, "high": 11.0})
PCT_NUM = mk("number", "percent", {"value": 27.0})
GROWTH = mk("range", "percent", {"low": -1.0, "high": 0.5})
USDM = mk("number", "usd_millions", {"value": 41.0})
USDM_BIG = mk("number", "usd_millions", {"value": 1889.8})
USDM_NEG = mk("number", "usd_millions", {"value": -12.4})
NET_CASH = mk("number", "usd_millions", {"value": -420.0})
PS_RANGE = mk("range", "usd_per_share", {"low": 38.16, "high": 56.36}, C_TOL)
PS_NUM = mk("number", "usd_per_share", {"value": 49.15})
MULT_RANGE = mk("range", "multiple", {"low": 8.0, "high": 10.0})
MULT_NUM = mk("number", "multiple", {"value": 9.12}, D_TOL)
SHARES = mk("number", "shares_millions", {"value": 84.6})
PREM = mk("number", "percent", {"value": -2.37}, P_TOL)
SET = mk("set", "none", {"items": ["A", "C"]}, options=OPTS)
EMPTY_SET = mk("set", "none", {"items": []}, options=OPTS)
LABEL = mk("label", "none", {"label": "B"}, options=ADV)
BOOL_T = mk("boolean", "none", {"value": True})
BOOL_F = mk("boolean", "none", {"value": False})
C_RANGE = mk("range", "usd_per_share", {"low": 62.5, "high": 91.0}, Tolerance(relative=0.0115))

# (task, raw model output, expected correct)
CASES: list[tuple[Task, Any, bool]] = [
    # ---- percent ranges (A)
    (PCT_RANGE, '{"low": 9.5, "high": 11.0}', True),
    (PCT_RANGE, '{"low": "9.5%", "high": "11.0%"}', True),
    (PCT_RANGE, '{"low": "9.50%", "high": "11%", "unit": "percent"}', True),
    (PCT_RANGE, '{"low": 0.095, "high": 0.11, "unit": "decimal"}', True),
    (PCT_RANGE, '{"low": 0.095, "high": 0.11}', False),  # bare decimals are a unit error
    (PCT_RANGE, '{"low": "950bps", "high": "1,100 bps"}', True),
    (PCT_RANGE, '"9.5% to 11.0%"', True),
    (PCT_RANGE, "9.5%–11.0%", True),
    (PCT_RANGE, "9.5 - 11.0 percent", True),
    (PCT_RANGE, "9.5-11%", True),
    (PCT_RANGE, "between 9.5% and 11.0%", True),
    (PCT_RANGE, "11.0% to 9.5%", True),  # reversed endpoints are swapped
    (PCT_RANGE, "[9.5, 11.0]", True),
    (PCT_RANGE, '{"range": "9.5% - 11.0%"}', True),
    (PCT_RANGE, '{"low": 9.5, "high": 10.5}', False),
    (PCT_RANGE, '{"low": 9.0, "high": 11.0}', False),
    (PCT_RANGE, "9.5%", False),
    (PCT_RANGE, "approximately 9.5% to approximately 11.0%", True),
    (PCT_RANGE, "~9.5%-~11.0%", True),
    (PCT_RANGE, "9.5x to 11.0x", False),  # multiple sign on a percent
    (PCT_RANGE, '{"min": "9.5%", "max": "11%"}', True),
    (PCT_RANGE, "Discount rates ranged from 9.5% to 11.0% for fiscal 2026.", True),
    (GROWTH, "-1.0% to 0.5%", True),
    (GROWTH, "(1.0)% to 0.5%", True),
    (GROWTH, "−1.0% – 0.5%", True),
    (GROWTH, '{"low": "-1.0%", "high": "0.5%"}', True),
    (GROWTH, "1.0% to 0.5%", False),
    # ---- percent single numbers
    (PCT_NUM, '{"value": 27}', True),
    (PCT_NUM, '{"value": "27.0%"}', True),
    (PCT_NUM, '{"value": "27 percent"}', True),
    (PCT_NUM, '{"value": 0.27, "unit": "fraction"}', True),
    (PCT_NUM, '{"value": 2700, "unit": "bps"}', True),
    (PCT_NUM, '{"value": 27.1}', False),
    (PCT_NUM, '{"value": "27.0% and 3.8%"}', False),  # ambiguous: two numbers
    # ---- USD millions
    (USDM, '{"value": 41.0}', True),
    (USDM, '{"value": "$41.0 million"}', True),
    (USDM, '{"value": "$41 million"}', True),
    (USDM, '{"value": "$41.0mm"}', True),
    (USDM, '{"value": "$41M"}', True),
    (USDM, '{"value": "USD 41,000,000"}', True),
    (USDM, '{"value": 41000000, "unit": "USD"}', True),
    (USDM, '{"value": 41000000}', True),  # magnitude rule
    (USDM, '{"value": "$0.041 billion"}', True),
    (USDM, '{"value": "41,000 thousand"}', True),
    (USDM, '{"value": "$41k"}', False),  # $41 thousand is not $41 million
    (USDM, '{"value": 41.0, "unit": "percent"}', False),
    (USDM, '{"value": "41%"}', False),
    (USDM_BIG, '{"value": "1,889.8"}', True),
    (USDM_BIG, '{"value": "$1.8898 billion"}', True),
    (USDM_BIG, '{"value": "1889.8"}', True),
    (USDM_BIG, '{"value": "1.889,8"}', False),  # European grouping is not supported
    (USDM_BIG, '{"value": 1889.8, "unit": "USD millions"}', True),
    (USDM_BIG, '{"value": "1,889"}', False),
    (USDM_NEG, '{"value": "(12.4)"}', True),
    (USDM_NEG, '{"value": "-12.4"}', True),
    (USDM_NEG, '{"value": "−$12.4 million"}', True),
    (USDM_NEG, '{"value": "$(12.4) million"}', True),
    (USDM_NEG, '{"value": 12.4}', False),
    (NET_CASH, '{"value": -420}', True),
    (NET_CASH, '{"value": "net cash of $420.0 million", "unit": "usd_millions"}', False),
    (NET_CASH, '{"value": "-$420.0 million"}', True),
    # ---- per share
    (PS_NUM, '{"value": 49.15}', True),
    (PS_NUM, '{"value": "$49.15"}', True),
    (PS_NUM, '{"value": "$49.15 per share"}', True),
    (PS_NUM, '{"value": "US$49.15"}', True),
    (PS_NUM, '{"value": "49.15 USD"}', True),
    (PS_NUM, '{"value": "$49.2"}', False),
    (PS_NUM, '{"value": "$49.15 million"}', False),  # scale on a per-share value
    (PS_NUM, "The merger consideration is $49.15 in cash per share.", True),
    (PS_RANGE, '{"low": 38.16, "high": 56.36}', True),
    (PS_RANGE, '{"low": "$38.50", "high": "$57.00"}', True),  # within 2%
    (PS_RANGE, '{"low": "$37.00", "high": "$56.36"}', False),  # low outside 2%
    (PS_RANGE, "$38.16 - $56.36", True),
    (PS_RANGE, "$38.16-$56.36 per share", True),
    (PS_RANGE, "$38.16 to $56.36", True),
    (PS_RANGE, "38.16, 56.36", True),
    (C_RANGE, '{"low": 62.53, "high": 90.86}', True),
    (C_RANGE, '{"low": 61.70, "high": 90.86}', False),
    # ---- multiples
    (MULT_RANGE, '{"low": "8.0x", "high": "10.0x"}', True),
    (MULT_RANGE, "8.0x–10.0x", True),
    (MULT_RANGE, "8.0 to 10.0 times", True),
    (MULT_RANGE, "8x - 10x", True),
    (MULT_RANGE, "8.0× to 10.0×", True),
    (MULT_RANGE, "8.0% to 10.0%", False),
    (MULT_NUM, '{"value": 9.12}', True),
    (MULT_NUM, '{"value": "9.1x"}', True),  # 0.02 off, within max(0.5% x 9.12, 0.005) = 0.0456
    (MULT_NUM, '{"value": "9.13x"}', True),
    (MULT_NUM, '{"value": "9.2x"}', False),
    (MULT_NUM, '{"value": "9.12 billion"}', False),
    # ---- shares
    (SHARES, '{"value": 84.6}', True),
    (SHARES, '{"value": "84.6 million"}', True),
    (SHARES, '{"value": "84,600,000"}', True),
    (SHARES, '{"value": 84600000, "unit": "shares"}', True),
    (SHARES, '{"value": "84.6 million shares", "unit": "shares_millions"}', True),
    (SHARES, '{"value": "0.0846 billion"}', True),
    (SHARES, '{"value": 85}', False),
    # ---- percent with absolute tolerance (D)
    (PREM, '{"value": -2.37}', True),
    (PREM, '{"value": "-2.4%"}', True),  # within 0.05 pp
    (PREM, '{"value": "(2.37)%"}', True),
    (PREM, '{"value": 2.37}', False),
    (PREM, '{"value": "-2.5%"}', False),
    # ---- extraction wrappers
    (PCT_NUM, 'Reasoning first.\n```json\n{"value": 27.0}\n```', True),
    (PCT_NUM, 'Thought: {"scratch": 1}\nFinal: {"value": "27%"}', True),
    (PCT_NUM, '```\n{"value": 27.0}\n```', True),
    (PCT_NUM, "The premium was 27.0%.", True),
    (PCT_NUM, "", False),
    (PCT_NUM, "I cannot determine this from the filing.", False),
    (PCT_NUM, '{"value": null}', False),
    (PCT_NUM, '{"value": true}', False),
    (PCT_NUM, '{"answer": "27.0%"}', True),
    (PCT_NUM, {"value": 27.0}, True),  # already-structured output
    (PCT_RANGE, '```json\n{"low": 9.5,\n "high": 11.0}\n```\nDone.', True),
    (PCT_RANGE, '{"low": 9.5, "high": 11.0, "explanation": "from the {bank} section"}', True),
    # ---- sets
    (SET, '{"items": ["A", "C"]}', True),
    (SET, '{"items": ["C", "A"]}', True),
    (SET, '{"items": ["a", "c"]}', True),
    (SET, '{"items": ["(A)", "C)"]}', True),
    (SET, '{"items": ["Option A", "Option C"]}', True),
    (SET, '{"items": ["Discounted cash flow analysis", "Selected Precedent Transactions Analysis"]}', True),
    (SET, '{"items": ["A. Discounted cash flow analysis", "C"]}', True),
    (SET, '"A, C"', True),
    (SET, "A and C", True),
    (SET, '{"items": ["A"]}', False),
    (SET, '{"items": ["A", "B", "C"]}', False),
    (SET, '{"items": ["A", "E"]}', False),  # unknown option
    (SET, '{"items": []}', False),
    (EMPTY_SET, '{"items": []}', True),
    (EMPTY_SET, '"none"', True),
    (EMPTY_SET, "None of the above", True),
    (EMPTY_SET, '{"items": ["A"]}', False),
    # ---- labels
    (LABEL, '{"label": "B"}', True),
    (LABEL, '{"label": "b"}', True),
    (LABEL, '{"label": "Lindqvist Capital Markets, Inc."}', True),
    (LABEL, '{"label": "(B)"}', True),
    (LABEL, '{"label": "A"}', False),
    (LABEL, '{"label": "Z"}', False),
    (LABEL, '{"label": ["B"]}', True),
    # ---- booleans
    (BOOL_T, '{"value": true}', True),
    (BOOL_T, '{"value": "Yes"}', True),
    (BOOL_T, '{"value": "true."}', True),
    (BOOL_T, "yes", True),
    (BOOL_T, '{"value": false}', False),
    (BOOL_T, '{"value": "maybe"}', False),
    (BOOL_F, '{"value": "No"}', True),
    (BOOL_F, '{"value": false}', True),
    (BOOL_F, '{"value": 0}', False),  # numbers are not booleans
]


@pytest.mark.parametrize(("task", "raw", "expected"), CASES,
                         ids=[f"{i:03d}" for i in range(len(CASES))])
def test_adversarial(task: Task, raw: Any, expected: bool) -> None:
    g = grade(task, raw)
    assert g.correct is expected, (raw, g)


def test_suite_size() -> None:
    assert len(CASES) >= 100


def test_partial_credit_range() -> None:
    g = grade(PCT_RANGE, '{"low": 9.5, "high": 12.0}')
    assert not g.correct and g.partial == 0.5


def test_partial_credit_set() -> None:
    g = grade(SET, '{"items": ["A", "B"]}')
    assert not g.correct and g.partial == pytest.approx(1 / 3)


def test_unit_error_recorded() -> None:
    g = grade(PCT_RANGE, "9.5x to 11.0x")
    assert g.error and g.error.startswith("unit_mismatch")


# ---- review 2026-12-06, finding 13: oversized numbers are parse errors, not crashes -------

HUGE = "9" * 400


@pytest.mark.parametrize("raw", [
    f'{{"value": {HUGE}}}', f'{{"value": {"9" * 5000}}}', '{"value": 1e999}', '{"value": NaN}',
    '{"value": Infinity}', f'{{"value": "{HUGE}"}}', f"The answer is {HUGE}", "[" * 100000,
])
def test_oversized_number_is_a_parse_error(raw: str) -> None:
    g = grade(mk("number", "multiple", {"value": 8.0}, D_TOL), raw)
    assert not g.correct and g.error, raw[:40]


@pytest.mark.parametrize("raw", [f'{{"low": {HUGE}, "high": 2}}', f"{HUGE} to 2",
                                 '{"low": NaN, "high": 2}'])
def test_oversized_range_is_a_parse_error(raw: str) -> None:
    g = grade(mk("range", "usd_per_share", {"low": 1.0, "high": 2.0}, C_TOL), raw)
    assert not g.correct and g.error, raw[:40]


# ---- review 2026-12-08: every amount is in US dollars, so another currency is a unit error --

FEE = mk("number", "usd_millions", {"value": 0.25})


@pytest.mark.parametrize(("task", "raw"), [
    (PS_NUM, '{"value": "€49.15"}'), (PS_NUM, '{"value": "49.15 EUR"}'),
    (PS_NUM, '{"value": "C$49.15"}'), (PS_NUM, '{"value": 49.15, "unit": "euros per share"}'),
    (FEE, '{"value": 0.25, "unit": "CAD millions"}'), (FEE, '{"value": "£0.25 million"}'),
    (USDM, '{"value": 41, "unit": "GBP m"}'), (PS_RANGE, '{"value": "€38.16 to €56.36"}'),
    (PS_RANGE, '{"low": 38.16, "high": 56.36, "unit": "JPY"}'),
    # re-review 2026-12-08: a scale in the value, and codes or names touching the number
    (USDM, '{"value": "41 million", "unit": "EUR"}'), (USDM, '{"value": "41mm", "unit": "€"}'),
    (PS_NUM, '{"value": "CAD49.15"}'), (PS_NUM, '{"value": "49.15EUR"}'),
    (PS_NUM, '{"value": "49.15 euros"}'), (PS_NUM, '{"value": "yen 49.15"}'),
    (PS_RANGE, '{"low": "38.16", "high": "56.36", "unit": "EUR millions"}'),
    # second re-review 2026-12-08: a scale word between the number and the currency name
    (USDM, '{"value": "41 million euros"}'), (USDM, '{"value": "41m euros"}'),
    (USDM, '{"value": "41 mn sterling"}'), (FEE, '{"value": "250 thousand rupees"}'),
    # kept as documented: another currency named in the value is a unit error, even when it
    # only says where a converted amount came from
    (PS_NUM, '{"value": "US$49.15 per share (converted from CAD)"}'),
])
def test_a_non_usd_currency_is_a_unit_error(task: Task, raw: str) -> None:
    g = grade(task, raw)
    assert not g.correct and g.error and "non_usd_currency" in g.error, (raw, g.error)


@pytest.mark.parametrize(("task", "raw"), [
    (PS_NUM, '{"value": "US$49.15"}'), (PS_NUM, '{"value": "49.15 USD"}'),
    (PS_NUM, '{"value": 49.15, "unit": "USD/share"}'), (USDM, '{"value": "USD 41 million"}'),
    (FEE, '{"value": 0.25, "unit": "US dollars in millions (1,250.5 means $1,250.5 million)"}'),
    (FEE, '{"value": 250000, "unit": "USD"}'), (PCT_NUM, '{"value": "27%"}'),
    # a currency word in a name is not a unit (re-review 2026-12-08)
    (USDM, '{"value": "US$41 million on the Sterling Ridge Capital Partners deal"}'),
    (PS_NUM, '{"value": "$49.15 per Euronet share"}'),
    (PS_NUM, '{"value": 49.15, "unit": "USD per share (Yen Holdings deal)"}'),
])
def test_us_dollar_answers_still_pass(task: Task, raw: str) -> None:
    assert grade(task, raw).correct, raw
