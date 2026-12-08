# SPDX-License-Identifier: Apache-2.0
"""Read-only access to a DealAssumptions data release.

The release schema is defined by the sibling project (``dealassumptions``,
schema 1.0.0 at the time of writing). This module never imports that project;
it reads its SQLite file (or one Parquet file per table) and adapts.

Hard rule 1 is enforced here: a value is *verified* only when

* its row is eligible: no failed validation check on any field of the row and
  no review-queue item targeting the row (any status, unless configured), and
* the value is non-null, has at least one evidence row whose quote was located
  in the source text (``char_start`` not null), and has at least one passed
  ``quote_in_source`` check.

Everything downstream (task generation, ground truth, stated inputs) must go
through :meth:`Release.verified` or :meth:`Release.verified_row`.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from opiniobench.config import resolve_release_path, settings

SUPPORTED_SCHEMA_MAJORS = ("1", "2")  # 2.0.0: DealAssumptions 0.2.0

# Tables and primary keys of the dealassumptions schema 1.x that we read.
PK: dict[str, str] = {
    "companies": "cik",
    "filings": "accession",
    "deals": "deal_id",
    "advisors": "advisor_id",
    "analyses": "analysis_id",
    "dcf_assumptions": "dcf_id",
    "projections": "projection_id",
    "comps": "comp_id",
    "precedents": "precedent_id",
    # Proposed extension (not in schema 1.0.0): per-share bridge items of a DCF.
    "valuation_bridges": "bridge_id",
}
EXTRACTED_TABLES = (
    "deals", "advisors", "analyses", "dcf_assumptions", "projections", "valuation_bridges",
)
OPTIONAL_TABLES = ("comps", "precedents", "valuation_bridges", "sections", "companies")
REQUIRED_TABLES = (
    "deals", "filings", "advisors", "analyses", "dcf_assumptions", "projections",
    "evidence", "validation_results", "review_queue",
)
JSON_COLUMNS = {"null_reasons", "tickers", "exchanges", "filer_ciks", "multiples",
                "other_adjustments"}
BOOL_COLUMNS = {"is_going_private", "is_canonical", "is_primary", "is_main_body",
                "mid_year_convention", "passed"}
# Review statuses that still admit the stored value when configured to.
ADMITTED_REVIEW_STATUSES = {"accepted_pass1"}


class ReleaseError(RuntimeError):
    pass


# --------------------------------------------------------- numbers in quotes

SCALES: dict[str | None, Decimal] = {
    None: Decimal(1), "": Decimal(1), "one": Decimal(1), "unit": Decimal(1),
    "none": Decimal(1), "thousand": Decimal(10) ** 3, "million": Decimal(10) ** 6,
    "billion": Decimal(10) ** 9,
}
_NUM_TOKEN = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
                        r"(?![\d]|[.,]\d)")


def _signed_tokens(text: str) -> list[tuple[int, int, Decimal]]:
    """(start, end, value) of every complete number in ``text``, sign included."""
    out: list[tuple[int, int, Decimal]] = []
    for m in _NUM_TOKEN.finditer(text):
        v = Decimal(m.group(1).replace(",", ""))
        j = m.start() - 1 if text[m.start() - 1:m.start()] == "$" else m.start()
        before, after = text[:j], text[m.end():]
        neg = (before[-1:] in ("-", "\u2212") and not re.search(r"[\w%)]$", before[:-1])) \
            or (bool(re.search(r"\(\s*\$?\s*$", text[:m.start()]))
                and bool(re.match(r"\s*\)", after))) \
            or bool(re.search(r"\b(?:negative|minus)\s*\$?\s*$", text[:m.start()], re.I))
        out.append((m.start(), m.end(), -v if neg else v))
    return out


def signed_numbers(text: str) -> list[Decimal]:
    """Every complete number in ``text`` with its sign: "-5", "−$5", "$(5)", "($5)" and
    "negative $5" are negative; the dash of a range ("2025-2030", "$43.00 - $52.25") is
    not a sign."""
    return [v for _, _, v in _signed_tokens(text)]


def numbers_in_span(text: str, start: int, end: int, margin: int = 40) -> list[Decimal]:
    """The complete signed numbers that lie wholly inside ``text[start:end]``, read in the
    filing around the span: offsets that clip a number ("25" out of "$125") or its sign
    ("5" out of "-5") yield the filing's number, not the clipped one (review 2026-12-06,
    round 2)."""
    a = max(0, start - margin)
    window = text[a:min(len(text), end + margin)]
    return [v for s, e, v in _signed_tokens(window) if a + s >= start and a + e <= end]


def written_number(value_as_written: Any) -> Decimal | None:
    """The signed value of a ``value_as_written`` such as "3,775", "-21.9" or "(21.9)"."""
    s = str(value_as_written or "").strip()
    neg = s.startswith(("-", "\u2212")) or (s.startswith("(") and s.endswith(")"))
    s = re.sub(r"[\s$,()\-\u2212]", "", s)
    if not re.fullmatch(r"\d+(?:\.\d+)?|\.\d+", s):
        return None
    v = Decimal(s)
    return -v if neg else v


def quote_supports(quote: str, value_as_written: Any, scale: Any, stored: Any,
                   numbers: list[Decimal] | None = None) -> bool:
    """The quote states the value as written, sign included, as a whole number (not a
    substring: "$125" does not support "25"), and the value as written times its scale is
    the stored number. ``numbers``: the quote's numbers as read in the filing
    (``numbers_in_span``), which the loader passes so a clipped span cannot help."""
    written = written_number(value_as_written)
    if written is None or isinstance(stored, bool) or not isinstance(stored, (int, float)):
        return False
    found = signed_numbers(quote) if numbers is None else numbers
    if scale not in SCALES or written not in found:
        return False
    expect = written * SCALES[scale]
    return abs(Decimal(repr(float(stored))) - expect) <= Decimal("1e-9") * max(Decimal(1),
                                                                               abs(expect))


def release_is_synthetic(path: str | Path | None = None) -> bool:
    """Whether the release ``Release.open(path)`` would open is synthetic: the same check
    as ``Release.is_fixture`` (the fixture fallback, or a manifest or metadata flag), so
    every command sends a build to the same folders (re-review 2026-12-08). The fixture
    fallback counts as synthetic even before it is built."""
    _, fallback = resolve_release_path(path)
    return fallback or Release.open(path).is_fixture


@dataclass
class Release:
    path: Path
    is_fixture: bool
    tables: dict[str, list[dict[str, Any]]]
    meta: dict[str, str]
    manifest: dict[str, Any]
    _evidence: dict[tuple[str, str, str], list[dict[str, Any]]] = field(default_factory=dict)
    _passed: dict[tuple[str, str, str], set[str]] = field(default_factory=dict)
    _failed_rows: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    _checked: set[tuple[str, str, str]] = field(default_factory=set)
    local_checks: dict[tuple[str, str, str], bool] = field(default_factory=dict)
    _reviewed_rows: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    _by_pk: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    _texts: dict[tuple[str, str], str] = field(default_factory=dict)
    _by_deal: dict[str, dict[str, list[dict[str, Any]]]] = field(default_factory=dict)
    _ev_by_doc: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)

    # ------------------------------------------------------------------ build
    @classmethod
    def open(cls, path: str | Path | None = None) -> Release:
        root, is_fixture = resolve_release_path(path)
        if not root.exists():
            raise ReleaseError(
                f"no release at {root}; build the fixture release with `ob fixtures build`"
            )
        tables = _read_tables(root)
        missing = [t for t in REQUIRED_TABLES if t not in tables]
        if missing:
            raise ReleaseError(f"release at {root} lacks required tables: {missing}")
        meta = {r["key"]: r["value"] for r in tables.get("meta", [])}
        manifest_path = root / "manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        version = str(meta.get("schema_version") or manifest.get("schema_version") or "")
        if version and version.split(".")[0] not in SUPPORTED_SCHEMA_MAJORS:
            raise ReleaseError(f"unsupported dealassumptions schema version {version}")
        # a release that declares itself synthetic is a fixture however it was located
        synthetic = bool(manifest.get("synthetic")) or meta.get("synthetic_fixture") == "true"
        rel = cls(root, is_fixture or synthetic, tables, meta, manifest)
        rel._index()
        return rel

    def _index(self) -> None:
        for t, pk in PK.items():
            self._by_pk[t] = {str(r[pk]): r for r in self.tables.get(t, [])}
        for t, rows in self.tables.items():
            if rows and "deal_id" in rows[0]:
                idx: dict[str, list[dict[str, Any]]] = {}
                for r in rows:
                    idx.setdefault(str(r.get("deal_id")), []).append(r)
                self._by_deal[t] = idx
        for ev in self.tables["evidence"]:
            key = (ev["table_name"], str(ev["row_id"]), ev["field"])
            self._evidence.setdefault(key, []).append(ev)
            if ev.get("char_start") is not None:
                self._ev_by_doc.setdefault((ev["accession"], ev["filename"]), []).append(ev)
        for vr in self.tables["validation_results"]:
            key = (vr["table_name"], str(vr["row_id"]), vr["field"])
            self._checked.add(key)
            if vr["passed"]:
                self._passed.setdefault(key, set()).add(vr["check_name"])
            else:
                self._failed_rows.setdefault((vr["table_name"], str(vr["row_id"])), []).append(
                    f"{vr['field']}:{vr['check_name']}"
                )
        admit = bool(settings().get("source", "admit_resolved_review_items", False))
        for ri in self.tables["review_queue"]:
            if not ri.get("target_table") or ri.get("target_row_id") is None:
                continue
            if admit and ri.get("status") in ADMITTED_REVIEW_STATUSES:
                continue
            self._reviewed_rows.setdefault(
                (ri["target_table"], str(ri["target_row_id"])), []
            ).append(f"{ri['item_key']}:{ri['reason']}:{ri.get('status')}")

    # ------------------------------------------------------------- accessors
    @property
    def schema_version(self) -> str:
        return str(self.meta.get("schema_version") or self.manifest.get("schema_version") or "")

    @property
    def release_version(self) -> str:
        return str(self.manifest.get("release_version") or self.meta.get("release_version") or "")

    def rows(self, table: str) -> list[dict[str, Any]]:
        return self.tables.get(table, [])

    def get(self, table: str, pk: str) -> dict[str, Any] | None:
        return self._by_pk.get(table, {}).get(str(pk))

    def row_exclusion(self, table: str, row_id: str) -> str | None:
        """Why a row is excluded under hard rule 1, or None if eligible."""
        key = (table, str(row_id))
        if key in self._failed_rows:
            return "failed_validation:" + ",".join(sorted(self._failed_rows[key]))
        if key in self._reviewed_rows:
            return "in_review_queue:" + ",".join(sorted(self._reviewed_rows[key]))
        return None

    def verified(self, table: str, row: dict[str, Any], fld: str) -> bool:
        if row.get(fld) is None:
            return False
        row_id = str(row[PK[table]])
        if self.row_exclusion(table, row_id):
            return False
        evs = self._evidence.get((table, row_id, fld), [])
        if not any(e.get("char_start") is not None for e in evs):
            return False
        key = (table, row_id, fld)
        if key not in self._checked:
            # schema 2.0 added fields (implied enterprise and equity values) that the
            # upstream validator does not check yet: run the same quote_in_source check
            # here. A field the validator checked and failed is never re-admitted.
            return self._local_quote_check(key, evs, row[fld])
        return "quote_in_source" in self._passed.get(key, set())

    def _local_quote_check(self, key: tuple[str, str, str], evs: list[dict[str, Any]],
                           stored: Any) -> bool:
        """quote_in_source done locally, for a numeric field: the offsets lie inside the
        filing text, the quote is the text at those offsets (whitespace-normalised), the
        quote holds a complete signed number equal to the value as written, and that value
        times its scale equals the stored field."""
        if key in self.local_checks:
            return self.local_checks[key]
        ok = False
        for e in evs:
            if e.get("char_start") is None or e.get("char_end") is None \
                    or not e.get("accession"):
                continue
            try:
                text = self.text(e["accession"], e["filename"])
            except Exception:
                continue
            start, end = int(e["char_start"]), int(e["char_end"])
            if not 0 <= start < end <= len(text):
                continue
            span = " ".join(text[start:end].split())
            quote = " ".join(str(e.get("quote") or "").split())
            if span == quote and quote_supports(quote, e.get("value_as_written"),
                                                e.get("scale"), stored,
                                                numbers_in_span(text, start, end)):
                ok = True
                break
        self.local_checks[key] = ok
        return ok

    def verified_row(self, table: str, row: dict[str, Any], fields: Iterable[str]) -> bool:
        return all(self.verified(table, row, f) for f in fields)

    def evidence(self, table: str, row_id: str, fld: str) -> list[dict[str, Any]]:
        return [
            e for e in self._evidence.get((table, str(row_id), fld), [])
            if e.get("char_start") is not None
        ]

    # ------------------------------------------------------------------ text
    def text(self, accession: str, filename: str) -> str:
        key = (accession, filename)
        if key not in self._texts:
            doc = next(
                (d for d in self.rows("filing_documents")
                 if d["accession"] == accession and d["filename"] == filename),
                None,
            )
            if doc is not None and doc.get("text_path"):
                p = self._resolve_text_path(doc["text_path"])
                want = doc.get("text_sha256")
            else:
                # release layout without filing_documents: texts/<accession>/<filename>.txt,
                # hashed in the evidence rows (DealAssumptions release 0.1.0)
                p = self._resolve_text_path(f"texts/{accession}/{filename}.txt")
                evs = self._ev_by_doc.get(key, [])
                want = next((e.get("text_sha256") for e in evs if e.get("text_sha256")), None)
            txt = p.read_text(encoding="utf-8")
            if want and hashlib.sha256(txt.encode("utf-8")).hexdigest() != want:
                raise ReleaseError(f"text hash mismatch for {p}")
            self._texts[key] = txt
        return self._texts[key]

    def _resolve_text_path(self, rel: str) -> Path:
        cands = [self.path / rel, self.path.parent / rel]
        # releases/<v>/ inside the sibling project: also try the project root.
        cands += [p / rel for p in self.path.parents[:3]]
        for c in cands:
            if c.exists():
                return c
        raise ReleaseError(f"cached filing text not found: {rel}")

    def main_document(self, accession: str) -> tuple[str, str]:
        docs = [d for d in self.rows("filing_documents") if d["accession"] == accession]
        main = [d for d in docs if d.get("is_main_body") or d.get("is_primary")]
        if not main:
            # no document table: the document of this filing that the evidence quotes
            counts: dict[str, int] = {}
            for (acc, fname), evs in self._ev_by_doc.items():
                if acc == accession:
                    counts[fname] = counts.get(fname, 0) + len(evs)
            if counts:
                return accession, max(sorted(counts), key=lambda f: counts[f])
            raise ReleaseError(f"no primary document for {accession}")
        main.sort(key=lambda d: (not d.get("is_primary"), d.get("sequence") or 0))
        return accession, main[0]["filename"]

    def evidence_windows(self, accession: str, filename: str, pad: int = 1500
                         ) -> list[tuple[int, int, str]]:
        """Merged (start, end, heading) windows of +/-pad characters around every located
        evidence quote in one document: the section-track material when the release has no
        sections table. Every task of a deal gets the same windows."""
        spans = sorted((max(0, int(e["char_start"]) - pad), int(e["char_end"]) + pad,
                        str(e.get("section_heading") or "excerpt"))
                       for e in self._ev_by_doc.get((accession, filename), []))
        merged: list[tuple[int, int, str]] = []
        for s, e, h in spans:
            if merged and s <= merged[-1][1]:
                ps, pe, ph = merged[-1]
                merged[-1] = (ps, max(pe, e), ph)
            else:
                merged.append((s, e, h))
        return merged

    def has_evidence(self, accession: str | None) -> bool:
        return any(acc == accession for acc, _ in self._ev_by_doc)

    # ------------------------------------------------------------- deal view
    def deal_ids(self) -> list[str]:
        return sorted(str(d["deal_id"]) for d in self.rows("deals"))

    def deal_view(self, deal_id: str) -> DealView:
        deal = self.get("deals", deal_id)
        if deal is None:
            raise KeyError(deal_id)

        def of(table: str) -> list[dict[str, Any]]:
            return list(self._by_deal.get(table, {}).get(deal_id, []))

        filings = of("filings")
        canonical = deal.get("canonical_accession") or next(
            (f["accession"] for f in filings if f.get("is_canonical")), None
        )
        dates = [d for d in (_as_date(f.get("filed_date")) for f in filings) if d is not None]
        first = _as_date(deal.get("first_filing_date")) or (min(dates) if dates else None)
        sections = of("sections")
        return DealView(
            release=self, deal=deal, filings=filings, canonical_accession=canonical,
            first_filing_date=first, advisors=of("advisors"), analyses=of("analyses"),
            dcfs=of("dcf_assumptions"), projections=of("projections"),
            bridges=of("valuation_bridges"), comps=of("comps"), precedents=of("precedents"),
            sections=sections,
        )


@dataclass
class DealView:
    release: Release
    deal: dict[str, Any]
    filings: list[dict[str, Any]]
    canonical_accession: str | None
    first_filing_date: date | None
    advisors: list[dict[str, Any]]
    analyses: list[dict[str, Any]]
    dcfs: list[dict[str, Any]]
    projections: list[dict[str, Any]]
    bridges: list[dict[str, Any]]
    comps: list[dict[str, Any]]
    precedents: list[dict[str, Any]]
    sections: list[dict[str, Any]]

    @property
    def deal_id(self) -> str:
        return str(self.deal["deal_id"])

    @property
    def sector(self) -> str | None:
        return self.deal.get("sector")

    def advisor(self, advisor_id: str) -> dict[str, Any] | None:
        return next((a for a in self.advisors if a["advisor_id"] == advisor_id), None)

    def section_spans(self, kinds: Iterable[str]) -> list[dict[str, Any]]:
        ks = set(kinds)
        return sorted(
            (s for s in self.sections if s["kind"] in ks),
            key=lambda s: (s["accession"], s["filename"], s["char_start"]),
        )


# ----------------------------------------------------------------- reading


def _read_tables(root: Path) -> dict[str, list[dict[str, Any]]]:
    sqlite_files = sorted(root.glob("*.sqlite")) + sorted(root.glob("*.db"))
    if sqlite_files:
        return _read_sqlite(sqlite_files[0])
    parquet = sorted(root.glob("*.parquet")) or sorted((root / "parquet").glob("*.parquet"))
    if parquet:
        return _read_parquet(parquet)
    raise ReleaseError(f"no SQLite or Parquet files in {root}")


def _decode(col: str, v: Any) -> Any:
    if v is None:
        return None
    if col in JSON_COLUMNS and isinstance(v, str):
        return json.loads(v)
    if col in BOOL_COLUMNS and not isinstance(v, bool):
        return bool(v)
    return v


def _read_sqlite(path: Path) -> dict[str, list[dict[str, Any]]]:
    uri = f"file:{path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        out: dict[str, list[dict[str, Any]]] = {}
        for n in names:
            out[n] = [
                {k: _decode(k, r[k]) for k in r.keys()}  # noqa: SIM118
                for r in conn.execute(f'SELECT * FROM "{n}"')
            ]
        return out
    finally:
        conn.close()


def _read_parquet(files: list[Path]) -> dict[str, list[dict[str, Any]]]:
    import pyarrow.parquet as pq

    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in files:
        rows = pq.read_table(f).to_pylist()
        out[f.stem] = [{k: _decode(k, v) for k, v in r.items()} for r in rows]
    return dict(out)


def _as_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])
