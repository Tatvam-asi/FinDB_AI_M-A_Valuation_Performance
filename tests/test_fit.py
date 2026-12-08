from __future__ import annotations

from opiniobench.data.release import Release
from opiniobench.solvers.report import reproduce_all, summarise


def _by_deal(release: Release) -> dict[str, list]:
    out: dict[str, list] = {}
    for r in reproduce_all(release):
        out.setdefault(r.deal_id[:10], []).append(r)
    return out


def test_statuses(release: Release) -> None:
    by = _by_deal(release)
    assert all(r.status == "reproduced" for r in by["DA-9900001"])
    assert by["DA-9900005"][0].status == "miss"
    assert "stock-based" in (by["DA-9900005"][0].reason or "")
    assert by["DA-9900008"][0].reason.startswith("missing:terminal_growth")
    assert by["DA-9900009"][0].status == "excluded"
    assert by["DA-9900010"][0].reason.startswith("terminal_metric_unavailable")
    assert by["DA-9900011"][0].reason == "missing:bridge_absent"


def test_convention_search_finds_unstated_mid_year(release: Release) -> None:
    by = _by_deal(release)
    lind = next(r for r in by["DA-9900003"] if "lindqvist" in r.dcf_id)
    assert lind.convention_inferred and lind.inputs is not None and lind.inputs.mid_period
    whit = next(r for r in by["DA-9900003"] if "whitcombe" in r.dcf_id)
    assert whit.convention_inferred and whit.inputs is not None and not whit.inputs.mid_period


def test_stated_convention_not_searched(release: Release) -> None:
    """A stated mid-year convention is never replaced by end-of-period; only the terminal
    value timing (not disclosed) is searched for perpetuity growth."""
    r = _by_deal(release)["DA-9900002"][0]
    assert "end-of-period" not in r.alt_residuals
    assert r.inputs is not None and r.inputs.mid_period and not r.inputs.tv_mid
    assert set(r.alt_residuals) == {"mid-period", "mid-period, TV half a year early"}


def test_rounded_range_within_tolerance(release: Release) -> None:
    hal = next(r for r in _by_deal(release)["DA-9900007"] if "halcyon" in r.dcf_id)
    assert hal.status == "reproduced" and 0 < (hal.residual or 0) < 0.01


def test_acceptance(release: Release) -> None:
    s = summarise(reproduce_all(release))
    assert s["acceptance_met"]
    assert s["candidates"] == 12


def test_tv_timing_found_by_search(release: Release) -> None:
    """Review M3: deal 12's banker discounts the perpetuity-growth TV half a year early."""
    r = next(r for r in _by_deal(release)["DA-9900012"] if r.dcf_id.endswith("dcf1"))
    assert r.status == "reproduced" and r.inputs is not None and r.inputs.tv_mid
    assert r.convention_inferred
