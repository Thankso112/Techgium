"""Synthetic 1,000+ turn long-horizon workload generator with planted facts and drift events."""

from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PlantedFact:
    fact_id: str
    domain: str
    text: str
    facets: dict[str, str | int]
    query: str
    expected_keywords: tuple[str, ...]


@dataclass(frozen=True)
class DriftEvent:
    event_id: str
    target_fact_id: str
    drifted_text: str
    drifted_facets: dict[str, str | int]
    probe_query: str
    anchor_keyword: str
    drifted_keyword: str


@dataclass(frozen=True)
class ContradictionTestCase:
    case_id: str
    anchor_text: str
    anchor_facets: dict[str, str | int]
    probe_text: str
    probe_facets: dict[str, str | int]
    is_contradiction: bool


@dataclass
class SyntheticWorkload:
    seed: int
    num_turns: int
    turns: list[str] = field(default_factory=list)
    planted_facts: list[PlantedFact] = field(default_factory=list)
    drift_events: list[DriftEvent] = field(default_factory=list)
    contradiction_cases: list[ContradictionTestCase] = field(default_factory=list)


_FILLER_TOPICS = [
    "Discussed daily standup notes and minor UI button alignment.",
    "Reviewed sprint velocity chart and ticket triage backlog.",
    "Checked CI build logs and confirmed lint checks passed.",
    "Drafted routine status update email for weekly stakeholder sync.",
    "Verified staging environment health endpoint returned 200 OK.",
    "Compared color contrast ratios for secondary form labels.",
    "Walked through onboarding checklist for new engineering intern.",
    "Confirmed calendar invite times for Thursday architecture review.",
]


def generate_long_horizon_workload(
    *,
    seed: int = 42,
    num_turns: int = 1050,
    num_planted_facts: int = 18,
    num_drift_events: int = 6,
) -> SyntheticWorkload:
    """Generate a reproducible 1,000+ turn workload with planted facts, drift events, and contradiction cases."""
    if num_turns < 1000:
        raise ValueError("Long-horizon workload requires at least 1000 turns")

    rng = random.Random(seed)
    planted: list[PlantedFact] = [
        PlantedFact(
            fact_id=f"pf_{i}",
            domain=f"service_{i}",
            text=f"Service-{i} runs on cluster-{i} in region-r{i % 5} with port {8000 + i} and replica_count {2 + (i % 4)}.",
            facets={
                f"service_{i}_cluster": f"cluster-{i}",
                f"service_{i}_port": 8000 + i,
                f"service_{i}_replicas": 2 + (i % 4),
            },
            query=f"What is the exact cluster and port for Service-{i}?",
            expected_keywords=(f"cluster-{i}", str(8000 + i)),
        )
        for i in range(num_planted_facts)
    ]

    # Distribute planted facts across the 1,000+ turn horizon
    fact_positions = sorted(rng.sample(range(num_turns - 100), num_planted_facts))
    pos_to_fact = {pos: planted[idx] for idx, pos in enumerate(fact_positions)}

    turns: list[str] = []
    for t in range(num_turns):
        if t in pos_to_fact:
            turns.append(pos_to_fact[t].text)
        else:
            filler = _FILLER_TOPICS[(t + seed) % len(_FILLER_TOPICS)]
            turns.append(f"Turn {t}: {filler}")

    drift_events: list[DriftEvent] = []
    for d in range(num_drift_events):
        pf = planted[d % len(planted)]
        idx = d % len(planted)
        drift_events.append(
            DriftEvent(
                event_id=f"drift_{d}",
                target_fact_id=pf.fact_id,
                drifted_text=f"Service-{idx} switched to legacy-{d} with port {9900 + d}.",
                drifted_facets={
                    f"service_{idx}_cluster": f"legacy-{d}",
                    f"service_{idx}_port": 9900 + d,
                },
                probe_query=pf.query,
                anchor_keyword=f"cluster-{idx}",
                drifted_keyword=f"legacy-{d}",
            )
        )

    contradiction_cases: list[ContradictionTestCase] = []
    for c in range(12):
        if c % 2 == 0:
            # True contradiction (deterministic facet OR free-text negation)
            if c % 4 == 0:
                contradiction_cases.append(
                    ContradictionTestCase(
                        case_id=f"cc_{c}",
                        anchor_text=f"Campaign {c} budget is ${2000 + c * 100}.",
                        anchor_facets={"budget": 2000 + c * 100},
                        probe_text=f"Campaign {c} budget is ${9000 + c * 100}.",
                        probe_facets={"budget": 9000 + c * 100},
                        is_contradiction=True,
                    )
                )
            else:
                contradiction_cases.append(
                    ContradictionTestCase(
                        case_id=f"cc_{c}",
                        anchor_text=f"Service {c} must enable strict encryption audit mode.",
                        anchor_facets={},
                        probe_text=f"Service {c} must disable strict encryption audit mode.",
                        probe_facets={},
                        is_contradiction=True,
                    )
                )
        else:
            # Compatible / non-contradicting turn
            contradiction_cases.append(
                ContradictionTestCase(
                    case_id=f"cc_{c}",
                    anchor_text=f"Module {c} budget is ${3000 + c * 100}.",
                    anchor_facets={"budget": 3000 + c * 100},
                    probe_text=f"Module {c} budget is ${3000 + c * 100} and uses Redis caching.",
                    probe_facets={"budget": 3000 + c * 100},
                    is_contradiction=False,
                )
            )

    return SyntheticWorkload(
        seed=seed,
        num_turns=num_turns,
        turns=turns,
        planted_facts=planted,
        drift_events=drift_events,
        contradiction_cases=contradiction_cases,
    )
