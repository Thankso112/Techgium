"""Deterministic structured facet extraction for conversational turns."""

from __future__ import annotations

import re
import time
from typing import Any

from contextforge.intelligence.embeddings import estimate_tokens
from contextforge.intelligence.models import FacetExtractionResult


class RuleBasedFacetExtractor:
    """Extracts structured facets (budget, reply_language, deadlines, constraints) from text."""

    _BUDGET_RE = re.compile(
        r"(?:budget(?:\s+is|\s*[:=]\s*|\s+of)?\s*[\$€£₹]?\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m)?)"
        r"|(?:[\$€£₹]\s*(\d[\d,]*(?:\.\d+)?)\s*(k|m)?\s*(?:budget|cap|limit)?)",
        re.IGNORECASE,
    )
    _LANG_RE = re.compile(
        r"(?:reply(?:\s+in|\s+language\s*[:=]?|\s+only\s+in)|respond\s+in|language\s*[:=])\s+"
        r"([A-Za-z]+)",
        re.IGNORECASE,
    )
    _DEADLINE_RE = re.compile(
        r"(?:deadline(?:\s+is|\s*[:=])?|due(?:\s+by|\s+on)?|by)\s+"
        r"(\d{4}-\d{2}-\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:,\s*\d{4})?|tomorrow|next\s+\w+|friday|monday|tuesday|wednesday|thursday|saturday|sunday|eod|eow)",
        re.IGNORECASE,
    )
    _CONSTRAINT_RE = re.compile(
        r"\b((?:must|never|always|do\s+not|don't|only|no\s+more\s+than|at\s+least|max(?:imum)?|min(?:imum)?)\s+[^.;!\n]{3,80})",
        re.IGNORECASE,
    )

    async def extract_facets(self, text: str) -> FacetExtractionResult:
        started = time.perf_counter()
        facets: dict[str, Any] = {}

        budget_match = self._BUDGET_RE.search(text)
        if budget_match:
            raw_num = budget_match.group(1) or budget_match.group(3)
            suffix = (budget_match.group(2) or budget_match.group(4) or "").lower()
            if raw_num:
                val = float(raw_num.replace(",", ""))
                if suffix == "k":
                    val *= 1000.0
                elif suffix == "m":
                    val *= 1_000_000.0
                facets["budget"] = int(val) if val.is_integer() else val

        lang_match = self._LANG_RE.search(text)
        if lang_match:
            facets["reply_language"] = lang_match.group(1).strip().lower()

        deadline_matches = [m.group(1).strip() for m in self._DEADLINE_RE.finditer(text)]
        if deadline_matches:
            facets["deadlines"] = (
                deadline_matches[0] if len(deadline_matches) == 1 else deadline_matches
            )

        constraints = [
            " ".join(m.group(1).strip().split())
            for m in self._CONSTRAINT_RE.finditer(text)
        ]
        if constraints:
            facets["constraints"] = constraints

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return FacetExtractionResult(
            facets=facets,
            tokens_used=estimate_tokens(text),
            latency_ms=elapsed_ms,
        )
