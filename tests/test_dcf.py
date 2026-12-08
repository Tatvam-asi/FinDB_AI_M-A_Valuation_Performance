"""Hand-worked DCF fixtures. Expected values are worked by hand in the comments."""

from __future__ import annotations

from datetime import date

import pytest

from opiniobench.solvers.dcf import (
    DcfInputs,
    SolverError,
    midpoint_value,
    value_at,
    value_range,
    with_change,
)
from opiniobench.solvers.fit import first_period, parse_date, residual


def base(**kw: object) -> DcfInputs:
    d: dict[str, object] = dict(
        cash_flows=(100.0, 110.0, 121.0), years=(2025, 2026, 2027), first_period_fraction=1.0,
        discount_rates=(10.0, 10.0), terminal_method="perpetuity_growth",
        terminal_params=(2.0, 2.0), terminal_metric=None, mid_period=False, level="enterprise",
        net_debt=50.0, other_adjustments=0.0, diluted_shares=10.0,
    )
    d.update(kw)
    return DcfInputs(**d)  # type: ignore[arg-type]


def test_perpetuity_end_of_period() -> None:
    # PV of CFs: 100/1.1 + 110/1.1^2 + 121/1.1^3 = 90.9091 * 3 = 272.7273
    # TV = 121 * 1.02 / 0.08 = 1542.75 ; PV TV = 1542.75 / 1.331 = 1159.0909
    # EV = 1431.8182 ; equity = 1381.8182 ; per share = 138.18182
    v = value_at(base(), 10.0, 2.0)
    assert v.pv_cash_flows == pytest.approx(272.72727, abs=1e-4)
    assert v.terminal_value == pytest.approx(1542.75, abs=1e-9)
    assert v.pv_terminal_value == pytest.approx(1159.09091, abs=1e-4)
    assert v.per_share == pytest.approx(138.181818, abs=1e-5)


def test_perpetuity_mid_period() -> None:
    # Each CF is 90.9091 * 1.1^0.5 = 95.34626 when discounted half a year less: 286.03878
    # TV still discounted 3 years: 1159.09091 ; EV = 1445.12969 ; per share 139.512969
    v = value_at(base(mid_period=True), 10.0, 2.0)
    assert v.pv_cash_flows == pytest.approx(286.03878, abs=1e-4)
    assert v.per_share == pytest.approx(139.512969, abs=1e-5)


def test_exit_multiple() -> None:
    # TV = 8.0 x 200 = 1600 ; PV TV = 1600 / 1.331 = 1202.10368 ; EV = 1474.83095
    v = value_at(base(terminal_method="exit_multiple", terminal_params=(8.0, 8.0),
                      terminal_metric=200.0), 10.0, 8.0)
    assert v.terminal_value == 1600.0
    assert v.enterprise_value == pytest.approx(1474.83095, abs=1e-4)
    assert v.per_share == pytest.approx(142.483095, abs=1e-5)


def test_stub_period_end_of_period() -> None:
    # first fraction 0.5: CF1 = 50 at t=0.5, CF2 = 110 at t=1.5, CF3 = 121 at t=2.5
    # 50/1.1^0.5 = 47.67313 ; 110/1.1^1.5 = 95.34626 ; 121/1.1^2.5 = 95.34626
    # TV 1542.75 at t=2.5: 1542.75 / 1.1^2.5 = 1215.66482
    v = value_at(base(first_period_fraction=0.5), 10.0, 2.0)
    assert v.pv_cash_flows == pytest.approx(238.36565, abs=1e-4)
    assert v.pv_terminal_value == pytest.approx(1215.66482, abs=1e-4)


def test_equity_level_ignores_net_debt() -> None:
    v = value_at(base(level="equity", net_debt=999.0), 10.0, 2.0)
    assert v.equity_value == pytest.approx(v.enterprise_value)


def test_net_cash_adds() -> None:
    a = value_at(base(net_debt=50.0), 10.0, 2.0)
    b = value_at(base(net_debt=-50.0), 10.0, 2.0)
    assert b.per_share - a.per_share == pytest.approx(10.0)


def test_range_corners_monotone() -> None:
    inp = base(discount_rates=(9.0, 11.0), terminal_params=(1.5, 2.5))
    lo, hi, corners = value_range(inp)
    assert lo == pytest.approx(value_at(inp, 11.0, 1.5).per_share)
    assert hi == pytest.approx(value_at(inp, 9.0, 2.5).per_share)
    assert len(corners) == 4


def test_growth_above_rate_rejected() -> None:
    with pytest.raises(SolverError):
        value_at(base(terminal_params=(10.0, 10.0)), 10.0, 10.0)


def test_sensitivity_changes() -> None:
    inp = base(discount_rates=(9.0, 11.0), terminal_params=(1.5, 2.5))
    up = midpoint_value(with_change(inp, "discount_rate", 1.0))
    assert up.discount_rate == pytest.approx(11.0)
    assert up.per_share < midpoint_value(inp).per_share
    nd = midpoint_value(with_change(inp, "net_debt_pct", 10.0))
    assert midpoint_value(inp).per_share - nd.per_share == pytest.approx(0.5)


def test_roundtrip_dict() -> None:
    inp = base()
    assert DcfInputs.from_dict(inp.to_dict()) == inp


@pytest.mark.parametrize(("valuation", "fye", "first", "frac"), [
    ("December 31, 2022", "1231", 2023, 1.0),
    ("March 31, 2024", "1231", 2024, 0.75),
    ("June 30, 2025", "1231", 2025, 0.5),
    ("September 30, 2025", "1231", 2025, 0.25),
    ("June 30, 2025", "0630", 2026, 1.0),
    ("December 31, 2025", "0630", 2026, 0.5),
])
def test_first_period(valuation: str, fye: str, first: int, frac: float) -> None:
    d = parse_date(valuation)
    assert d is not None
    assert first_period(d, fye) == (first, pytest.approx(frac))


def test_first_period_actual_days_when_not_month_end() -> None:
    assert first_period(date(2025, 12, 15), "1231")[1] == pytest.approx(16 / 365)


def test_residual() -> None:
    assert residual((101.0, 99.0), (100.0, 100.0)) == pytest.approx(0.01)


def test_tv_half_year_early() -> None:
    # same as test_perpetuity_mid_period, but TV 1542.75 discounted at 2.5 years:
    # 1542.75 / 1.1^2.5 = 1215.66482 ; EV = 286.03878 + 1215.66482 = 1501.7036
    v = value_at(base(mid_period=True, tv_mid=True), 10.0, 2.0)
    assert v.pv_terminal_value == pytest.approx(1215.66482, abs=1e-4)
    assert v.enterprise_value == pytest.approx(1501.7036, abs=1e-3)
    with pytest.raises(SolverError):
        value_at(base(tv_mid=True), 10.0, 2.0)  # only with mid-period discounting
