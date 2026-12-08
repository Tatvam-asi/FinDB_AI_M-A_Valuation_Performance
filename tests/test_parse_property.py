"""Property-based tests for the answer parser."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from opiniobench.grader.parse import parse_number, parse_range

money = st.decimals(min_value=-99999, max_value=99999, places=2, allow_nan=False,
                    allow_infinity=False).map(float)
pct = st.decimals(min_value=-20, max_value=40, places=2, allow_nan=False,
                  allow_infinity=False).map(float)
pos = st.decimals(min_value=0, max_value=9999, places=2, allow_nan=False,
                  allow_infinity=False).map(float)


def grouped(x: float, nd: int = 2) -> str:
    return f"{abs(x):,.{nd}f}"


def signed(x: float, body: str, style: int) -> str:
    if x >= 0:
        return body
    return [f"-{body}", f"({body})", f"−{body}"][style % 3]


@settings(max_examples=300)
@given(x=money, style=st.integers(0, 2), cur=st.booleans())
def test_money_millions_formats(x: float, style: int, cur: bool) -> None:
    body = ("$" if cur else "") + grouped(x)
    for text in (signed(x, body, style), signed(x, body, style) + " million",
                 signed(x, body, style) + "mm"):
        v, _ = parse_number(text, "usd_millions")
        assert abs(v - x) < 1e-6


@settings(max_examples=300)
@given(x=money)
def test_scale_words_roundtrip(x: float) -> None:
    v, _ = parse_number(f"{x / 1000:.5f} billion", "usd_millions")
    assert abs(v - x) < 1e-2
    v, _ = parse_number(f"{x * 1000:,.0f} thousand", "usd_millions")
    assert abs(v - x) < 1e-2
    if abs(x) >= 1:
        v, _ = parse_number(f"{x * 1e6:,.0f}", "usd_millions")
        assert abs(v - x) < 1e-2


@settings(max_examples=300)
@given(x=pct, style=st.integers(0, 2))
def test_percent_forms(x: float, style: int) -> None:
    assert abs(parse_number(signed(x, f"{abs(x):.2f}%", style), "percent")[0] - x) < 1e-9
    assert abs(parse_number(f"{x * 100:.0f} bps", "percent")[0] - x) < 1e-9
    assert abs(parse_number({"value": x / 100, "unit": "decimal"}, "percent")[0] - x) < 1e-9


@settings(max_examples=300)
@given(a=pos, b=pos, sep=st.sampled_from(["-", " - ", "–", " to ", " and ", "—"]),
       unit=st.sampled_from(["%", "x", ""]))
def test_ranges(a: float, b: float, sep: str, unit: str) -> None:
    expected = "percent" if unit == "%" else "multiple" if unit == "x" else "usd_per_share"
    prefix = "between " if sep == " and " else ""
    text = f"{prefix}{a:.2f}{unit}{sep}{b:.2f}{unit}"
    (lo, hi), _ = parse_range(text, expected)
    assert (lo, hi) == (min(a, b), max(a, b))


@settings(max_examples=200)
@given(a=pos, b=pos)
def test_unit_after_second_applies_to_both(a: float, b: float) -> None:
    a, b = round(a, 1), round(b, 1)
    (lo, hi), _ = parse_range(f"${a:.1f}-{b:.1f} billion", "usd_millions")
    assert abs(lo - min(a, b) * 1000) < 1e-6 and abs(hi - max(a, b) * 1000) < 1e-6


@settings(max_examples=200)
@given(x=money)
def test_json_number_and_string_agree(x: float) -> None:
    assert parse_number(x, "usd_millions")[0] == parse_number(f"{x}", "usd_millions")[0]
