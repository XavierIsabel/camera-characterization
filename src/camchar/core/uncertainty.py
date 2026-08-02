"""Uncertainty representation and the bootstrap harness.

Policy (see the design doc, section 7):

* Every number the tool reports is an :class:`Estimate` carrying a **standard
  uncertainty at k=1** (one sigma). One convention, everywhere. No mixing of
  1-sigma here and 95% CI there.

* Uncertainty is obtained by **bootstrapping the whole derivation**, not by
  per-formula error algebra. The reason is correlation: system gain ``K``
  divides into nearly every electron-unit quantity, so

      read_noise_e = sigma_DN / K
      full_well_e  = mu_sat  / K
      dynamic_range = full_well_e / read_noise_e = mu_sat / sigma_DN

  and ``K`` *cancels exactly*. Dynamic range is more certain than either of
  its inputs. Blind quadrature would count K's error twice and overstate it.
  Resampling the frames and re-running the entire chain reproduces that
  cancellation for free, along with every other correlation we did not think
  to derive.

* Type B contributions the bootstrap cannot see (quantization, measured source
  drift, temperature drift, finite spatial sample) are added explicitly in
  quadrature and kept as named terms so the report can rank them.

The ranked :meth:`Estimate.budget` is what makes an uncertainty actionable:
"read noise = 6.83 +/- 0.11 e- (+/-1.6%), 94% of which is K" tells you that
taking more dark frames will not help.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

import numpy as np

# Standard uncertainty of a value rounded to the nearest integer DN: a uniform
# distribution of width 1 has standard deviation 1/sqrt(12).
QUANTIZATION_U_DN = 1.0 / math.sqrt(12.0)


class Status(str, Enum):
    """Precondition state of a metric. A bare number never appears without one."""

    OK = "OK"
    DEGRADED = "DEGRADED"
    NOT_MEASURED = "NOT_MEASURED"
    INVALID = "INVALID"

    @property
    def is_usable(self) -> bool:
        """Whether downstream metrics may be derived from this one."""
        return self in (Status.OK, Status.DEGRADED)


#: Order used when several inputs of differing status are combined. The worst wins.
_STATUS_SEVERITY = {
    Status.OK: 0,
    Status.DEGRADED: 1,
    Status.NOT_MEASURED: 2,
    Status.INVALID: 3,
}


@dataclass(frozen=True)
class ErrorTerm:
    """One named contribution to a metric's combined uncertainty.

    ``contribution`` is a standard uncertainty expressed in the *same unit as
    the metric's value*, so terms combine in quadrature and their share of the
    total variance is directly comparable.
    """

    name: str
    contribution: float
    kind: str = "A"  # "A" = statistical, "B" = evaluated by other means (GUM)
    note: str = ""

    def __post_init__(self) -> None:
        if self.kind not in ("A", "B"):
            raise ValueError(f"ErrorTerm.kind must be 'A' or 'B', got {self.kind!r}")
        if self.contribution < 0 or not math.isfinite(self.contribution):
            raise ValueError(
                f"ErrorTerm {self.name!r} contribution must be finite and "
                f"non-negative, got {self.contribution!r}"
            )


@dataclass(frozen=True)
class Estimate:
    """A measured value with its standard uncertainty (k=1) and provenance.

    Attributes:
        value: The measured value. NaN when ``status`` is NOT_MEASURED/INVALID.
        u: Combined standard uncertainty, k=1, same unit as ``value``.
        unit: Physical unit string, e.g. ``"e-"``, ``"DN/e-"``, ``"dB"``, ``"%"``.
        terms: Named contributions. Their quadrature sum should equal ``u``;
            :meth:`from_terms` guarantees it.
        status: Precondition state.
        reason: Why the status is not OK. Required for non-OK statuses.
        meta: Free-form extras a metric wants to carry (fit ranges, N, etc.).
    """

    value: float
    u: float
    unit: str = ""
    terms: tuple[ErrorTerm, ...] = ()
    status: Status = Status.OK
    reason: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status is not Status.OK and not self.reason:
            raise ValueError(f"Estimate with status {self.status} must give a reason")
        if self.u < 0:
            raise ValueError(f"Standard uncertainty must be non-negative, got {self.u}")

    # ---- constructors -------------------------------------------------

    @classmethod
    def from_terms(
        cls,
        value: float,
        terms: Sequence[ErrorTerm],
        unit: str = "",
        status: Status = Status.OK,
        reason: str = "",
        **meta: Any,
    ) -> Estimate:
        """Build an estimate whose ``u`` is the quadrature sum of ``terms``."""
        u = math.sqrt(sum(t.contribution**2 for t in terms))
        return cls(
            value=value,
            u=u,
            unit=unit,
            terms=tuple(terms),
            status=status,
            reason=reason,
            meta=dict(meta),
        )

    @classmethod
    def not_measured(cls, unit: str, reason: str, **meta: Any) -> Estimate:
        """A metric that was not measured, and what it would take to measure it."""
        return cls(
            value=math.nan,
            u=math.nan,
            unit=unit,
            status=Status.NOT_MEASURED,
            reason=reason,
            meta=dict(meta),
        )

    @classmethod
    def invalid(cls, unit: str, reason: str, **meta: Any) -> Estimate:
        """A metric whose upstream precondition failed, so its value is meaningless."""
        return cls(
            value=math.nan,
            u=math.nan,
            unit=unit,
            status=Status.INVALID,
            reason=reason,
            meta=dict(meta),
        )

    @classmethod
    def exact(cls, value: float, unit: str = "", **meta: Any) -> Estimate:
        """A value with no uncertainty (counts, pass/fail, configuration facts)."""
        return cls(value=value, u=0.0, unit=unit, meta=dict(meta))

    # ---- derived views ------------------------------------------------

    @property
    def relative_u(self) -> float:
        """Fractional standard uncertainty. NaN if the value is zero or absent."""
        if not math.isfinite(self.value) or self.value == 0:
            return math.nan
        return abs(self.u / self.value)

    @property
    def is_measured(self) -> bool:
        return self.status.is_usable and math.isfinite(self.value)

    def budget(self) -> list[tuple[str, float, str, str]]:
        """Error terms ranked by share of total variance.

        Returns ``(name, variance_fraction, kind, note)`` tuples, largest first.
        This is the "which measurement would I have to improve" view.
        """
        total_var = sum(t.contribution**2 for t in self.terms)
        if total_var <= 0:
            return [(t.name, 0.0, t.kind, t.note) for t in self.terms]
        ranked = sorted(self.terms, key=lambda t: t.contribution, reverse=True)
        return [
            (t.name, t.contribution**2 / total_var, t.kind, t.note) for t in ranked
        ]

    def with_status(self, status: Status, reason: str) -> Estimate:
        """Copy carrying a different precondition state."""
        return replace(self, status=status, reason=reason)

    def degraded(self, reason: str) -> Estimate:
        """Mark a measured value as usable but compromised, keeping value and u."""
        return replace(self, status=Status.DEGRADED, reason=reason)

    def add_term(self, term: ErrorTerm) -> Estimate:
        """Return a copy with one more Type A/B contribution folded in."""
        terms = (*self.terms, term)
        return replace(
            self, terms=terms, u=math.sqrt(sum(t.contribution**2 for t in terms))
        )

    def format(self, sig: int = 3) -> str:
        """Human-readable ``value +/- u unit``, or the reason if not measured."""
        if not self.is_measured:
            return f"{self.status.value} - {self.reason}"
        unit = f" {self.unit}" if self.unit else ""
        if self.u == 0:
            return f"{self.value:.{sig}g}{unit}"
        return f"{self.value:.{sig}g} +/- {self.u:.{sig - 1 or 1}g}{unit}"

    def to_dict(self) -> dict[str, Any]:
        """JSON-serializable form for the run store and the report template."""
        return {
            "value": None if not math.isfinite(self.value) else self.value,
            "u": None if not math.isfinite(self.u) else self.u,
            "relative_u": None
            if not math.isfinite(self.relative_u)
            else self.relative_u,
            "unit": self.unit,
            "status": self.status.value,
            "reason": self.reason,
            "terms": [
                {
                    "name": t.name,
                    "contribution": t.contribution,
                    "kind": t.kind,
                    "note": t.note,
                }
                for t in self.terms
            ],
            "budget": [
                {"name": n, "variance_fraction": f, "kind": k, "note": note}
                for n, f, k, note in self.budget()
            ],
            "meta": _jsonable(self.meta),
        }


def worst_status(*estimates: Estimate) -> tuple[Status, str]:
    """The most severe status among inputs, with its reason.

    Used when a derived metric depends on several measured ones: if any input
    is INVALID the derivation is too.
    """
    worst = Status.OK
    reason = ""
    for est in estimates:
        if _STATUS_SEVERITY[est.status] > _STATUS_SEVERITY[worst]:
            worst = est.status
            reason = est.reason
    return worst, reason


# ---------------------------------------------------------------------------
# Bootstrap harness
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BootstrapResult:
    """Distribution of a derived quantity over resampled inputs."""

    samples: np.ndarray
    point: float

    @property
    def u(self) -> float:
        """Standard uncertainty: the standard deviation of the resample spread."""
        finite = self.samples[np.isfinite(self.samples)]
        if finite.size < 2:
            return math.nan
        return float(np.std(finite, ddof=1))

    @property
    def n_effective(self) -> int:
        return int(np.count_nonzero(np.isfinite(self.samples)))

    def percentile(self, q: float) -> float:
        finite = self.samples[np.isfinite(self.samples)]
        if finite.size == 0:
            return math.nan
        return float(np.percentile(finite, q))


DEFAULT_RESAMPLES = 200


def bootstrap(
    compute: Callable[[np.random.Generator], float],
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> BootstrapResult:
    """Re-run ``compute`` on ``n_resamples`` resamplings of its inputs.

    ``compute`` receives a seeded generator and is responsible for drawing its
    own resample (usually ``rng.integers`` over frame indices). Running the
    *entire* derivation inside ``compute`` is the point: correlations between
    intermediate quantities are then reproduced rather than modelled.

    A resample that raises returns NaN for that draw rather than aborting the
    run; :attr:`BootstrapResult.n_effective` reports how many survived.
    """
    if n_resamples < 2:
        raise ValueError("bootstrap needs at least 2 resamples")
    rng = np.random.default_rng(seed)
    samples = np.empty(n_resamples, dtype=np.float64)
    for i in range(n_resamples):
        try:
            samples[i] = float(compute(rng))
        except Exception:
            samples[i] = math.nan
    # The point estimate uses the full, unresampled data.
    point = float(compute(_IdentityGenerator()))  # type: ignore[arg-type]
    return BootstrapResult(samples=samples, point=point)


class _IdentityGenerator:
    """Stand-in generator signalling "no resampling — use all the data".

    ``compute`` implementations check :func:`is_identity` and, when true, use
    every observation exactly once. That makes the point estimate come from the
    same code path as the resamples, so the two can never drift apart.
    """

    def integers(self, low, high=None, size=None, **_: Any):
        n = low if high is None else high - low
        count = n if size is None else size
        return np.arange(count) % n

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(
            f"_IdentityGenerator only supports .integers(); {name!r} would make "
            "the point estimate non-deterministic"
        )


def is_identity(rng: Any) -> bool:
    """True when ``rng`` is the point-estimate pass rather than a resample."""
    return isinstance(rng, _IdentityGenerator)


def resample_indices(rng: Any, n: int) -> np.ndarray:
    """Draw ``n`` indices with replacement, or ``arange(n)`` on the point pass."""
    if is_identity(rng):
        return np.arange(n)
    return rng.integers(0, n, size=n)


def bootstrap_estimate(
    compute: Callable[[np.random.Generator], float],
    unit: str,
    name: str = "statistical (bootstrap)",
    note: str = "",
    type_b: Sequence[ErrorTerm] = (),
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
    **meta: Any,
) -> Estimate:
    """Bootstrap ``compute`` and package the result, folding in Type B terms."""
    result = bootstrap(compute, n_resamples=n_resamples, seed=seed)
    terms = [
        ErrorTerm(
            name=name,
            contribution=result.u if math.isfinite(result.u) else 0.0,
            kind="A",
            note=note or f"spread over {result.n_effective} resamples",
        ),
        *type_b,
    ]
    status = Status.OK
    reason = ""
    if result.n_effective < n_resamples * 0.9:
        status = Status.DEGRADED
        reason = (
            f"only {result.n_effective}/{n_resamples} bootstrap resamples "
            "produced a finite result"
        )
    return Estimate.from_terms(
        value=result.point,
        terms=terms,
        unit=unit,
        status=status,
        reason=reason,
        n_resamples=n_resamples,
        **meta,
    )


def bootstrap_many(
    compute: Callable[[np.random.Generator], dict[str, float]],
    n_resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> dict[str, BootstrapResult]:
    """Bootstrap several quantities that share one resample.

    This is the function that makes the correlation policy work. Deriving
    system gain, full well and dynamic range inside a *single* ``compute`` call
    means each resample produces a mutually consistent triple, so the K
    cancellation in ``DR = full_well / read_noise`` shows up in the spread
    automatically. Bootstrapping them separately would destroy exactly the
    correlation we need to preserve.

    Keys missing from a given resample are recorded as NaN for that draw.
    """
    if n_resamples < 2:
        raise ValueError("bootstrap needs at least 2 resamples")
    rng = np.random.default_rng(seed)

    draws: list[dict[str, float]] = []
    for _ in range(n_resamples):
        try:
            draws.append(dict(compute(rng)))
        except Exception:
            draws.append({})

    point = compute(_IdentityGenerator())  # type: ignore[arg-type]

    results: dict[str, BootstrapResult] = {}
    for key, value in point.items():
        samples = np.array(
            [float(d.get(key, math.nan)) for d in draws], dtype=np.float64
        )
        results[key] = BootstrapResult(samples=samples, point=float(value))
    return results


def estimate_from_bootstrap(
    result: BootstrapResult,
    unit: str,
    type_b: Sequence[ErrorTerm] = (),
    name: str = "statistical (bootstrap)",
    note: str = "",
    n_resamples: int | None = None,
    **meta: Any,
) -> Estimate:
    """Package one :class:`BootstrapResult` (from :func:`bootstrap_many`)."""
    total = n_resamples if n_resamples is not None else result.samples.size
    terms = [
        ErrorTerm(
            name=name,
            contribution=result.u if math.isfinite(result.u) else 0.0,
            kind="A",
            note=note or f"spread over {result.n_effective} resamples",
        ),
        *type_b,
    ]
    status = Status.OK
    reason = ""
    if result.n_effective < total * 0.9:
        status = Status.DEGRADED
        reason = (
            f"only {result.n_effective}/{total} bootstrap resamples produced a "
            "finite result"
        )
    if not math.isfinite(result.point):
        status = Status.INVALID
        reason = "point estimate is not finite"
    return Estimate.from_terms(
        value=result.point,
        terms=terms,
        unit=unit,
        status=status,
        reason=reason,
        **meta,
    )


def _jsonable(obj: Any) -> Any:
    """Best-effort conversion of metric metadata into JSON-safe values."""
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _jsonable(obj.tolist())
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        value = float(obj)
        return value if math.isfinite(value) else None
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Estimate):
        return obj.to_dict()
    if isinstance(obj, Enum):
        return obj.value
    return obj
