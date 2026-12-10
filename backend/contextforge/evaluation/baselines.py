"""Evaluation baselines: full-history, sliding-window, and summarize-then-retrieve."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from rank_bm25 import BM25Okapi

from contextforge.intelligence.embeddings import estimate_tokens

_TOK_RE = re.compile(r"[A-Za-z0-9_]+")


@dataclass
class BaselineQueryOutput:
    context_text: str
    tokens_used: int
    overhead_tokens: int
    latency_ms: float


class FullHistoryBaseline:
    """Retains every turn verbatim without compression or filtering."""

    name = "full_history"

    def __init__(self) -> None:
        self._turns: list[str] = []

    def ingest(self, text: str) -> None:
        self._turns.append(text)

    def retrieve(self, query: str) -> BaselineQueryOutput:
        _ = query
        t0 = time.perf_counter()
        ctx = "\n".join(self._turns)
        toks = estimate_tokens(ctx)
        ms = (time.perf_counter() - t0) * 1000.0
        return BaselineQueryOutput(
            context_text=ctx,
            tokens_used=toks,
            overhead_tokens=0,
            latency_ms=ms,
        )


class SlidingWindowBaseline:
    """Retains only the most recent W turns (loses early long-horizon facts)."""

    name = "sliding_window"

    def __init__(self, window_size: int = 30) -> None:
        self.window_size = window_size
        self._turns: list[str] = []

    def ingest(self, text: str) -> None:
        self._turns.append(text)

    def retrieve(self, query: str) -> BaselineQueryOutput:
        _ = query
        t0 = time.perf_counter()
        recent = self._turns[-self.window_size :]
        ctx = "\n".join(recent)
        toks = estimate_tokens(ctx)
        ms = (time.perf_counter() - t0) * 1000.0
        return BaselineQueryOutput(
            context_text=ctx,
            tokens_used=toks,
            overhead_tokens=0,
            latency_ms=ms,
        )


class SummarizeThenRetrieveBaseline:
    """Periodically compresses chunks of turns into summaries and retrieves top-k via BM25."""

    name = "summarize_then_retrieve"

    def __init__(self, chunk_size: int = 20, top_k: int = 4) -> None:
        self.chunk_size = chunk_size
        self.top_k = top_k
        self._buffer: list[str] = []
        self._summaries: list[str] = []
        self.overhead_tokens: int = 0

    def ingest(self, text: str) -> None:
        self._buffer.append(text)
        if len(self._buffer) >= self.chunk_size:
            self._flush_chunk()

    def _flush_chunk(self) -> None:
        if not self._buffer:
            return
        # Lossy extractive chunk compression loses some fine-grained facts over 20-turn windows
        joined = " | ".join(t[:60] for t in self._buffer[:4])
        summary = f"ChunkSummary({len(self._buffer)} turns): {joined}"
        self.overhead_tokens += sum(estimate_tokens(t) for t in self._buffer) // 4
        self._summaries.append(summary)
        self._buffer.clear()

    def retrieve(self, query: str) -> BaselineQueryOutput:
        t0 = time.perf_counter()
        docs = list(self._summaries) + list(self._buffer)
        if not docs:
            return BaselineQueryOutput("", 0, self.overhead_tokens, 0.0)
        tokenized = [_TOK_RE.findall(d.lower()) or ["_"] for d in docs]
        bm25 = BM25Okapi(tokenized)
        scores = bm25.get_scores(_TOK_RE.findall(query.lower()))
        ranked = sorted(zip(scores, docs), key=lambda x: x[0], reverse=True)[: self.top_k]
        ctx = "\n".join(doc for _, doc in ranked)
        toks = estimate_tokens(ctx)
        ms = (time.perf_counter() - t0) * 1000.0
        return BaselineQueryOutput(
            context_text=ctx,
            tokens_used=toks,
            overhead_tokens=self.overhead_tokens,
            latency_ms=ms,
        )
