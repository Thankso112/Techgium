"""contextforge_core.py - single-file, standard-library-only context memory engine.

Versioned (git-like) memory for long-running LLM agents: keep / summarize / archive tiers,
auto-labelled commits, branch / merge / rollback, held contradictions, pin / decay / forget,
PII purge + verification, hash-chained audit log, tamper-evident export/import.

Model-agnostic: no network or model calls. Plug in your own classifier, summarizer, retriever,
tokenizer and PII detector (see the Protocols below).

Quick start:
    from contextforge_core import ContextMemory, RuleClassifier
    mem = ContextMemory("user-42", classifier=RuleClassifier({"budget": r"\\bbudget\\b"}))
    mem.ingest("Constraint: never deploy on Fridays.", session=1, topic="ops")
    messages = mem.context("can we deploy on friday?", budget=500).to_messages()
    state = mem.export()                                   # JSON-serialisable dict -> store in YOUR database
    mem = ContextMemory.from_export(state)                 # restore (validates integrity)
"""
from __future__ import annotations

# ======================================================================
# models
# ======================================================================
from dataclasses import dataclass, field, asdict
from typing import Optional

KEEP, SUMMARY, ARCHIVE = "keep", "summary", "archive"
TOMBSTONE = "[purged]"


@dataclass
class MemoryItem:
    id: str
    text: str
    tier: str                       # keep | summary | archive
    topic: str = ""
    key: Optional[str] = None       # facet key (e.g. "budget"); used for conflict detection
    turn: int = 0
    session: int = 0
    conf: float = 0.9               # confidence 0..1 (rule/classifier supplied, not calibrated)
    why: str = ""                   # human-readable rationale for the current tier
    sources: list = field(default_factory=list)   # item ids folded into a summary
    pinned: bool = False
    anchor: bool = False            # anchors are held (not overwritten) when contradicted
    decay_after: Optional[int] = None
    pii: bool = False
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MemoryItem":
        return cls(**d)


@dataclass
class Commit:
    id: str
    parents: list
    branch: str
    topic: str
    label: str                      # trigger reason, e.g. "Session 5 · Budget Constraint Shift"
    message: str
    snapshot: list                  # content hashes of item versions (content-addressed)
    tokens: int
    turn: int
    created: float
    rolled_back_from: Optional[str] = None
    abandoned: bool = False
    pending: Optional[str] = None   # pending-hold id when this commit marks a held update
    pending_status: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Commit":
        return cls(**d)


@dataclass
class AuditEntry:
    seq: int
    ts: float
    action: str
    message: str
    commit: str
    tier: str
    rationale: str
    ref: Optional[str]
    prev: str                       # hash chain: makes edits to the log detectable
    hash: str

# ======================================================================
# interfaces
# ======================================================================
import math
import re
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Sequence



# ---------------------------------------------------------------- tokens
class TokenCounter(Protocol):
    def count(self, text: str) -> int: ...


class WordTokenCounter:
    """Cheap estimate: words x ratio. Replace with TiktokenCounter or your model's tokenizer."""
    def __init__(self, ratio: float = 1.33):
        self.ratio = ratio

    def count(self, text: str) -> int:
        return math.ceil(len(text.split()) * self.ratio) if text else 0


class TiktokenCounter:
    def __init__(self, encoding: str = "cl100k_base"):
        import tiktoken  # optional dependency
        self._enc = tiktoken.get_encoding(encoding)

    def count(self, text: str) -> int:
        return len(self._enc.encode(text)) if text else 0


# ---------------------------------------------------------------- classifier
@dataclass
class Classification:
    kind: str                       # constraint | fact | decision | tool | chat
    key: Optional[str]
    confidence: float
    rationale: str


class Classifier(Protocol):
    def classify(self, text: str, kind: Optional[str] = None, key: Optional[str] = None) -> Classification: ...


class RuleClassifier:
    """Prefix rules + optional facet regexes. A caller-supplied `kind` always wins.
    Replace with LLMClassifier (llm.py) or your own NER/NLI model."""
    PREFIXES = [
        (re.compile(r"^(constraint|safety rule|rule)\b[:\s]", re.I), "constraint"),
        (re.compile(r"^(preference|update|anchor|prefer)\b[:\s]", re.I), "fact"),
        (re.compile(r"^(resolved|decided|decision)\b[:\s]", re.I), "decision"),
        (re.compile(r"^tool( output)?\b[:\s]", re.I), "tool"),
    ]

    def __init__(self, facets: Optional[dict] = None):
        self.facets = {k: re.compile(v, re.I) for k, v in (facets or {}).items()}

    def classify(self, text, kind=None, key=None) -> Classification:
        if kind:
            c = Classification(kind, key, 0.98, "caller-supplied label")
        else:
            c = Classification("chat", key, 0.6, "no rule matched: treated as chatter")
            for rx, k in self.PREFIXES:
                if rx.search(text):
                    c = Classification(k, key, 0.85, f"matched {k} prefix rule")
                    break
        if c.key is None and c.kind in ("constraint", "fact"):
            for k, rx in self.facets.items():
                if rx.search(text):
                    c.key = k
                    break
        return c


# ---------------------------------------------------------------- summariser
class Summarizer(Protocol):
    def summarize(self, texts: Sequence[str], topic: str) -> str: ...


class ExtractiveSummarizer:
    """Deterministic, model-free. Replace with LLMSummarizer for abstractive summaries."""
    def __init__(self, max_words: int = 80):
        self.max_words = max_words

    def summarize(self, texts, topic) -> str:
        parts = []
        for t in texts:
            t = re.sub(r"^(resolved|decided|decision)[:\s]*", "", t, flags=re.I)
            parts.append(re.sub(r"\s*\([^)]*\)\s*$", "", t).strip())
        return " ".join("; ".join(parts).split()[: self.max_words])


# ---------------------------------------------------------------- retrieval
class Retriever(Protocol):
    def rank(self, query: str, items: Sequence[MemoryItem]) -> list: ...


def tokenize(s: str) -> list:
    return re.findall(r"[a-z0-9$]+", s.lower())


class KeywordRetriever:
    """Keyword overlap, length-normalised. Replace with EmbeddingRetriever for semantic search."""
    def rank(self, query, items):
        qt = set(tokenize(query))
        out = []
        for it in items:
            w = tokenize(it.text)
            out.append((it, sum(1 for t in w if t in qt) / math.sqrt(len(w) + 1)))
        return sorted(out, key=lambda x: -x[1])


class EmbeddingRetriever:
    """embed: list[str] -> list[list[float]] (any provider). Vectors are cached per item text."""
    def __init__(self, embed: Callable[[list], list]):
        self.embed, self._cache = embed, {}

    @staticmethod
    def _cos(a, b):
        da = math.sqrt(sum(x * x for x in a)) or 1.0
        db = math.sqrt(sum(x * x for x in b)) or 1.0
        return sum(x * y for x, y in zip(a, b)) / (da * db)

    def rank(self, query, items):
        need = [it.text for it in items if it.text not in self._cache]
        if need:
            for t, v in zip(need, self.embed(need)):
                self._cache[t] = v
        q = self.embed([query])[0]
        return sorted(((it, max(0.0, self._cos(q, self._cache[it.text]))) for it in items), key=lambda x: -x[1])


# ---------------------------------------------------------------- PII
class PIIDetector(Protocol):
    def find(self, text: str) -> list: ...


def _luhn(digits: str) -> bool:
    s, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        s += d
        alt = not alt
    return s % 10 == 0


class RegexPII:
    """Email, phone and card numbers only. Names/addresses need an NER model (plug in your own)."""
    EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
    DIGITS = re.compile(r"(?<![\w])\+?\d[\d \-()]{8,}\d(?![\w])")

    def find(self, text: str) -> list:
        labels = []
        if self.EMAIL.search(text):
            labels.append("email")
        for m in self.DIGITS.finditer(text):
            d = re.sub(r"\D", "", m.group())
            if 13 <= len(d) <= 19 and _luhn(d):
                labels.append("card")
            elif 10 <= len(d) <= 15:
                labels.append("phone")
        return sorted(set(labels))

# ======================================================================
# llm
# ======================================================================
import json
import re
from typing import Callable, Optional, Sequence


KINDS = {"constraint", "fact", "decision", "tool", "chat"}


def _json(s: str):
    s = re.sub(r"^```(?:json)?|```$", "", s.strip(), flags=re.M).strip()
    return json.loads(s)


class LLMClassifier:
    PROMPT = ("Classify the message as one of: constraint, fact, decision, tool, chat. "
              "If it states a value for a named facet (e.g. budget, database), give the facet as a snake_case key, else null. "
              'Reply with JSON only: {"kind": "...", "key": null, "confidence": 0.0, "rationale": "..."}\nMessage: ')

    def __init__(self, complete: Callable[[str], str], fallback=None):
        self.complete, self.fallback = complete, fallback or RuleClassifier()

    def classify(self, text, kind=None, key=None) -> Classification:
        if kind:
            return self.fallback.classify(text, kind, key)
        try:
            d = _json(self.complete(self.PROMPT + text))
            if d["kind"] not in KINDS:
                raise ValueError("bad kind")
            return Classification(d["kind"], key or d.get("key"), float(d.get("confidence", 0.7)), str(d.get("rationale", "LLM")))
        except Exception:
            return self.fallback.classify(text, kind, key)


class LLMSummarizer:
    def __init__(self, complete: Callable[[str], str], max_words: int = 80):
        self.complete, self.max_words, self._fb = complete, max_words, ExtractiveSummarizer(max_words)

    def summarize(self, texts: Sequence[str], topic: str) -> str:
        try:
            out = self.complete(f"Summarise these resolved steps about '{topic}' in under {self.max_words} words, "
                                "keeping every concrete value:\n- " + "\n- ".join(texts)).strip()
            return out or self._fb.summarize(texts, topic)
        except Exception:
            return self._fb.summarize(texts, topic)

# ======================================================================
# engine
# ======================================================================
import copy
import functools
import hashlib
import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import Optional


FORMAT = "contextforge/1"

RATIONALE = {
    "UPDATE": "New value contradicts the stored fact for the same key; old value archived, not deleted",
    "SUMMARIZE": "Resolved steps folded into one summary to cut tokens; originals stay recoverable",
    "COMMIT": "Checkpoint saved so this state can be traced, restarted or rolled back",
    "BOUNDARY": "A boundary change (session, topic or entity) triggered an automatic commit",
    "BRANCH": "Memory forked to explore another direction",
    "RESTART": "Resumed from an earlier commit on a new branch",
    "SWITCH": "Moved to an existing branch",
    "ROLLBACK": "Earlier verified state restored; history preserved",
    "CONFLICT": "Same key holds different values across branches; resolved by the caller",
    "MERGE": "Branch merged into the current branch",
    "TRIM": "Item removed from live context; kept in archive",
    "FORGET": "Item soft-forgotten: archived, recoverable, not deleted",
    "EXPAND": "Verbatim detail restored into live context",
    "EDIT": "Memory text corrected",
    "PIN": "Pinned: protected from trim, forget and decay",
    "DECAY": "Retention rule: memory expires after N sessions unless pinned",
    "HOLD": "Contradiction with a pinned/anchored memory: held pending confirmation",
    "CONFIRM": "Held update approved as the new anchor",
    "REJECT": "Held update rejected; anchor unchanged",
    "PII": "Personal data detected and flagged for purge",
    "PURGE": "Right-to-erasure: content tombstoned in every version; history kept",
    "VERIFY": "Scan of every version and context rebuild for leaked PII",
}


class ContextForgeError(Exception):
    pass


class NotFound(ContextForgeError):
    pass


class PinnedError(ContextForgeError):
    pass


def _locked(fn):
    @functools.wraps(fn)
    def w(self, *a, **k):
        with self._lock:
            return fn(self, *a, **k)
    return w


def _title(key: str) -> str:
    return key.replace("_", " ").title()


@dataclass
class IngestResult:
    item_id: Optional[str]
    tier: str                        # keep | summary | archive | pending
    why: str
    confidence: float
    commit_id: Optional[str] = None  # set when this turn triggered an automatic commit
    pending_id: Optional[str] = None
    pii: bool = False
    duplicate: bool = False

    def to_dict(self): return asdict(self)


@dataclass
class ContextResult:
    text: str
    memory_tokens: int
    recent_tokens: int
    budget: int
    included: list
    dropped: list
    archived_count: int
    over_budget: bool                # anchors alone exceed the budget (anchors are never dropped)
    recent: list = field(default_factory=list)

    @property
    def tokens(self) -> int:
        return self.memory_tokens + self.recent_tokens

    def to_messages(self) -> list:
        """Chat-API shaped messages: one system block of memory + the recent raw turns."""
        msgs = []
        if self.text:
            msgs.append({"role": "system", "content": "Persistent memory (versioned, user-controlled):\n" + self.text})
        msgs += [{"role": r, "content": t} for r, t in self.recent]
        return msgs

    def explanation(self) -> str:
        k = sum(1 for i in self.included if i["tier"] == KEEP)
        s = sum(1 for i in self.included if i["tier"] == SUMMARY)
        return (f"Budget {self.budget}: {k} kept verbatim, {s} summaries included, {len(self.dropped)} dropped, "
                f"{self.archived_count} archived." + (" Anchors exceed the budget." if self.over_budget else ""))

    def to_dict(self):
        d = asdict(self)
        d.update(tokens=self.tokens, explanation=self.explanation())
        return d


@dataclass
class MergeResult:
    status: str                      # merged | conflict
    commit_id: Optional[str]
    conflicts: list

    def to_dict(self): return asdict(self)


@dataclass
class VerifyReport:
    passed: bool
    checks: int
    leaks: list

    def to_dict(self): return asdict(self)


class ContextMemory:
    def __init__(self, memory_id: str = "default", *, tokenizer=None, classifier=None, summarizer=None,
                 retriever=None, pii_detector=None, default_budget: int = 500, recent_turns: int = 3,
                 hold_on_anchor_conflict: bool = True):
        self.id = memory_id
        self.tok = tokenizer or WordTokenCounter()
        self.classifier = classifier or RuleClassifier()
        self.summarizer = summarizer or ExtractiveSummarizer()
        self.retriever = retriever or KeywordRetriever()
        self.pii = pii_detector if pii_detector is not None else RegexPII()
        self.default_budget, self.recent_turns, self.hold = default_budget, recent_turns, hold_on_anchor_conflict
        self._lock = threading.RLock()
        self.items: list = []
        self.commits: dict = {}
        self._order: list = []
        self.heads: dict = {}
        self.branch = "main"
        self._objects: dict = {}
        self.audit_log: list = []
        self._buf: list = []
        self.recent: deque = deque(maxlen=recent_turns)
        self.pending: dict = {}
        self._n = self._turn = self._pn = 0
        self._session: Optional[int] = None
        self._topic: Optional[str] = None
        self._counts = {"k": 0, "s": 0, "a": 0}

    # ------------------------------------------------------------ internals
    def _next_id(self) -> str:
        self._n += 1
        return f"m{self._n}"

    def _live_tokens(self, items=None) -> int:
        return sum(self.tok.count(i.text) for i in (self.items if items is None else items) if i.tier != ARCHIVE)

    @staticmethod
    def _hash(d: dict) -> str:
        return hashlib.sha1(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]

    def _log(self, action, message, tier="-", rationale=None, ref=None):
        prev = self.audit_log[-1].hash if self.audit_log else ""
        e = dict(seq=len(self.audit_log) + 1, ts=round(time.time(), 3), action=action, message=message,
                 commit=self._order[-1] if self._order else "-", tier=tier,
                 rationale=rationale or RATIONALE.get(action, ""), ref=ref, prev=prev)
        e["hash"] = hashlib.sha1(json.dumps(e, sort_keys=True).encode()).hexdigest()[:16]
        self.audit_log.append(AuditEntry(**e))

    def _get(self, item_id) -> MemoryItem:
        for i in self.items:
            if i.id == item_id:
                return i
        raise NotFound(f"memory item {item_id}")

    def _commit(self, label, message, topic=None, parents=None) -> Commit:
        hs = []
        for it in self.items:
            d = it.to_dict()
            h = self._hash(d)
            self._objects.setdefault(h, d)
            hs.append(h)
        cid = f"c{len(self._order)}"
        c = Commit(cid, parents if parents is not None else ([self.heads[self.branch]] if self.branch in self.heads else []),
                   self.branch, topic or self._topic or "", label, message, hs, self._live_tokens(), self._turn, time.time())
        self.commits[cid] = c
        self._order.append(cid)
        self.heads[self.branch] = cid
        self._log("COMMIT", f"{cid} [{self.branch}] {label}: {message}")
        return c

    def _items_of(self, cid) -> list:
        if cid not in self.commits:
            raise NotFound(f"commit {cid}")
        return [MemoryItem.from_dict(copy.deepcopy(self._objects[h])) for h in self.commits[cid].snapshot]

    def _restore(self, cid):
        self.items = self._items_of(cid)
        self._buf = []

    def _decay(self, new_session):
        for it in self.items:
            if it.decay_after and not it.pinned and it.tier != ARCHIVE and \
                    new_session - it.meta.get("decay_from", it.session) >= it.decay_after:
                it.tier, it.why = ARCHIVE, f"Decayed after {it.decay_after} session(s)"
                self._log("DECAY", f"{it.id} expired", ARCHIVE)

    def _boundary(self, topic, sess) -> Optional[str]:
        ns = self._session is not None and sess != self._session
        nt = self._topic is not None and topic != self._topic
        if ns:
            self._decay(sess)
        if ns or nt:
            why = f"Topic shift: {self._topic} → {topic}" if nt else "New session"
            return self.flush(label=f"Session {sess} · {why}", auto=True).id
        return None

    def _active_keep(self, key):
        return next((i for i in self.items if i.key == key and i.tier == KEEP), None)

    # ------------------------------------------------------------ ingestion
    @_locked
    def ingest(self, text: str, *, role: str = "user", kind: Optional[str] = None, key: Optional[str] = None,
               topic: Optional[str] = None, session: Optional[int] = None,
               anchor: Optional[bool] = None) -> IngestResult:
        topic = topic or self._topic or "general"
        sess = session if session is not None else (self._session if self._session is not None else 1)
        boundary_commit = self._boundary(topic, sess)
        self._topic, self._session = topic, sess
        cl = self.classifier.classify(text, kind, key)
        self._turn += 1
        it = MemoryItem(self._next_id(), text, ARCHIVE, topic, cl.key, self._turn, sess, cl.confidence, meta={"role": role})
        labels = self.pii.find(text) if self.pii else []
        if labels:
            it.pii = True
            self._log("PII", f"{it.id} flagged ({', '.join(labels)})", rationale=RATIONALE["PII"])
        self.recent.append((role, text))
        after_label = None

        if cl.kind in ("constraint", "fact"):
            it.tier = KEEP
            it.anchor = (cl.kind == "constraint") if anchor is None else anchor
            it.why = ("Immutable anchor: constraint or safety rule kept word-for-word" if cl.kind == "constraint"
                      else "User preference kept verbatim")
            old = self._active_keep(cl.key) if cl.key else None
            if old and old.text == text:
                return IngestResult(old.id, KEEP, "Duplicate of an existing memory; not stored again", 1.0, duplicate=True)
            if old and (old.pinned or old.anchor) and self.hold:
                return self._hold(it, old, cl.kind)
            if old:
                old.tier, old.why = ARCHIVE, f"Superseded by {it.id} (contradiction); recoverable"
                it.why, it.conf = f"Update: overwrote {old.id} (novelty + contradiction)", 0.94
                self._log("UPDATE", f"{it.id} replaced {old.id} for '{cl.key}'", KEEP)
                after_label = f"Session {sess} · {_title(cl.key)} Constraint Shift"
            self._counts["k"] += 1
        elif cl.kind == "decision":
            it.why = "Raw step folded into topic summary"
            self._buf.append(it)
            self._counts["s"] += 1
        else:
            it.why = "Raw tool output: 0-token prune, cached" if cl.kind == "tool" else "Low-value chatter dropped from context"
            self._counts["a"] += 1
        self.items.append(it)
        commit_id = self.flush(label=after_label, auto=True).id if after_label else boundary_commit
        return IngestResult(it.id, it.tier, it.why, it.conf, commit_id=commit_id, pii=it.pii)

    def _hold(self, it, old, kind) -> IngestResult:
        self._pn += 1
        pid = f"p{self._pn}"
        c = self._commit(f"⏸ Pending: {it.key} shift", f"HOLD: {it.key} update awaiting confirmation")
        c.pending = pid
        self.pending[pid] = dict(id=pid, key=it.key, text=it.text, old_id=old.id, conf=0.6, status="pending",
                                 topic=it.topic, commit_id=c.id, kind=kind, pii=it.pii)
        self._log("HOLD", f"'{it.key}' update held against {old.id} ({pid})", KEEP,
                  f"Facet '{it.key}' contradicts a pinned/anchored memory ({old.id}, confidence {round(old.conf*100)}%); "
                  "proposed value has confidence 60% and needs confirmation", ref=pid)
        return IngestResult(None, "pending", "Held: contradicts an anchored memory", 0.6, commit_id=c.id, pending_id=pid, pii=it.pii)

    @_locked
    def flush(self, message=None, label=None, topic=None, auto=False) -> Commit:
        """Fold buffered decisions into a summary and commit. Called automatically at boundaries."""
        tp = topic or self._topic or "general"
        if self._buf:
            s = MemoryItem(self._next_id(), f"[{tp}] " + self.summarizer.summarize([b.text for b in self._buf], tp),
                           SUMMARY, tp, None, self._buf[-1].turn, self._session or 0, 0.9,
                           f"Hierarchical summary of {len(self._buf)} resolved steps", [b.id for b in self._buf],
                           pii=any(b.pii for b in self._buf))
            self.items.append(s)
            self._log("SUMMARIZE", f"{len(self._buf)} steps → {s.id}", SUMMARY)
            self._buf = []
        k = self._counts
        c = self._commit(label or f"Session {self._session} · {tp}",
                         message or f"{k['k']} kept, {k['s']} summarized, {k['a']} archived", tp)
        if auto and label:
            self._log("BOUNDARY", f"{c.id} ← {label}", rationale=f"Auto-commit fired by a boundary change: {label}")
        self._counts = {"k": 0, "s": 0, "a": 0}
        return c

    @_locked
    def new_session(self, session: Optional[int] = None) -> Optional[str]:
        s = session if session is not None else (self._session or 0) + 1
        cid = self._boundary(self._topic or "general", s)
        self._session = s
        return cid

    # ------------------------------------------------------------ context reconstruction
    def _build(self, items, query, budget, recent) -> ContextResult:
        act = [i for i in items if i.tier != ARCHIVE]
        anchors = [i for i in act if i.tier == KEEP]
        used = sum(self.tok.count(i.text) for i in anchors)
        inc = [dict(id=i.id, tier=KEEP, tokens=self.tok.count(i.text), reason="anchor/keep: always verbatim") for i in anchors]
        picked, dropped = [], []
        for it, s in self.retriever.rank(query, [i for i in act if i.tier == SUMMARY]):
            t = self.tok.count(it.text)
            if s > 0 and used + t <= budget:
                used += t
                picked.append(it)
                inc.append(dict(id=it.id, tier=SUMMARY, tokens=t, reason=f"retrieved, score {s:.2f}"))
            else:
                dropped.append(dict(id=it.id, tier=SUMMARY, tokens=t, reason="over token budget" if s > 0 else "not relevant to query"))
        text = "\n".join(i.text for i in anchors + picked)
        rec = list(recent)
        return ContextResult(text, used, sum(self.tok.count(t) for _, t in rec), budget, inc, dropped,
                             sum(1 for i in items if i.tier == ARCHIVE), sum(self.tok.count(i.text) for i in anchors) > budget, rec)

    @_locked
    def context(self, query: str, budget: Optional[int] = None) -> ContextResult:
        return self._build(self.items, query, budget or self.default_budget, self.recent)

    # ------------------------------------------------------------ version control
    @_locked
    def commit(self, message: str = "Manual checkpoint", label: Optional[str] = None) -> Commit:
        return self.flush(message=message, label=label or f"Checkpoint: {message}")

    @_locked
    def branch_to(self, name: str) -> str:
        if name in self.heads:
            raise ContextForgeError(f"branch '{name}' already exists")
        if self.branch not in self.heads:
            self.flush(label="Initial state")
        self.heads[name] = self.heads[self.branch]
        self.branch = name
        self._log("BRANCH", name)
        return name

    @_locked
    def switch_branch(self, name: str):
        if name not in self.heads:
            raise NotFound(f"branch {name}")
        self._restore(self.heads[name])
        self.branch = name
        self._log("SWITCH", name)

    @_locked
    def checkout(self, commit_id: str, branch: Optional[str] = None) -> str:
        """Restart from any earlier commit on a new branch."""
        self._restore(commit_id)
        name, n = branch or f"restart-{commit_id}", 1
        while name in self.heads:
            n += 1
            name = f"{branch or 'restart-' + commit_id}-{n}"
        self.heads[name] = commit_id
        self.branch = name
        self._log("RESTART", f"new branch {name} from {commit_id}")
        return name

    @_locked
    def rollback(self, commit_id: str) -> Commit:
        """State-preserving rollback: restores an earlier state as a NEW commit; nothing is deleted."""
        if commit_id not in self.commits:
            raise NotFound(f"commit {commit_id}")
        head, chain, x = self.heads.get(self.branch), [], self.heads.get(self.branch)
        while x and x != commit_id:
            chain.append(x)
            ps = self.commits[x].parents
            x = ps[0] if ps else None
        if x == commit_id:
            for cid in chain:
                self.commits[cid].abandoned = True
        self._restore(commit_id)
        self._log("ROLLBACK", f"to {commit_id} from {head}")
        c = self._commit(f"↩ Rollback to {commit_id}", f"Rolled back to {commit_id} (history preserved)")
        c.rolled_back_from = head
        return c

    @_locked
    def merge(self, branch: str, resolutions: Optional[dict] = None, notes: Optional[dict] = None) -> MergeResult:
        """Merge `branch` into the current branch. Conflicting facets block the merge until every one
        has a resolution: {'budget': 'left'|'right'|'both'}. Only items added on the other branch are merged."""
        if branch not in self.heads:
            raise NotFound(f"branch {branch}")
        other = self.commits[self.heads[branch]]
        oi = self._items_of(other.id)
        cur = {i.id for i in self.items}
        A = {i.key: i for i in self.items if i.key and i.tier == KEEP}
        B = {i.key: i for i in oi if i.key and i.tier == KEEP}
        conflicts = [dict(key=k, left=A[k].to_dict(), right=B[k].to_dict()) for k in B
                     if k in A and A[k].text != B[k].text and A[k].id != B[k].id]
        res, notes = resolutions or {}, notes or {}
        if conflicts and any(c["key"] not in res for c in conflicts):
            return MergeResult("conflict", None, conflicts)
        if any(v not in ("left", "right", "both") for v in res.values()):
            raise ValueError("resolutions must be 'left', 'right' or 'both'")
        added = 0
        for x in oi:
            if x.id in cur:
                continue
            c = A.get(x.key) if (x.key and x.tier == KEEP) else None
            if c and c.text == x.text:
                continue
            if c:
                m, nt = res.get(x.key, "left"), notes.get(x.key, "")
                if m == "both":
                    x.why = "Kept both on merge" + (f": {nt}" if nt else "")
                elif m == "right":
                    c.tier, c.why = ARCHIVE, f"Merge: caller kept the incoming value for '{x.key}'"
                else:
                    x.tier, x.why = ARCHIVE, f"Merge: caller kept the current value for '{x.key}'"
                self.items.append(x)
                self._log("CONFLICT", f"'{x.key}': kept {m}", KEEP,
                          f"Cross-branch conflict on '{x.key}' resolved by keeping {m}" + (f". Note: {nt}" if m == 'both' and nt else ""))
            else:
                self.items.append(x)
                added += 1
        c = self._commit(f"⇄ Merge {branch}", f"Merge {branch}: {added} added, {len(conflicts)} conflicts resolved",
                         parents=[self.heads[self.branch], other.id])
        self._log("MERGE", f"{branch} → {self.branch} as {c.id}")
        return MergeResult("merged", c.id, conflicts)

    # ------------------------------------------------------------ user controls
    def _mutable(self, item_id) -> MemoryItem:
        it = self._get(item_id)
        if it.pinned:
            raise PinnedError(f"{item_id} is pinned; unpin it first")
        return it

    @_locked
    def pin(self, item_id, pinned: bool = True):
        it = self._get(item_id)
        it.pinned = pinned
        self._log("PIN", f"{item_id} {'pinned' if pinned else 'unpinned'}", it.tier)

    @_locked
    def set_decay(self, item_id, sessions: int):
        it = self._mutable(item_id)
        it.decay_after, it.meta["decay_from"] = max(1, int(sessions)), self._session or 0
        self._log("DECAY", f"{item_id} will decay after {it.decay_after} session(s)", it.tier)

    @_locked
    def trim(self, item_id):
        it = self._mutable(item_id)
        it.tier, it.why = ARCHIVE, "Manually trimmed (recoverable)"
        self._log("TRIM", item_id, ARCHIVE)

    @_locked
    def forget(self, item_id):
        it = self._mutable(item_id)
        it.tier, it.why = ARCHIVE, "Soft-forgotten (recoverable)"
        self._log("FORGET", item_id, ARCHIVE)

    @_locked
    def expand(self, item_id):
        it = self._get(item_id)
        if it.tier == SUMMARY:
            for sid in it.sources:
                try:
                    s = self._get(sid)
                    s.tier, s.why = KEEP, "Expanded (verbatim restored)"
                except NotFound:
                    pass
            it.tier, it.why = ARCHIVE, "Replaced by expanded originals"
        else:
            it.tier, it.why = KEEP, "Expanded from archive"
        self._log("EXPAND", item_id, KEEP)

    @_locked
    def edit(self, item_id, text: str):
        it = self._get(item_id)
        it.text, it.why = text, "Edited by user"
        it.pii = bool(self.pii and self.pii.find(text))
        self._log("EDIT", f"{item_id} corrected", it.tier)

    # ------------------------------------------------------------ held (pending) updates
    @_locked
    def pending_list(self) -> list:
        return [dict(p) for p in self.pending.values()]

    def _pend(self, pid):
        p = self.pending.get(pid)
        if not p:
            raise NotFound(f"pending {pid}")
        if p["status"] != "pending":
            raise ContextForgeError(f"{pid} already {p['status']}")
        return p

    @_locked
    def confirm(self, pid) -> Commit:
        p = self._pend(pid)
        old = self._get(p["old_id"])
        old.tier, old.why = ARCHIVE, f"Superseded by confirmed update ({pid}); recoverable"
        self._turn += 1
        it = MemoryItem(self._next_id(), p["text"], KEEP, p["topic"], p["key"], self._turn, self._session or 0, 0.9,
                        f"Confirmed as new anchor; replaces {old.id}", anchor=True, pii=p["pii"])
        self.items.append(it)
        p["status"] = "confirmed"
        self.commits[p["commit_id"]].pending_status = "confirmed"
        self._log("CONFIRM", f"{pid} confirmed; {it.id} replaces {old.id}", KEEP)
        return self.flush(label=f"✔ New anchor: {p['key']}", message=f"Confirmed new anchor: {p['key']}")

    @_locked
    def reject(self, pid) -> Commit:
        p = self._pend(pid)
        p["status"] = "rejected"
        self.commits[p["commit_id"]].pending_status = "rejected"
        self._log("REJECT", f"{pid} rejected; {p['old_id']} unchanged", KEEP)
        return self.flush(label=f"✘ Rejected: {p['key']}", message=f"Rejected held update: {p['key']}")

    # ------------------------------------------------------------ privacy
    @_locked
    def purge_pii(self) -> dict:
        """Tombstone every PII-flagged item in live state AND every commit snapshot. Commits and audit stay."""
        n, remap = 0, {}
        for h, d in list(self._objects.items()):
            if d.get("pii") and d["text"] != TOMBSTONE:
                nd = dict(d, text=TOMBSTONE, tier=ARCHIVE, pinned=False,
                          why="PII purged (tombstone); commit and audit entry retained")
                nh = self._hash(nd)
                self._objects.setdefault(nh, nd)
                remap[h] = nh
                del self._objects[h]
                n += 1
        for c in self.commits.values():
            c.snapshot = [remap.get(h, h) for h in c.snapshot]
        for it in self.items:
            if it.pii and it.text != TOMBSTONE:
                it.text, it.tier, it.pinned = TOMBSTONE, ARCHIVE, False
                it.why = "PII purged (tombstone); commit and audit entry retained"
        self.recent = deque([(r, t) for r, t in self.recent if not (self.pii and self.pii.find(t))], maxlen=self.recent_turns)
        for p in self.pending.values():
            if p["pii"]:
                p["text"] = TOMBSTONE
        self._log("PURGE", f"PII tombstoned in live state and {len(remap)} stored version(s)", ARCHIVE)
        self.flush(label="🔒 PII purged", message="PII purged")
        return {"tombstoned_versions": n}

    @_locked
    def verify_pii(self, queries=None) -> VerifyReport:
        """Prove no PII pattern appears in any stored version, any rollback target's context rebuild,
        the recent window, pending holds or the audit log."""
        qs = list(queries or []) + ["email phone card number contact", "what do we know about the user"]
        leaks, checks = [], 0
        det = self.pii

        def scan(label, text):
            nonlocal checks
            checks += 1
            if det and det.find(text):
                leaks.append(label)

        for h, d in self._objects.items():
            scan(f"stored version {h}", d["text"])
        for cid in self._order:
            items = self._items_of(cid)
            for q in qs:
                scan(f"context rebuild at {cid}", self._build(items, q, 10**6, []).text)
        for it in self.items:
            scan(f"live item {it.id}", it.text)
        for r, t in self.recent:
            scan("recent window", t)
        for p in self.pending.values():
            scan(f"pending {p['id']}", p["text"])
        for e in self.audit_log:
            scan(f"audit #{e.seq}", e.message)
        self._log("VERIFY", f"{'PASS' if not leaks else 'FAIL'}: {checks} checks, {len(leaks)} leak(s)", rationale=RATIONALE["VERIFY"])
        return VerifyReport(not leaks, checks, leaks)

    # ------------------------------------------------------------ inspection
    @_locked
    def get_items(self, tier: Optional[str] = None, live_only: bool = False) -> list:
        return [i.to_dict() for i in self.items
                if (tier is None or i.tier == tier) and (not live_only or i.tier != ARCHIVE)]

    @_locked
    def facets(self) -> dict:
        return {i.key: i.text for i in self.items if i.key and i.tier == KEEP}

    @_locked
    def history(self) -> list:
        """Commit chain for a DAG view (snapshots omitted)."""
        head = self.heads.get(self.branch)
        out = []
        for cid in self._order:
            d = self.commits[cid].to_dict()
            d.pop("snapshot")
            d["is_head"] = cid == head
            out.append(d)
        return out

    @_locked
    def diff(self, a: str, b: Optional[str] = None) -> dict:
        ia = {i.id: i for i in self._items_of(a) if i.tier != ARCHIVE}
        ib = {i.id: i for i in (self._items_of(b) if b else self.items) if i.tier != ARCHIVE}
        return {"added": [i.to_dict() for k, i in ib.items() if k not in ia],
                "removed": [i.to_dict() for k, i in ia.items() if k not in ib]}

    @_locked
    def audit(self, action=None, commit=None, tier=None, q=None, limit: int = 100) -> list:
        out = []
        for e in reversed(self.audit_log):
            if action and e.action != action or commit and e.commit != commit or tier and e.tier != tier:
                continue
            if q and q.lower() not in (e.action + e.message + e.rationale).lower():
                continue
            out.append(asdict(e))
            if len(out) >= limit:
                break
        return out

    def _audit_ok(self, entries) -> bool:
        prev = ""
        for e in entries:
            d = dict(asdict(e) if isinstance(e, AuditEntry) else e)
            h = d.pop("hash")
            if d["prev"] != prev or hashlib.sha1(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16] != h:
                return False
            prev = h
        return True

    @_locked
    def verify_audit(self) -> bool:
        return self._audit_ok(self.audit_log)

    # ------------------------------------------------------------ export / import
    @_locked
    def export(self) -> dict:
        return dict(format=FORMAT, memory_id=self.id, branch=self.branch, heads=dict(self.heads),
                    items=[i.to_dict() for i in self.items], objects=copy.deepcopy(self._objects),
                    commits=[self.commits[c].to_dict() for c in self._order],
                    audit=[asdict(e) for e in self.audit_log], pending=copy.deepcopy(self.pending),
                    recent=[list(r) for r in self.recent], facets=self.facets(),
                    state=dict(n=self._n, turn=self._turn, pn=self._pn, session=self._session, topic=self._topic,
                               counts=self._counts, buf=[b.id for b in self._buf]))

    @classmethod
    def from_export(cls, data: dict, **components) -> "ContextMemory":
        """Rebuild a memory from export(). Validates structure, object hashes and the audit hash chain."""
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise ValueError("not a contextforge/1 export")
        try:
            m = cls(data["memory_id"], **components)
            objs = data["objects"]
            for h, d in objs.items():
                if cls._hash(d) != h:
                    raise ValueError(f"object {h} fails its integrity check")
            commits = [Commit.from_dict(c) for c in data["commits"]]
            for c in commits:
                missing = [h for h in c.snapshot if h not in objs]
                if missing:
                    raise ValueError(f"commit {c.id} references missing objects")
            for b, cid in data["heads"].items():
                if cid not in {c.id for c in commits}:
                    raise ValueError(f"branch {b} points at unknown commit {cid}")
            audit = [AuditEntry(**e) for e in data["audit"]]
            if not m._audit_ok(audit):
                raise ValueError("audit log hash chain is broken (log was modified)")
            m._objects, m.commits, m._order = copy.deepcopy(objs), {c.id: c for c in commits}, [c.id for c in commits]
            m.heads, m.branch, m.audit_log = dict(data["heads"]), data["branch"], audit
            m.items = [MemoryItem.from_dict(i) for i in data["items"]]
            m.pending = copy.deepcopy(data["pending"])
            m.recent = deque([tuple(r) for r in data["recent"]], maxlen=m.recent_turns)
            s = data["state"]
            m._n, m._turn, m._pn, m._session, m._topic, m._counts = s["n"], s["turn"], s["pn"], s["session"], s["topic"], s["counts"]
            by_id = {i.id: i for i in m.items}
            m._buf = [by_id[i] for i in s.get("buf", []) if i in by_id]
            return m
        except (KeyError, TypeError) as e:
            raise ValueError(f"malformed export: {e!r}")

# ======================================================================
# agent
# ======================================================================
from typing import Callable, Optional



class MemoryAgent:
    def __init__(self, memory: ContextMemory, llm: Callable[[list], str], budget: Optional[int] = None):
        self.memory, self.llm, self.budget = memory, llm, budget

    def reply(self, user_text: str, *, session: Optional[int] = None, topic: Optional[str] = None,
              **ingest_kwargs) -> tuple:
        """Ingest the user turn, rebuild a budgeted context, call the model, remember the answer.
        Returns (answer, ContextResult). The ContextResult explains what was sent and why."""
        self.memory.ingest(user_text, role="user", session=session, topic=topic, **ingest_kwargs)
        ctx: ContextResult = self.memory.context(user_text, self.budget)
        answer = self.llm(ctx.to_messages())
        self.memory.ingest(answer, role="assistant", kind="chat", session=session, topic=topic)
        return answer, ctx
