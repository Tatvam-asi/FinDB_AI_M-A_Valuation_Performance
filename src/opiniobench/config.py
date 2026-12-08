# SPDX-License-Identifier: Apache-2.0
"""Paths and configuration (config/benchmark.toml, config/models.toml)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
RUNS_DIR = ROOT / "runs"  # model cache and spend ledger: shared by every build
DOCS_DIR = ROOT / "docs"
PAPER_DIR = ROOT / "paper"  # paper skeleton (source)
KEY_FILE = ROOT / ".opiniobench_key"  # gitignored passphrase file
FIXTURE_OUTPUT_DIR = ROOT / "build" / "fixture"  # gitignored: outputs of a synthetic build


def _outputs(base: Path) -> dict[str, Path]:
    """The folders a build writes, under ``base``."""
    return dict(
        DATASET_DIR=base / "dataset",
        BUILD_DIR=base / "dataset" / "build",  # gitignored: generated dataset before splitting
        PUBLIC_DIR=base / "dataset" / "public",  # tracked: public split only
        PRIVATE_DIR=base / "dataset" / "private",  # gitignored: validation + test
        RELEASES_DIR=base / "releases",
        RESULTS_DIR=base / "results",
        REPORTS_DIR=base / "reports",
        SITE_DIR=base / "site",
        REVIEW_DIR=base / "review",
        PAPER_BUILD_DIR=base / "paper" / "build",
    )


# Output folders. Code reads them as ``config.NAME`` when it runs, so ``use_outputs`` can
# move all of them at once: a build from a synthetic (fixture) release writes under
# FIXTURE_OUTPUT_DIR and never over the shipped public split, results or reports.
SHIPPED = _outputs(ROOT)
OUTPUT_BASE = ROOT
DATASET_DIR = SHIPPED["DATASET_DIR"]
BUILD_DIR = SHIPPED["BUILD_DIR"]
PUBLIC_DIR = SHIPPED["PUBLIC_DIR"]
PRIVATE_DIR = SHIPPED["PRIVATE_DIR"]
RELEASES_DIR = SHIPPED["RELEASES_DIR"]
RESULTS_DIR = SHIPPED["RESULTS_DIR"]
REPORTS_DIR = SHIPPED["REPORTS_DIR"]
SITE_DIR = SHIPPED["SITE_DIR"]
REVIEW_DIR = SHIPPED["REVIEW_DIR"]
PAPER_BUILD_DIR = SHIPPED["PAPER_BUILD_DIR"]


def use_outputs(synthetic: bool) -> Path:
    """Point every output folder at the shipped layout (a real release) or at
    FIXTURE_OUTPUT_DIR (a synthetic one), and return the base. The model cache and the
    spend ledger in RUNS_DIR stay shared, so the cap counts every paid call."""
    base = FIXTURE_OUTPUT_DIR if synthetic else ROOT
    globals().update(OUTPUT_BASE=base, **_outputs(base))
    return base


def is_shipped(path: Path) -> bool:
    """Whether ``path`` is one of the shipped output folders."""
    return path in SHIPPED.values()

ENV_RELEASE = "OPINIOBENCH_RELEASE"
ENV_PASSPHRASE = "OPINIOBENCH_PASSPHRASE"


@dataclass(frozen=True)
class Settings:
    raw: dict[str, Any]

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.raw.get(section, {}).get(key, default)

    @property
    def name(self) -> str:
        return str(self.get("benchmark", "name", "OpinioBench"))

    @property
    def dataset_version(self) -> str:
        return str(self.get("benchmark", "dataset_version", "0.0.0"))

    @property
    def canary(self) -> str:
        return str(self.get("benchmark", "canary"))

    @property
    def cutoff(self) -> date:
        return date.fromisoformat(str(self.get("splits", "held_out_cutoff")))

    @property
    def seed(self) -> int:
        return int(self.get("generation", "seed", 0))


def _load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def scrub_paths(obj: Any) -> Any:
    """Replace the home directory with "~" in every string of a JSON-like object, so files
    meant for publication never carry a username or local folder names."""
    home = str(Path.home())
    if isinstance(obj, str):
        return obj.replace(home, "~")
    if isinstance(obj, dict):
        return {k: scrub_paths(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [scrub_paths(v) for v in obj]
    return obj


def load_dotenv(path: Path | None = None) -> list[str]:
    """Load KEY=VALUE lines from the project's gitignored .env into the environment,
    without overriding variables already set. Returns the names loaded (never values)."""
    env_file = path or ROOT / ".env"
    loaded: list[str] = []
    if not env_file.exists():
        return loaded
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings(_load_toml(CONFIG_DIR / "benchmark.toml"))


@lru_cache(maxsize=1)
def models_config() -> dict[str, Any]:
    path = CONFIG_DIR / "models.toml"
    return _load_toml(path) if path.exists() else {}


def resolve_release_path(explicit: str | Path | None = None) -> tuple[Path, bool]:
    """Return (path, is_fixture).

    Order: explicit argument, $OPINIOBENCH_RELEASE, configured release path,
    and finally the synthetic fixture release (is_fixture=True).
    """
    s = settings()
    # An explicitly requested release must exist: never fall back silently.
    for cand in (explicit, os.environ.get(ENV_RELEASE)):
        if cand:
            p = _abs(cand)
            if not p.exists():
                raise FileNotFoundError(f"release path does not exist: {p}")
            return p, False
    configured = s.get("source", "release_path")
    if configured and _abs(configured).exists():
        return _abs(configured), False
    if configured and _abs(configured).name == "latest":
        # the DealAssumptions project writes versioned folders (releases/v0.1.0/ ...)
        newest = newest_release(_abs(configured).parent)
        if newest is not None:
            return newest, False
    return _abs(s.get("source", "fixture_release_path")), True


def newest_release(releases_dir: Path) -> Path | None:
    """Highest-versioned releases/v<major>.<minor>.<patch>/ folder holding data, if any."""
    import re

    found = []
    for d in releases_dir.glob("v*") if releases_dir.exists() else []:
        m = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", d.name)
        if m and d.is_dir() and (any(d.glob("*.sqlite")) or any(d.glob("*.parquet"))
                                 or any(d.glob("parquet/*.parquet"))):
            found.append((tuple(int(x) for x in m.groups()), d))
    return max(found)[1] if found else None


def _abs(p: str | Path) -> Path:
    path = Path(p)
    return path if path.is_absolute() else (ROOT / path).resolve()
