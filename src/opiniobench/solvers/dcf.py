# SPDX-License-Identifier: Apache-2.0
"""Reference DCF solver (families C and F).

Conventions (documented in docs/DESIGN.md and stated in every task prompt):

* Cash flows are the disclosed projections of the DCF's case, in USD millions, one per
  fiscal year from the first year after the valuation date to the end of the horizon.
* If the valuation date falls inside the first fiscal year, the first cash flow is that
  year's projection times the fraction of the year remaining ("stub", pro rata).
* End-of-period discounting: a cash flow is discounted from the end of its period.
  Mid-period: from the middle of its period. The terminal value is always discounted from
  the end of the final period.
* Perpetuity growth terminal value: CF_N x (1 + g) / (r - g). Exit multiple: multiple x
  terminal metric (e.g. final-year EBITDA). Dividend discount: equity-level, same formulas
  on dividends with a P/E-type multiple on final-year net income.
* Enterprise to equity: equity = EV - net debt + other adjustments; per share = equity /
  diluted shares (millions). Equity-level models skip the net-debt step.
* The reported range is the minimum and maximum over the four corners of the
  (discount rate x terminal parameter) grid.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

TerminalMethod = Literal["perpetuity_growth", "exit_multiple"]
Level = Literal["enterprise", "equity"]


class SolverError(ValueError):
    pass


@dataclass(frozen=True)
class DcfInputs:
    cash_flows: tuple[float, ...]  # USD millions, full fiscal-year projections in order
    years: tuple[int, ...]  # fiscal years of the cash flows
    first_period_fraction: float  # 1.0 = full first year
    discount_rates: tuple[float, float]  # percent, low and high
    terminal_method: TerminalMethod
    terminal_params: tuple[float, float]  # growth in percent, or multiple in x
    terminal_metric: float | None  # USD millions (exit multiple only)
    mid_period: bool
    level: Level
    net_debt: float  # USD millions; negative = net cash; 0 for equity level
    other_adjustments: float  # USD millions added to equity
    diluted_shares: float  # millions of shares
    # Mid-period perpetuity growth only: discount the terminal value half a year before
    # the end of the horizon (a common bank convention) instead of at the end.
    tv_mid: bool = False
    # Amounts are per share (bank dividend discount models on dividends per share with a
    # multiple of EPS or tangible book value per share): no share count, no net debt.
    per_share: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["cash_flows"] = list(self.cash_flows)
        d["years"] = list(self.years)
        d["discount_rates"] = list(self.discount_rates)
        d["terminal_params"] = list(self.terminal_params)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> DcfInputs:
        return cls(
            cash_flows=tuple(float(x) for x in d["cash_flows"]),
            years=tuple(int(x) for x in d["years"]),
            first_period_fraction=float(d["first_period_fraction"]),
            discount_rates=(float(d["discount_rates"][0]), float(d["discount_rates"][1])),
            terminal_method=d["terminal_method"],
            terminal_params=(float(d["terminal_params"][0]), float(d["terminal_params"][1])),
            terminal_metric=None if d.get("terminal_metric") is None else float(d["terminal_metric"]),
            mid_period=bool(d["mid_period"]),
            level=d["level"],
            net_debt=float(d["net_debt"]),
            other_adjustments=float(d.get("other_adjustments", 0.0)),
            diluted_shares=float(d["diluted_shares"]),
            tv_mid=bool(d.get("tv_mid", False)),
            per_share=bool(d.get("per_share", False)),
        )

    def validate(self) -> None:
        if not self.cash_flows or len(self.cash_flows) != len(self.years):
            raise SolverError("cash flows and years must be non-empty and aligned")
        if not 0.0 < self.first_period_fraction <= 1.0:
            raise SolverError("first_period_fraction must be in (0, 1]")
        if self.diluted_shares <= 0:
            raise SolverError("diluted_shares must be positive")
        if self.tv_mid and not (self.mid_period and self.terminal_method == "perpetuity_growth"):
            raise SolverError("tv_mid applies only to mid-period perpetuity growth")
        if self.terminal_method == "exit_multiple" and self.terminal_metric is None:
            raise SolverError("exit multiple method needs a terminal metric")
        if self.terminal_method == "perpetuity_growth":
            for r in self.discount_rates:
                for g in self.terminal_params:
                    if r <= g:
                        raise SolverError(f"discount rate {r}% must exceed growth {g}%")


@dataclass(frozen=True)
class PointValue:
    discount_rate: float
    terminal_param: float
    pv_cash_flows: float
    terminal_value: float
    pv_terminal_value: float
    enterprise_value: float  # equals equity value for equity-level models
    equity_value: float
    per_share: float


def discount_times(n: int, first_fraction: float, mid: bool) -> tuple[list[float], float]:
    """Discount time (years) of each cash flow and the end of the horizon."""
    times: list[float] = []
    elapsed = 0.0
    for i in range(n):
        length = first_fraction if i == 0 else 1.0
        times.append(elapsed + length / 2.0 if mid else elapsed + length)
        elapsed += length
    return times, elapsed


def value_at(inp: DcfInputs, r_pct: float, param: float) -> PointValue:
    inp.validate()
    r = r_pct / 100.0
    times, horizon = discount_times(len(inp.cash_flows), inp.first_period_fraction,
                                    inp.mid_period)
    pv = 0.0
    for i, (cf, t) in enumerate(zip(inp.cash_flows, times, strict=True)):
        amount = cf * inp.first_period_fraction if i == 0 else cf
        pv += amount / (1.0 + r) ** t
    if inp.terminal_method == "perpetuity_growth":
        g = param / 100.0
        if r <= g:
            raise SolverError(f"discount rate {r_pct}% must exceed growth {param}%")
        tv = inp.cash_flows[-1] * (1.0 + g) / (r - g)
    else:
        assert inp.terminal_metric is not None
        tv = param * inp.terminal_metric
    pv_tv = tv / (1.0 + r) ** (horizon - 0.5 if inp.tv_mid else horizon)
    ev = pv + pv_tv
    net_debt = 0.0 if inp.level == "equity" else inp.net_debt
    equity = ev - net_debt + inp.other_adjustments
    return PointValue(r_pct, param, pv, tv, pv_tv, ev, equity, equity / inp.diluted_shares)


def value_range(inp: DcfInputs) -> tuple[float, float, list[PointValue]]:
    """Per-share low and high over the four grid corners, plus the corner values."""
    corners = [value_at(inp, r, p) for r in inp.discount_rates for p in inp.terminal_params]
    vals = [c.per_share for c in corners]
    return min(vals), max(vals), corners


def midpoint_inputs(inp: DcfInputs) -> tuple[float, float]:
    return (sum(inp.discount_rates) / 2.0, sum(inp.terminal_params) / 2.0)


def midpoint_value(inp: DcfInputs) -> PointValue:
    r, p = midpoint_inputs(inp)
    return value_at(inp, r, p)


def with_change(inp: DcfInputs, change: str, amount: float) -> DcfInputs:
    """Apply one sensitivity change. Rates and growth in percentage points."""
    if change == "discount_rate":
        return replace(inp, discount_rates=(inp.discount_rates[0] + amount,
                                            inp.discount_rates[1] + amount))
    if change in ("terminal_growth", "exit_multiple"):
        return replace(inp, terminal_params=(inp.terminal_params[0] + amount,
                                             inp.terminal_params[1] + amount))
    if change == "net_debt_pct":
        return replace(inp, net_debt=inp.net_debt * (1.0 + amount / 100.0))
    raise SolverError(f"unknown change {change}")


def trace(inp: DcfInputs, corners: list[PointValue]) -> dict[str, Any]:
    times, horizon = discount_times(len(inp.cash_flows), inp.first_period_fraction,
                                    inp.mid_period)
    return dict(
        convention="mid-period" if inp.mid_period else "end-of-period",
        terminal_value_timing="half a year before horizon end" if inp.tv_mid else "horizon end",
        discount_times=[round(t, 6) for t in times],
        horizon_years=round(horizon, 6),
        corners=[{k: round(v, 6) for k, v in asdict(c).items()} for c in corners],
    )
