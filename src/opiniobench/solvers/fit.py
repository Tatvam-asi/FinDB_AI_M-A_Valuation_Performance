# SPDX-License-Identifier: Apache-2.0
"""Build solver inputs from verified release rows and test reproduction (hard rule 2)."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from opiniobench.config import settings
from opiniobench.data.release import DealView, Release
from opiniobench.recon import CASH_FLOW_METRIC, dcf_specification, link_case, per_share_ddm
from opiniobench.solvers.dcf import DcfInputs, Level, SolverError, trace, value_range

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_DATE_RE = re.compile(r"([A-Z][a-z]+)\s+(\d{1,2}),\s+(\d{4})")
_YEAR_RE = re.compile(r"(?<!\d)(20\d{2}|19\d{2})(?!\d)")


def parse_date(text: str | None) -> date | None:
    if not text:
        return None
    m = _DATE_RE.search(text)
    if m and m.group(1).lower() in MONTHS:
        return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def fiscal_year(period: str) -> int | None:
    m = _YEAR_RE.search(period)
    return int(m.group(1)) if m else None


def _is_month_end(d: date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def first_period(valuation: date, fye_mmdd: str) -> tuple[int, float]:
    """(first fiscal year whose cash flow counts, fraction of it remaining).

    Fiscal year Y ends on month/day ``fye_mmdd`` of calendar year Y. The fraction uses
    whole months when the valuation date is a month end, actual/365 otherwise.
    """
    mm, dd = int(fye_mmdd[:2]), int(fye_mmdd[2:])
    fy = valuation.year if (valuation.month, valuation.day) <= (mm, dd) else valuation.year + 1
    last_day = min(dd, calendar.monthrange(fy, mm)[1])
    fye = date(fy, mm, last_day)
    if fye == valuation:
        return fy + 1, 1.0
    if _is_month_end(valuation):
        months = (fye.year - valuation.year) * 12 + (fye.month - valuation.month)
        return fy, max(1, months) / 12.0
    return fy, (fye - valuation).days / 365.0


EBITDA_METRICS = ("adjusted_ebitda", "ebitda")
_NTM = re.compile(r"next[- ]twelve[- ]months|\bNTM\b|forward", re.I)


def terminal_metric(dcf: dict[str, Any], projections: list[dict[str, Any]],
                    final_year: int, per_share: bool = False
                    ) -> tuple[float | None, str, str | None, dict[str, Any] | None]:
    """(value, description, problem, projection row) for an exit-multiple terminal.
    Values are USD millions, or USD per share for per-share dividend discount models."""
    text = str(dcf.get("exit_multiple_metric") or "")
    low = text.lower()
    year = final_year
    years = [int(y) for y in _YEAR_RE.findall(text)]
    if _NTM.search(text):
        year = final_year + 1
    elif years:
        year = years[-1]
    if "ebitda" in low:
        wanted = ["adjusted_ebitda"] if "adjusted" in low else ["ebitda", "adjusted_ebitda"]
    elif "net income" in low or "earnings" in low:
        wanted = ["eps"] if per_share else ["net_income"]
    elif "tangible book" in low:
        wanted = ["tangible_book_value"]
    elif "revenue" in low or "sales" in low:
        wanted = ["revenue"]
    else:
        return None, text, f"terminal_metric_unrecognised:{text!r}", None
    for metric in wanted:
        hits = [p for p in projections if p["metric"] == metric and fiscal_year(
            str(p["fiscal_period"])) == year and _full_year(str(p["fiscal_period"]))
            and (p.get("unit") == "usd_per_share") == per_share]
        if hits:
            h = hits[0]
            value = float(h["value"]) if per_share else float(h["value_normalized"] or 0) / 1e6
            return value, f"{metric} {year}", None, h
    return None, text, f"terminal_metric_unavailable:{wanted[0]}:{year}", None


def _full_year(period: str) -> bool:
    return not re.search(r"\b(Q[1-4]|[12]H|H[12])\b", period)


@dataclass
class Reproduction:
    dcf_id: str
    deal_id: str
    status: str  # reproduced | miss | underspecified | excluded
    reason: str | None = None
    inputs: DcfInputs | None = None
    convention_inferred: bool = False
    computed: tuple[float, float] | None = None
    disclosed: tuple[float, float] | None = None
    residual: float | None = None
    alt_residuals: dict[str, float] = field(default_factory=dict)
    trace: dict[str, Any] | None = None
    assumptions: list[str] = field(default_factory=list)
    used_rows: list[tuple[str, str, str]] = field(default_factory=list)  # table, row_id, field


def valuation_candidates(rel: Release, view: DealView, dcf: dict[str, Any]
                         ) -> list[date | None]:
    """[None] when the filing states a valuation date; otherwise the two usual choices,
    tried in turn and stated in the prompt if one fits: the fiscal year-end before the
    first projection year, and the advisor's opinion date."""
    if rel.verified("dcf_assumptions", dcf, "valuation_date") and \
            parse_date(dcf.get("valuation_date")) is not None:
        return [None]
    out: list[date | None] = []
    company = rel.get("companies", str(view.deal.get("target_cik")))
    fye = str((company or {}).get("fiscal_year_end") or "1231")
    linked = link_case(dcf, view.projections)
    case_years = [fiscal_year(str(p["fiscal_period"])) for p in view.projections
                  if p["case_name"] == linked]
    y0 = fiscal_year(str(dcf.get("projection_start") or "")) or min(
        (y for y in case_years if y), default=None)
    if y0 and re.fullmatch(r"\d{4}", fye):
        mm, dd = int(fye[:2]), int(fye[2:])
        out.append(date(y0 - 1, mm, min(dd, calendar.monthrange(y0 - 1, mm)[1])))
    adv = view.advisor(dcf["advisor_id"])
    od = parse_date(str((adv or {}).get("opinion_date") or ""))
    if od is not None and od not in out:
        out.append(od)
    return out


def residual(computed: tuple[float, float], disclosed: tuple[float, float]) -> float:
    return max(abs(c - d) / abs(d) for c, d in zip(computed, disclosed, strict=True) if d) \
        if all(disclosed) else float("inf")


def build_inputs(rel: Release, view: DealView, dcf: dict[str, Any], mid: bool,
                 tv_mid: bool = False, valuation_override: date | None = None,
                 target: str = "per_share",
                 ) -> tuple[DcfInputs | None, str | None, list[str], list[tuple[str, str, str]]]:
    assumptions: list[str] = []
    used: list[tuple[str, str, str]] = []
    dcf_id = dcf["dcf_id"]
    for f in ("discount_rate_low", "discount_rate_high", "implied_per_share_low",
              "implied_per_share_high", "valuation_date", "terminal_growth_low",
              "terminal_growth_high", "exit_multiple_low", "exit_multiple_high",
              "exit_multiple_metric", "mid_year_convention"):
        if rel.verified("dcf_assumptions", dcf, f):
            used.append(("dcf_assumptions", dcf_id, f))
    per_share = per_share_ddm(rel, dcf)
    valuation = valuation_override or parse_date(dcf.get("valuation_date"))
    if valuation is None:
        return None, f"valuation_date_unparsed:{dcf.get('valuation_date')!r}", assumptions, used
    if valuation_override is not None:
        assumptions.append(f"valuation date {valuation.isoformat()} inferred (not stated)")
    company = rel.get("companies", str(view.deal.get("target_cik")))
    fye = (company or {}).get("fiscal_year_end")
    if not fye or not re.fullmatch(r"\d{4}", str(fye)):
        fye = "1231"
        assumptions.append("fiscal year assumed to end December 31 (not in release)")
    first_year, fraction = first_period(valuation, str(fye))
    metric = CASH_FLOW_METRIC[str(dcf["analysis_type"])]
    case = link_case(dcf, view.projections)
    if case is None:
        return None, f"projection_case_unlinked:{dcf.get('projection_case')!r}", assumptions, used
    if case != dcf.get("projection_case"):
        assumptions.append(f"projection case linked to '{case}'")
    rows = [p for p in view.projections if p["case_name"] == case]
    end_year = fiscal_year(str(dcf.get("projection_end") or "")) or max(
        (fiscal_year(str(p["fiscal_period"])) or 0) for p in rows)
    cf_rows = sorted(
        (p for p in rows if p["metric"] == metric and _full_year(str(p["fiscal_period"]))
         and (p.get("unit") == "usd_per_share") == per_share
         and first_year <= (fiscal_year(str(p["fiscal_period"])) or 0) <= end_year),
        key=lambda p: fiscal_year(str(p["fiscal_period"])) or 0,
    )
    years = [fiscal_year(str(p["fiscal_period"])) or 0 for p in cf_rows]
    if not cf_rows or years != list(range(first_year, end_year + 1)):
        return None, f"cash_flows_incomplete:{metric}:{first_year}-{end_year}:{years}", \
            assumptions, used
    if not all(rel.verified("projections", p, "value") for p in cf_rows):
        return None, "cash_flows_unverified", assumptions, used
    used += [("projections", p["projection_id"], "value") for p in cf_rows]
    cfs = tuple(float(p["value"]) if per_share else float(p["value_normalized"]) / 1e6
                for p in cf_rows)
    tm = dcf["terminal_method"]
    tmetric: float | None = None
    if tm == "perpetuity_growth":
        params = (float(dcf["terminal_growth_low"]), float(dcf["terminal_growth_high"]))
    elif tm == "exit_multiple":
        params = (float(dcf["exit_multiple_low"]), float(dcf["exit_multiple_high"]))
        if dcf.get("exit_multiple_unit") == "percent":  # schema 1.3: 120 means 1.2x
            params = (params[0] / 100.0, params[1] / 100.0)
            assumptions.append("exit multiples written as percent (120% = 1.2x)")
        tmetric, _desc, problem, hit = terminal_metric(dcf, rows, end_year, per_share)
        if problem or hit is None:
            return None, problem or "terminal_metric_unavailable", assumptions, used
        if not rel.verified("projections", hit, "value"):
            return None, "terminal_metric_unverified", assumptions, used
        used.append(("projections", hit["projection_id"], "value"))
    else:
        return None, f"terminal_method:{tm}", assumptions, used
    if per_share:
        inp = DcfInputs(
            cash_flows=cfs, years=tuple(years), first_period_fraction=round(fraction, 10),
            discount_rates=(float(dcf["discount_rate_low"]), float(dcf["discount_rate_high"])),
            terminal_method=tm, terminal_params=params, terminal_metric=tmetric,
            mid_period=mid, tv_mid=tv_mid, level="equity", net_debt=0.0,
            other_adjustments=0.0, diluted_shares=1.0, per_share=True,
        )
        try:
            inp.validate()
        except SolverError as e:
            return None, f"invalid_inputs:{e}", assumptions, used
        return inp, None, assumptions, used
    if target == "enterprise_value":
        # reproduce the disclosed enterprise value itself: no bridge, no share count
        inp = DcfInputs(
            cash_flows=cfs, years=tuple(years), first_period_fraction=round(fraction, 10),
            discount_rates=(float(dcf["discount_rate_low"]), float(dcf["discount_rate_high"])),
            terminal_method=tm, terminal_params=params, terminal_metric=tmetric,
            mid_period=mid, tv_mid=tv_mid, level="enterprise", net_debt=0.0,
            other_adjustments=0.0, diluted_shares=1.0,
        )
        try:
            inp.validate()
        except SolverError as e:
            return None, f"invalid_inputs:{e}", assumptions, used
        return inp, None, assumptions, used
    bridge = next(b for b in view.bridges if b.get("dcf_id") == dcf_id)
    level: Level = "equity" if dcf["analysis_type"] == "dividend_discount" else "enterprise"
    net_debt = 0.0
    if level == "enterprise":
        net_debt = float(bridge["net_debt_usd"]) / 1e6
        used.append(("valuation_bridges", bridge["bridge_id"], "net_debt_usd"))
    other = 0.0
    items = bridge.get("other_adjustments") or []  # schema 1.1: every stated item
    if bridge.get("other_adjustments_usd") is not None:
        if not rel.verified("valuation_bridges", bridge, "other_adjustments_usd"):
            return None, "other_adjustments_unverified", assumptions, used
        other = float(bridge["other_adjustments_usd"]) / 1e6
        used.append(("valuation_bridges", bridge["bridge_id"], "other_adjustments_usd"))
    elif items:
        # several stated items (added positive, subtracted negative): use their sum only
        # when the list itself is evidence-verified
        if not rel.verified("valuation_bridges", bridge, "other_adjustments"):
            return None, "other_adjustments_unverified", assumptions, used
        amounts = [_item_amount(i) for i in items]
        if any(a is None for a in amounts):
            return None, "other_adjustments_not_point_amounts", assumptions, used
        other = sum(a for a in amounts if a is not None) / 1e6
        used.append(("valuation_bridges", bridge["bridge_id"], "other_adjustments"))
        assumptions.append(f"other adjustments summed from {len(items)} stated items")
    shares = float(bridge["diluted_shares"]) / 1e6
    used.append(("valuation_bridges", bridge["bridge_id"], "diluted_shares"))
    inp = DcfInputs(
        cash_flows=cfs, years=tuple(years), first_period_fraction=round(fraction, 10),
        discount_rates=(float(dcf["discount_rate_low"]), float(dcf["discount_rate_high"])),
        terminal_method=tm, terminal_params=params, terminal_metric=tmetric, mid_period=mid,
        tv_mid=tv_mid,
        level=level, net_debt=net_debt, other_adjustments=other, diluted_shares=shares,
    )
    try:
        inp.validate()
    except SolverError as e:
        return None, f"invalid_inputs:{e}", assumptions, used
    return inp, None, assumptions, used


def _item_amount(item: dict[str, Any]) -> float | None:
    """One bridge item as a signed USD amount (schema 1.x ``value_usd``; schema 2.0 a signed
    low/high pair with an effect). A range, a percent or another currency gives None."""
    if "value_usd" in item:
        return float(item["value_usd"])
    lo, hi = item.get("low"), item.get("high")
    if lo is None or hi is None or lo != hi or item.get("percent") is not None \
            or (item.get("currency") or "USD") != "USD":
        return None
    v = float(lo)
    # schema 2.0 amounts are signed; guard against an unsigned "subtracted" item
    return -abs(v) if item.get("effect") == "subtracted" else v


def reproduce(rel: Release, view: DealView, dcf: dict[str, Any],
              target: str = "per_share") -> Reproduction:
    """Fit the disclosed per-share range, or (``target="enterprise_value"``) the disclosed
    implied enterprise value range in US$ millions."""
    out = Reproduction(dcf_id=dcf["dcf_id"], deal_id=view.deal_id, status="underspecified")
    missing = dcf_specification(rel, dcf, target)
    if missing == ["row_excluded_rule1"]:
        out.status, out.reason = "excluded", rel.row_exclusion("dcf_assumptions", dcf["dcf_id"])
        return out
    if missing:
        out.reason = "missing:" + ",".join(missing)
        return out
    if dcf.get("analysis_type") == "dcf" and dcf.get("rate_type") == "cost_of_equity":
        # a cost-of-equity rate means levered cash flows; the solver discounts unlevered
        # flows and subtracts net debt, so it would mix the two (review M2)
        out.reason = "levered_dcf_not_supported:rate_type=cost_of_equity"
        return out
    if target == "enterprise_value":
        if dcf.get("analysis_type") != "dcf":
            out.reason = "enterprise_value_target_needs_unlevered_dcf"
            return out
        disclosed = (float(dcf["implied_enterprise_value_low"]) / 1e6,
                     float(dcf["implied_enterprise_value_high"]) / 1e6)
    else:
        disclosed = (float(dcf["implied_per_share_low"]), float(dcf["implied_per_share_high"]))
    out.disclosed = disclosed
    stated = dcf.get("mid_year_convention")
    if rel.verified("dcf_assumptions", dcf, "mid_year_convention") and stated is not None:
        mids = [bool(stated)]
    elif settings().get("generation", "allow_convention_search", True):
        mids = [False, True]
    else:
        mids = [False]
    # (mid-period, terminal value half a year early): the second only exists for mid-period
    # perpetuity growth, where banks differ (review M3); tried after the standard choice
    pg = dcf.get("terminal_method") == "perpetuity_growth"
    search = bool(settings().get("generation", "allow_convention_search", True))
    options = [(m, False) for m in mids] + [(True, True) for m in mids if m and pg and search]
    dates = valuation_candidates(rel, view, dcf) if search else [None]
    best: tuple[float, DcfInputs, tuple[float, float], Any, list[str], list[Any]] | None = None
    first_problem: str | None = None
    for when in dates:
        for mid, tv_mid in options:
            inp, problem, assumptions, used = build_inputs(rel, view, dcf, mid, tv_mid, when,
                                                           target)
            if inp is None:
                first_problem = first_problem or problem
                continue
            try:
                lo, hi, corners = value_range(inp)
            except SolverError as e:
                first_problem = first_problem or f"solver_error:{e}"
                continue
            res = residual((lo, hi), disclosed)
            label = ("mid-period, TV half a year early" if tv_mid else
                     "mid-period" if mid else "end-of-period")
            if when is not None:
                label += f", valued {when.isoformat()}"
            out.alt_residuals[label] = round(res, 6)
            if best is None or res < best[0]:
                best = (res, inp, (lo, hi), corners, assumptions, used)
    if best is None:
        out.reason = first_problem
        return out
    res, inp, (lo, hi), corners, out.assumptions, out.used_rows = best
    out.inputs, out.computed, out.residual = inp, (lo, hi), res
    out.convention_inferred = len(options) * len(dates) > 1
    out.trace = trace(inp, corners)
    limit = float(settings().get("generation", "max_solver_residual", 0.05))
    if res <= limit:
        out.status = "reproduced"
    else:
        out.status = "miss"
        out.reason = diagnose_miss(dcf, (lo, hi), disclosed)
    return out


def diagnose_miss(dcf: dict[str, Any], computed: tuple[float, float],
                  disclosed: tuple[float, float]) -> str:
    cfd = str(dcf.get("cash_flow_definition") or "").lower()
    direction = "solver_high" if computed[0] > disclosed[0] else "solver_low"
    if "stock-based" in cfd or "stock based" in cfd or "sbc" in cfd:
        return f"cash_flow_definition_adjustment_not_modelled(stock-based compensation):{direction}"
    if "nol" in cfd or "net operating loss" in cfd or "tax attribute" in cfd:
        return f"tax_attributes_not_modelled:{direction}"
    return f"unexplained_undisclosed_adjustment_or_convention:{direction}"
