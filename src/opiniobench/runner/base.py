# SPDX-License-Identifier: Apache-2.0
"""Provider-agnostic model client interface."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from opiniobench.data.release import Release
from opiniobench.tasks.schema import Task


def attested(entry: dict[str, Any], key: str) -> bool:
    """True only when the operator set ``key = true`` in config/models.toml as a TOML
    boolean. A quoted string ("false" or "true"), a number or any other value is not an
    attestation, so the run is refused (review 2026-12-07, pass 4). Used for ``terms_ok``,
    ``isolation_confirmed``, ``web_block_verified`` and ``auth_verified``."""
    return entry.get(key) is True


@dataclass(frozen=True)
class Rates:
    """USD per million tokens for one request."""

    input: float  # ordinary (uncached) input
    cache_read: float
    cache_write: float  # the default cache lifetime
    output: float


def rates(entry: dict[str, Any], input_tokens: float) -> Rates:
    """The prices of one request that has ``input_tokens`` input tokens in all (cache reads
    and writes included). Above ``long_context_threshold_tokens`` the whole request is
    billed at the long-context rates: input, cache read and cache write prices times
    ``long_context_input_multiplier``, output times ``long_context_output_multiplier``
    (OpenAI GPT-6 Astra: above 272K input tokens, 2x and 1.5x; review 2026-12-08). Without
    a configured price, a cache read costs 0.1x input and a cache write 1.25x input."""
    pin = float(entry.get("price_input_per_mtok", 0))
    pout = float(entry.get("price_output_per_mtok", 0))
    read = float(entry.get("price_cache_read_per_mtok", pin * 0.1))
    write = float(entry.get("price_cache_write_per_mtok", pin * 1.25))
    limit = entry.get("long_context_threshold_tokens")
    if limit is not None and input_tokens > float(limit):
        mi = float(entry.get("long_context_input_multiplier", 1))
        mo = float(entry.get("long_context_output_multiplier", 1))
        return Rates(pin * mi, read * mi, write * mi, pout * mo)
    return Rates(pin, read, write, pout)


@dataclass
class ModelResponse:
    text: str  # raw final output (the grader extracts the answer from it)
    model_reported: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None  # billed or estimated API cost; 0 for subscription CLIs
    reported_cost_estimate: float | None = None  # client-side estimate a CLI prints, if any
    latency_s: float | None = None
    stop_reason: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TransientError(RuntimeError):
    """Retryable: rate limit, server error, timeout.

    ``maybe_billed`` says whether the provider may have accepted (and charged for) the
    request: true for a timeout or a connection lost after sending, false for a rejection
    before any work (rate limit, overload). The runner keeps the budget reservation of a
    call that may have been billed (runner/run.py, ``SpendGuard``)."""

    def __init__(self, msg: str = "", maybe_billed: bool = True) -> None:
        super().__init__(msg)
        self.maybe_billed = maybe_billed


class Rejected(RuntimeError):
    """The provider refused the request before doing any work (a 4xx status other than a
    rate limit): not retried, nothing billed."""


class ContextExceeded(RuntimeError):
    """The task's material does not fit the model's context window (a full filing above
    about 1M tokens): a limit of the track, not an answer; the task is left out of that
    model's score on that track and counted."""


class NotRunnable(RuntimeError):
    """The model cannot be run here (not installed, not signed in, no key, terms)."""


class ModelClient(Protocol):
    name: str
    kind: str  # baseline | agent_cli | api

    def preflight(self) -> dict[str, Any]:
        """Raise NotRunnable with a reason, or return environment facts (versions etc.)."""
        ...

    def answer(self, task: Task, rel: Release, track: str, workdir: Any = None) -> ModelResponse:
        ...
