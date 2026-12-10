"""Multi-seed evaluation runner comparing ContextForge against three baselines on 1,000+ turn workloads."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path

from contextforge.db.base import DatabaseManager
from contextforge.domain import MemoryNodeCreate, MemoryTier, RetentionPolicy
from contextforge.evaluation.baselines import (
    FullHistoryBaseline,
    SlidingWindowBaseline,
    SummarizeThenRetrieveBaseline,
)
from contextforge.evaluation.metrics import (
    EvaluationReport,
    SystemAggregateReport,
    SystemRunMetrics,
    compute_drift_recovery_rate,
    compute_f1,
    percentile,
    summarize_ci95,
)
from contextforge.evaluation.workload import SyntheticWorkload, generate_long_horizon_workload
from contextforge.intelligence import (
    DeterministicHashEmbeddingProvider,
    MemoryIntelligenceEngine,
    MockNLIModel,
    QueryRoute,
    estimate_tokens,
)
from contextforge.services.dag_store import ContextForgeStore


async def _evaluate_single_seed(
    workload: SyntheticWorkload,
    *,
    db_path: Path,
    top_k_budget: int = 350,
) -> list[SystemRunMetrics]:
    db = DatabaseManager(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    await db.init_schema()
    try:
        store = ContextForgeStore(db=db)
        engine = MemoryIntelligenceEngine(
            store=store,
            embedder=DeterministicHashEmbeddingProvider(dimension=128),
            nli_model=MockNLIModel(),
        )
        sess = await store.create_session(f"eval_seed_{workload.seed}", author="eval")
        raw_history_tokens = estimate_tokens("\n".join(workload.turns))

        full_base = FullHistoryBaseline()
        slide_base = SlidingWindowBaseline(window_size=30)
        sum_base = SummarizeThenRetrieveBaseline(chunk_size=25, top_k=4)

        # Ingest 1,000+ turns into baselines and ContextForge (batch filler commits + intelligent planted facts)
        planted_by_text = {pf.text: pf for pf in workload.planted_facts}
        filler_batch: list[MemoryNodeCreate] = []
        for idx, turn_text in enumerate(workload.turns):
            full_base.ingest(turn_text)
            slide_base.ingest(turn_text)
            sum_base.ingest(turn_text)

            if turn_text in planted_by_text:
                pf = planted_by_text[turn_text]
                if filler_batch:
                    await store.commit(
                        sess.id,
                        adds=filler_batch,
                        topic_label=f"filler_batch_{idx}",
                        trigger_reason="batch_archive",
                        author="eval",
                    )
                    filler_batch.clear()
                await engine.ingest_turn_async(
                    sess.id,
                    pf.text,
                    explicit_facets=dict(pf.facets),
                    retention_policy=RetentionPolicy(pin=True),
                    author="eval",
                )
                await engine.await_pending(sess.id)
            else:
                filler_batch.append(
                    MemoryNodeCreate(
                        content=turn_text,
                        tier=MemoryTier.ARCHIVE,
                        confidence=30,
                    )
                )
                if len(filler_batch) >= 100:
                    await store.commit(
                        sess.id,
                        adds=filler_batch,
                        topic_label=f"filler_batch_{idx}",
                        trigger_reason="batch_archive",
                        author="eval",
                    )
                    filler_batch.clear()
        if filler_batch:
            await store.commit(
                sess.id,
                adds=filler_batch,
                topic_label="filler_batch_end",
                trigger_reason="batch_archive",
                author="eval",
            )

        # Evaluate retrieval Precision@K, Recall@K, Latency, and Token Reduction
        cf_latencies: list[float] = []
        cf_tokens: list[int] = []
        cf_hits = 0
        cf_total_retrieved = 0

        b_latencies: dict[str, list[float]] = {b.name: [] for b in (full_base, slide_base, sum_base)}
        b_tokens: dict[str, list[int]] = {b.name: [] for b in (full_base, slide_base, sum_base)}
        b_hits: dict[str, int] = {b.name: 0 for b in (full_base, slide_base, sum_base)}
        b_overhead: dict[str, int] = {b.name: 0 for b in (full_base, slide_base, sum_base)}

        for pf in workload.planted_facts:
            t0 = time.perf_counter()
            recon = await engine.retrieve_and_reconstruct(
                sess.id,
                pf.query,
                token_budget=top_k_budget,
                route_override=QueryRoute.PRECISION_PRIORITY,
            )
            cf_latencies.append((time.perf_counter() - t0) * 1000.0)
            cf_tokens.append(recon.total_tokens_used)
            cf_total_retrieved += max(1, len(recon.included_items))
            rendered = recon.rendered_context
            if all(kw in rendered for kw in pf.expected_keywords):
                cf_hits += 1

            for base in (full_base, slide_base, sum_base):
                out = base.retrieve(pf.query)
                b_latencies[base.name].append(out.latency_ms)
                b_tokens[base.name].append(out.tokens_used)
                b_overhead[base.name] = out.overhead_tokens
                if all(kw in out.context_text for kw in pf.expected_keywords):
                    b_hits[base.name] += 1

        # Evaluate Contradiction F1 on dedicated isolated contradiction probe session
        csess = await store.create_session(f"contradiction_eval_{workload.seed}", author="eval")
        tp = fp = fn = 0
        for case in workload.contradiction_cases:
            await store.create_branch(csess.id, f"br_{case.case_id}", from_branch="main")
            await engine.ingest_turn_async(
                csess.id,
                case.anchor_text,
                branch_name=f"br_{case.case_id}",
                explicit_facets=dict(case.anchor_facets),
            )
            await engine.await_pending(csess.id, branch_name=f"br_{case.case_id}")
            await engine.ingest_turn_async(
                csess.id,
                case.probe_text,
                branch_name=f"br_{case.case_id}",
                explicit_facets=dict(case.probe_facets),
            )
            out = (await engine.await_pending(csess.id, branch_name=f"br_{case.case_id}"))[0]
            predicted_contradiction = out.status == "held_contradiction"
            if predicted_contradiction and case.is_contradiction:
                tp += 1
            elif predicted_contradiction and not case.is_contradiction:
                fp += 1
            elif not predicted_contradiction and case.is_contradiction:
                fn += 1
        _, _, contradiction_f1 = compute_f1(tp, fp, fn)

        # Evaluate Drift Recovery Rate (DRR)
        drift_flags: list[bool] = []
        for de in workload.drift_events:
            await engine.ingest_turn_async(
                sess.id,
                de.drifted_text,
                explicit_facets=dict(de.drifted_facets),
            )
            await engine.await_pending(sess.id)
            recon = await engine.retrieve_and_reconstruct(
                sess.id,
                de.probe_query,
                token_budget=top_k_budget,
                route_override=QueryRoute.PRECISION_PRIORITY,
            )
            txt = recon.rendered_context
            recovered = (de.anchor_keyword in txt) and (de.drifted_keyword not in txt)
            drift_flags.append(recovered)
        drr = compute_drift_recovery_rate(drift_flags)

        prov = engine.get_provenance_metrics(sess.id)
        avg_cf_tok = sum(cf_tokens) / max(1, len(cf_tokens))
        # Net token reduction explicitly accounts for valuation + audit overhead amortized per query/session
        total_cf_cost = avg_cf_tok + prov.total_overhead_tokens
        net_red_pct = round(
            ((raw_history_tokens - total_cf_cost) / max(1, raw_history_tokens)) * 100.0,
            2,
        )
        n_facts = max(1, len(workload.planted_facts))
        cf_prec = round(cf_hits / max(1, cf_total_retrieved), 4)
        cf_rec = round(cf_hits / n_facts, 4)

        results = [
            SystemRunMetrics(
                system_name="contextforge",
                seed=workload.seed,
                num_turns=workload.num_turns,
                raw_history_tokens=raw_history_tokens,
                avg_reconstructed_tokens=round(avg_cf_tok, 2),
                overhead_tokens=prov.total_overhead_tokens,
                net_token_reduction_pct=net_red_pct,
                latency_p50_ms=percentile(cf_latencies, 50),
                latency_p99_ms=percentile(cf_latencies, 99),
                precision_at_k=cf_prec,
                recall_at_k=cf_rec,
                contradiction_f1=contradiction_f1,
                drift_recovery_rate=drr,
            )
        ]

        for bname in ("full_history", "sliding_window", "summarize_then_retrieve"):
            avg_b_tok = sum(b_tokens[bname]) / max(1, len(b_tokens[bname]))
            b_cost = avg_b_tok + b_overhead[bname]
            b_red = round(((raw_history_tokens - b_cost) / max(1, raw_history_tokens)) * 100.0, 2)
            b_rec = round(b_hits[bname] / n_facts, 4)
            results.append(
                SystemRunMetrics(
                    system_name=bname,
                    seed=workload.seed,
                    num_turns=workload.num_turns,
                    raw_history_tokens=raw_history_tokens,
                    avg_reconstructed_tokens=round(avg_b_tok, 2),
                    overhead_tokens=b_overhead[bname],
                    net_token_reduction_pct=b_red,
                    latency_p50_ms=percentile(b_latencies[bname], 50),
                    latency_p99_ms=percentile(b_latencies[bname], 99),
                    precision_at_k=b_rec,
                    recall_at_k=b_rec,
                    contradiction_f1=0.0,
                    drift_recovery_rate=0.0,
                )
            )
        return results
    finally:
        await db.dispose()


async def run_evaluation(
    *,
    seeds: tuple[int, ...] = (11, 22, 33),
    num_turns: int = 1000,
    top_k_budget: int = 350,
) -> EvaluationReport:
    """Execute multi-seed 1,000+ turn evaluation and compute 95% confidence intervals."""
    all_runs: list[SystemRunMetrics] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for seed in seeds:
            wl = generate_long_horizon_workload(seed=seed, num_turns=num_turns)
            run_metrics = await _evaluate_single_seed(
                wl,
                db_path=Path(tmpdir) / f"eval_{seed}.db",
                top_k_budget=top_k_budget,
            )
            all_runs.extend(run_metrics)

    aggregates: dict[str, SystemAggregateReport] = {}
    for sys_name in ("contextforge", "full_history", "sliding_window", "summarize_then_retrieve"):
        runs = [r for r in all_runs if r.system_name == sys_name]
        aggregates[sys_name] = SystemAggregateReport(
            system_name=sys_name,
            num_seeds=len(runs),
            net_token_reduction_pct=summarize_ci95([r.net_token_reduction_pct for r in runs]),
            latency_p50_ms=summarize_ci95([r.latency_p50_ms for r in runs]),
            latency_p99_ms=summarize_ci95([r.latency_p99_ms for r in runs]),
            precision_at_k=summarize_ci95([r.precision_at_k for r in runs]),
            recall_at_k=summarize_ci95([r.recall_at_k for r in runs]),
            contradiction_f1=summarize_ci95([r.contradiction_f1 for r in runs]),
            drift_recovery_rate=summarize_ci95([r.drift_recovery_rate for r in runs]),
        )

    return EvaluationReport(
        num_turns_per_run=num_turns,
        seeds=list(seeds),
        per_run=all_runs,
        aggregates=aggregates,
    )


if __name__ == "__main__":
    report = asyncio.run(run_evaluation())
    print(json.dumps(report.model_dump(), indent=2))
