from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from opiniobench import recon
from opiniobench.data.release import Release, ReleaseError


def test_open_fixture(release: Release) -> None:
    assert release.schema_version == "1.0.0"
    assert len(release.deal_ids()) == 12


def test_failed_validation_row_excluded(release: Release) -> None:
    dcf = next(d for d in release.rows("dcf_assumptions") if d["deal_id"].startswith("DA-9900009"))
    assert release.row_exclusion("dcf_assumptions", dcf["dcf_id"]).startswith("failed_validation")
    # every field of the row is unverified, not only the failed one
    assert not release.verified("dcf_assumptions", dcf, "discount_rate_low")


def test_review_queue_row_excluded(release: Release) -> None:
    rows = [p for p in release.rows("projections") if release.row_exclusion("projections",
                                                                             p["projection_id"])]
    assert len(rows) == 1
    assert not release.verified("projections", rows[0], "value")


def test_field_without_evidence_unverified(release: Release) -> None:
    adv = release.rows("advisors")[0]
    assert adv["contingent_fee_usd"] is not None
    assert not release.verified("advisors", adv, "contingent_fee_usd")
    assert release.verified("advisors", adv, "total_fee_usd")


def test_evidence_offsets_point_at_quote(release: Release) -> None:
    for ev in release.rows("evidence")[:200]:
        txt = release.text(ev["accession"], ev["filename"])
        assert txt[ev["char_start"]:ev["char_end"]] == ev["quote"]


def test_text_hash_mismatch_detected(fixture_release_path: Path, tmp_path: Path) -> None:
    import shutil

    copy = tmp_path / "rel"
    shutil.copytree(fixture_release_path, copy)
    f = next((copy / "filings").glob("*.txt"))
    f.write_text(f.read_text() + "tampered")
    rel = Release.open(copy)
    doc = next(d for d in rel.rows("filing_documents") if d["text_path"].endswith(f.name))
    with pytest.raises(ReleaseError):
        rel.text(doc["accession"], doc["filename"])


def test_missing_required_table(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite"
    sqlite3.connect(db).execute("CREATE TABLE deals (deal_id TEXT)").connection.commit()
    with pytest.raises(ReleaseError):
        Release.open(tmp_path)


def test_explicit_missing_path_raises() -> None:
    with pytest.raises(FileNotFoundError):
        Release.open("/nonexistent/release")


def test_recon_counts(release: Release) -> None:
    feas = recon.feasibility(release)
    assert feas["deals"] == 12
    assert feas["c_missing"].get("bridge_absent") == 1
    assert feas["c_missing"].get("row_excluded_rule1") == 1


def test_parquet_release(fixture_release_path: Path, tmp_path: Path) -> None:
    """A release shipped as one Parquet file per table loads like the SQLite one."""
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq

    out = tmp_path / "pq"
    shutil.copytree(fixture_release_path / "filings", out / "filings")
    shutil.copy(fixture_release_path / "manifest.json", out / "manifest.json")
    conn = sqlite3.connect(fixture_release_path / "dealassumptions.sqlite")
    conn.row_factory = sqlite3.Row
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        rows = [dict(r) for r in conn.execute(f'SELECT * FROM "{name}"')]
        cols = [d[1] for d in conn.execute(f'PRAGMA table_info("{name}")')]
        table = pa.table({c: [r[c] for r in rows] for c in cols}) if rows else pa.table(
            {c: pa.array([], type=pa.string()) for c in cols})
        pq.write_table(table, out / f"{name}.parquet")
    conn.close()
    a = Release.open(fixture_release_path)
    b = Release.open(out)
    assert b.deal_ids() == a.deal_ids()
    assert recon.feasibility(b)["upper_bounds"] == recon.feasibility(a)["upper_bounds"]


def test_newest_versioned_release_is_found(tmp_path: Path) -> None:
    """The DealAssumptions project writes releases/v0.1.0/ rather than releases/latest."""
    from opiniobench.config import newest_release

    for v in ("v0.1.0", "v0.10.0", "v0.2.0"):
        (tmp_path / v).mkdir()
        (tmp_path / v / "dealassumptions.sqlite").write_bytes(b"")
    (tmp_path / "v0.11.0").mkdir()  # empty folder: ignored
    assert newest_release(tmp_path) == tmp_path / "v0.10.0"
    assert newest_release(tmp_path / "missing") is None


# ---- local quote check (review 2026-12-06, finding 4) -----------------------------------


def test_signed_numbers_and_quote_support() -> None:
    from opiniobench.data.release import quote_supports, signed_numbers

    def nums(text: str) -> list[float]:
        return [float(x) for x in signed_numbers(text)]

    assert nums("of $(21.9) million to $33.9 million") == [-21.9, 33.9]
    assert nums("($72) million to ($55) million") == [-72, -55]
    assert nums("2025-2030; $43.00-$52.25; $3,775 - $4,794") == [
        2025, 2030, 43, 52.25, 3775, 4794]
    assert nums("-$5.2 and negative 3") == [-5.2, -3]
    # a substring is not the number: "$125 million" does not support "$25"
    assert not quote_supports("only $125 million", "25", "million", 25e6)
    assert quote_supports("$3,775 - $4,794", "3775", "million", 3775e6)
    assert quote_supports("of $43.00 to $52.25", "43", None, 43.0)
    # the sign and the scale must agree with the stored field
    assert quote_supports("$(21.9) million", "-21.9", "million", -21.9e6)
    assert not quote_supports("$(21.9) million", "-21.9", "million", 21.9e6)
    assert not quote_supports("$21.9 million", "21.9", "million", 21.9e3)
    assert not quote_supports("$21.9 million", "21.9", "lakh", 21.9e6)
    assert not quote_supports("Management Case", "Management Case", None, "Management Case")


def _one_value_release(tmp_path: Path, text: str, quote: str, start: int, end: int,
                       written: str, stored: float) -> Release:
    """A release with one DCF whose implied equity value the upstream validator did not
    check, so the loader runs its own quote check."""
    tables: dict[str, list[dict]] = {t: [] for t in (
        "deals", "filings", "advisors", "analyses", "dcf_assumptions", "projections",
        "evidence", "validation_results", "review_queue")}
    tables["dcf_assumptions"] = [{"dcf_id": "D1", "deal_id": "X",
                                  "implied_equity_value_low": stored}]
    tables["evidence"] = [{"table_name": "dcf_assumptions", "row_id": "D1",
                           "field": "implied_equity_value_low", "accession": "A",
                           "filename": "f.htm", "quote": quote, "char_start": start,
                           "char_end": end, "value_as_written": written, "scale": "million"}]
    rel = Release(tmp_path, False, tables, {}, {})
    rel._index()
    rel._texts[("A", "f.htm")] = text
    return rel


def test_local_quote_check_on_a_release(tmp_path: Path) -> None:
    text = "The implied equity value range was $125 million to $140 million."
    q = "$125 million to $140 million"
    i = text.index(q)
    ok = _one_value_release(tmp_path, text, q, i, i + len(q), "125", 125e6)
    assert ok.verified("dcf_assumptions", ok.rows("dcf_assumptions")[0],
                       "implied_equity_value_low")
    for written, stored, start, end in (("25", 25e6, i, i + len(q)),   # substring of $125
                                        ("125", 12.5e6, i, i + len(q)),  # scale disagrees
                                        ("125", 125e6, i, len(text) + 5)):  # out of bounds
        bad = _one_value_release(tmp_path, text, q, start, end, written, stored)
        assert not bad.verified("dcf_assumptions", bad.rows("dcf_assumptions")[0],
                                "implied_equity_value_low"), (written, stored, end)


def test_clipped_span_never_verifies_part_of_a_number(tmp_path: Path) -> None:
    """Round 2 of the review: offsets that select "25" out of "$125", or "1,234" out of
    "1,234.5", or "5.0" out of "-5.0", are read in the filing, so the clipped number does
    not verify."""
    from opiniobench.data.release import numbers_in_span

    text = "The implied equity value was $125 million; net debt was $(5.0) million; 1,234.5."
    for quote, written, stored in (("25", "25", 25e6), ("234.5", "234.5", 234.5e6),
                                   ("1,234", "1234", 1234e6), ("5.0", "5.0", 5e6)):
        i = text.index(quote) if quote != "25" else text.index("125") + 1
        bad = _one_value_release(tmp_path, text, quote, i, i + len(quote), written, stored)
        assert not bad.verified("dcf_assumptions", bad.rows("dcf_assumptions")[0],
                                "implied_equity_value_low"), quote
    i = text.index("5.0")  # the sign outside the span still comes from the filing
    assert numbers_in_span(text, i, i + 3) == [Decimal("-5.0")]
    good = _one_value_release(tmp_path, text, "5.0", i, i + 3, "-5.0", -5e6)
    assert good.verified("dcf_assumptions", good.rows("dcf_assumptions")[0],
                         "implied_equity_value_low")
