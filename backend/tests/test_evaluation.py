"""Part C: evaluation metrics are defined precisely; the harness runs with seeds and CIs."""
import pytest

from contextforge.evaluation.metrics import (
    compute_drift_recovery_rate,
    compute_f1,
    percentile,
    summarize_ci95,
)


def test_percentiles():
    xs = list(range(1, 101))
    assert percentile(xs, 50) == pytest.approx(50.5, abs=1)
    assert percentile(xs, 99) >= 99


def test_f1_definition():
    p, r, f1 = compute_f1(tp=8, fp=2, fn=2)
    assert (p, r, f1) == (0.8, 0.8, 0.8)
    assert compute_f1(0, 0, 0) == (0.0, 0.0, 0.0)


def test_drift_recovery_rate_definition():
    assert compute_drift_recovery_rate([True, True, False, False]) == 0.5
    assert compute_drift_recovery_rate([]) == 0.0


def test_confidence_interval_shrinks_with_agreement():
    tight, loose = summarize_ci95([0.50, 0.51, 0.49]), summarize_ci95([0.1, 0.9, 0.5])
    assert tight.mean == pytest.approx(0.5) and tight.ci95_half_width < loose.ci95_half_width


@pytest.mark.slow
def test_harness_runs_all_systems_with_seeds():
    import asyncio

    from contextforge.evaluation.runner import run_evaluation

    rep = asyncio.run(run_evaluation(seeds=(11, 22), num_turns=1000, top_k_budget=350))
    assert set(rep.aggregates) == {"contextforge", "full_history", "sliding_window", "summarize_then_retrieve"}
    cf = rep.aggregates["contextforge"]
    assert cf.latency_p99_ms.mean >= cf.latency_p50_ms.mean
    assert cf.net_token_reduction_pct.mean > 0, "ContextForge must use fewer tokens than full history"
    assert rep.aggregates["full_history"].net_token_reduction_pct.mean == 0
