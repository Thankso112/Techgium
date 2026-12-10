"""Precision evaluation metric definitions including exact Drift Recovery Rate and CIs."""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel, Field


def percentile(values: Sequence[float], p: float) -> float:
    """Compute linear-interpolated percentile p in [0, 100]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(float(ordered[0]), 4)
    rank = (p / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    frac = rank - lo
    val = ordered[lo] * (1.0 - frac) + ordered[hi] * frac
    return round(float(val), 4)


def compute_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    """Return (precision, recall, f1)."""
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return round(prec, 4), round(rec, 4), round(f1, 4)


def compute_drift_recovery_rate(recovered_flags: Sequence[bool]) -> float:
    """Precise mathematical definition of Drift Recovery Rate (DRR).

    DRR = |{d in D : recovered(d) == True}| / |D|

    where each drift event d in D is counted as recovered iff:
      1. After injecting a drifted/contradicting update against an anchor fact,
         ContextForge holds or rolls back the drifted state, AND
      2. A subsequent retrieval query for d's topic includes the pre-drift ground-truth
         anchor keyword(s) AND excludes the drifted fact keyword(s).
    """
    if not recovered_flags:
        return 0.0
    recovered = sum(1 for flag in recovered_flags if flag)
    return round(recovered / len(recovered_flags), 4)


class ConfidenceInterval(BaseModel):
    mean: float
    ci95_half_width: float
    min_val: float
    max_val: float


def summarize_ci95(samples: Sequence[float]) -> ConfidenceInterval:
    """Compute mean and 95% confidence interval half-width across seeded runs."""
    if not samples:
        return ConfidenceInterval(mean=0.0, ci95_half_width=0.0, min_val=0.0, max_val=0.0)
    n = len(samples)
    mean = sum(samples) / n
    if n == 1:
        return ConfidenceInterval(
            mean=round(mean, 4),
            ci95_half_width=0.0,
            min_val=round(mean, 4),
            max_val=round(mean, 4),
        )
    variance = sum((x - mean) ** 2 for x in samples) / (n - 1)
    stdev = math.sqrt(variance)
    # Use z=1.96 (or t-critical ~2.776 for small n<=5; using conservative t-approx for n<=5)
    t_crit = 2.776 if n <= 5 else 1.96
    half = t_crit * stdev / math.sqrt(n)
    return ConfidenceInterval(
        mean=round(mean, 4),
        ci95_half_width=round(half, 4),
        min_val=round(min(samples), 4),
        max_val=round(max(samples), 4),
    )


class SystemRunMetrics(BaseModel):
    system_name: str
    seed: int
    num_turns: int
    raw_history_tokens: int
    avg_reconstructed_tokens: float
    overhead_tokens: int
    net_token_reduction_pct: float
    latency_p50_ms: float
    latency_p99_ms: float
    precision_at_k: float
    recall_at_k: float
    contradiction_f1: float = 0.0
    drift_recovery_rate: float = 0.0


class SystemAggregateReport(BaseModel):
    system_name: str
    num_seeds: int
    net_token_reduction_pct: ConfidenceInterval
    latency_p50_ms: ConfidenceInterval
    latency_p99_ms: ConfidenceInterval
    precision_at_k: ConfidenceInterval
    recall_at_k: ConfidenceInterval
    contradiction_f1: ConfidenceInterval
    drift_recovery_rate: ConfidenceInterval


class EvaluationReport(BaseModel):
    num_turns_per_run: int
    seeds: list[int]
    per_run: list[SystemRunMetrics] = Field(default_factory=list)
    aggregates: dict[str, SystemAggregateReport] = Field(default_factory=dict)
