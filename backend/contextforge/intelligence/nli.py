"""Zero-shot NLI models (DeBERTa-v3 real adapter + deterministic test double)."""

from __future__ import annotations

import asyncio
import time

from contextforge.intelligence.models import NLILabel, NLIResult


class DeBERTaNLIModel:
    """Zero-shot NLI classifier using a HuggingFace DeBERTa-v3 model."""

    def __init__(
        self,
        model_name: str = "cross-encoder/nli-deberta-v3-xsmall",
        *,
        device: str = "cpu",
    ) -> None:
        self.model_name = model_name
        self.device = device
        self._tokenizer = None
        self._model = None
        self._label_map: dict[int, NLILabel] = {}

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
        self._model = AutoModelForSequenceClassification.from_pretrained(self.model_name)
        self._model.to(self.device)
        self._model.eval()

        id2label = getattr(self._model.config, "id2label", {}) or {}
        for idx, name in id2label.items():
            lowered = str(name).lower()
            if "contradict" in lowered:
                self._label_map[int(idx)] = NLILabel.CONTRADICTION
            elif "entail" in lowered:
                self._label_map[int(idx)] = NLILabel.ENTAILMENT
            else:
                self._label_map[int(idx)] = NLILabel.NEUTRAL
        if len(self._label_map) < 3:
            # Standard MNLI cross-encoder order fallback: 0=contradiction, 1=entailment, 2=neutral
            self._label_map = {
                0: NLILabel.CONTRADICTION,
                1: NLILabel.ENTAILMENT,
                2: NLILabel.NEUTRAL,
            }

    async def infer(self, premise: str, hypothesis: str) -> NLIResult:
        started = time.perf_counter()
        self._ensure_loaded()

        def _predict() -> dict[NLILabel, float]:
            import torch

            assert self._tokenizer is not None and self._model is not None
            inputs = self._tokenizer(
                premise,
                hypothesis,
                return_tensors="pt",
                truncation=True,
                max_length=512,
            ).to(self.device)
            with torch.no_grad():
                logits = self._model(**inputs).logits[0]
                probs = torch.softmax(logits, dim=-1).cpu().tolist()
            scores = {
                NLILabel.ENTAILMENT: 0.0,
                NLILabel.NEUTRAL: 0.0,
                NLILabel.CONTRADICTION: 0.0,
            }
            for idx, p in enumerate(probs):
                lbl = self._label_map.get(idx, NLILabel.NEUTRAL)
                scores[lbl] += float(p)
            return scores

        scores = await asyncio.to_thread(_predict)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        best_label = max(scores.items(), key=lambda kv: kv[1])[0]
        return NLIResult(
            label=best_label,
            entailment_score=round(scores[NLILabel.ENTAILMENT], 4),
            neutral_score=round(scores[NLILabel.NEUTRAL], 4),
            contradiction_score=round(scores[NLILabel.CONTRADICTION], 4),
            latency_ms=elapsed_ms,
        )


class MockNLIModel:
    """Fast deterministic NLI stub for unit tests (detects negation / antonym pairs)."""

    _ANTONYM_PAIRS = (
        ("enable", "disable"),
        ("allow", "forbid"),
        ("include", "exclude"),
        ("use", "never use"),
        ("always", "never"),
        ("prefer", "avoid"),
        ("vegetarian", "steak"),
        ("online", "offline"),
        ("async", "sync"),
    )

    async def infer(self, premise: str, hypothesis: str) -> NLIResult:
        started = time.perf_counter()
        p = premise.lower()
        h = hypothesis.lower()

        contradiction = False
        for a, b in self._ANTONYM_PAIRS:
            if (a in p and b in h) or (b in p and a in h):
                contradiction = True
                break
        if not contradiction:
            # Simple "not X" vs "X" heuristic over shared content tokens
            p_words = set(p.split())
            h_words = set(h.split())
            overlap = len((p_words & h_words) - {"the", "a", "an", "is", "to", "in", "we", "user"})
            if overlap >= 2 and (("not" in p_words) != ("not" in h_words) or ("no" in p_words) != ("no" in h_words)):
                contradiction = True

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        if contradiction:
            return NLIResult(
                label=NLILabel.CONTRADICTION,
                entailment_score=0.05,
                neutral_score=0.10,
                contradiction_score=0.85,
                latency_ms=elapsed_ms,
            )
        return NLIResult(
            label=NLILabel.NEUTRAL,
            entailment_score=0.15,
            neutral_score=0.75,
            contradiction_score=0.10,
            latency_ms=elapsed_ms,
        )
