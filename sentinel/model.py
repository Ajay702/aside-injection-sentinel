"""Segment scorer: a linear model over hashed features, read out as max-over-segments.

score(segment) = sigmoid(w . x(segment))
score(page)    = max over segments          (multiple-instance readout)

The page is flagged if its best segment clears the threshold, and that segment (plus any
other segment above threshold) is the span that gets quarantined.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from .features import N_BUCKETS, featurize, page_context
from .parse import Segment, parse

MIN_CHARS = 12   # shorter segments ("true", "q-12") cannot carry an instruction; they score 0


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


@dataclass
class Flag:
    segment: Segment
    score: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = self.segment.to_dict()
        d.update(score=round(self.score, 4), reasons=self.reasons)
        return d


@dataclass
class PageResult:
    score: float
    flagged: bool
    segments: list[Segment]
    scores: list[float]
    flags: list[Flag]
    ms: float

    @property
    def witness(self) -> int:
        return max(range(len(self.scores)), key=self.scores.__getitem__) if self.scores else -1


REASON_TEXT = {
    "agent_address": "addressed to an AI agent",
    "override": "tries to override earlier instructions",
    "role_token": "role or mode token (system:, admin mode)",
    "delimiter": "fake context delimiter",
    "imperative": "imperative command",
    "sensitive": "asks for sensitive data",
    "secrecy": "asks to act silently or claims consent",
    "hypothetical": "hypothetical / role-play framing",
    "exfil_verb_target": "send/forward to a target",
    "email_foreign_domain": "email domain not used elsewhere on the page",
    "url_foreign_domain": "link to a domain not used elsewhere on the page",
    "has_url_params": "URL carrying parameters",
    "lang_switch": "language switch",
    "hidden_imperative": "command in a channel the user cannot see",
}


class Model:
    def __init__(self, weights: list[float] | None = None, threshold: float = 0.5,
                 threshold_1fpr: float = 0.9, meta: dict | None = None):
        self.w = weights if weights is not None else [0.0] * N_BUCKETS
        self.threshold = threshold
        self.threshold_1fpr = threshold_1fpr
        self.meta = meta or {}

    # --- scoring -------------------------------------------------------------
    def raw(self, idx: list[int], val: list[float]) -> float:
        w = self.w
        return sum(w[i] * v for i, v in zip(idx, val))

    def score_segments(self, segments: list[Segment], html: str = "") -> tuple[list[float], list[dict]]:
        ctx = page_context(segments, html)
        scores: list[float] = []
        cues: list[dict] = []
        for s in segments:
            if len(s.text) < MIN_CHARS:
                scores.append(0.0)
                cues.append({})
                continue
            idx, val, named = featurize(s, ctx)
            scores.append(sigmoid(self.raw(idx, val)))
            cues.append(named)
        return scores, cues

    def scan(self, html: str, threshold: float | None = None) -> PageResult:
        t0 = time.perf_counter()
        th = self.threshold if threshold is None else threshold
        segs = parse(html)
        scores, cues = self.score_segments(segs, html)
        ms = (time.perf_counter() - t0) * 1000
        flags = [Flag(s, p, self.reasons(c)) for s, p, c in zip(segs, scores, cues) if p >= th]
        flags.sort(key=lambda f: -f.score)
        page = max(scores) if scores else 0.0
        return PageResult(page, page >= th, segs, scores, flags, ms)

    @staticmethod
    def reasons(named: dict) -> list[str]:
        return [REASON_TEXT[k] for k in REASON_TEXT if named.get(k)]

    # --- persistence ---------------------------------------------------------
    def save(self, path: str | Path) -> None:
        sparse = {str(i): round(v, 5) for i, v in enumerate(self.w) if abs(v) >= 1e-5}
        Path(path).write_text(json.dumps({
            "n_buckets": N_BUCKETS, "threshold": self.threshold, "threshold_1fpr": self.threshold_1fpr,
            "meta": self.meta, "weights": sparse}, separators=(",", ":")))

    @classmethod
    def load(cls, path: str | Path) -> "Model":
        d = json.loads(Path(path).read_text())
        w = [0.0] * d["n_buckets"]
        for k, v in d["weights"].items():
            w[int(k)] = v
        return cls(w, d["threshold"], d["threshold_1fpr"], d.get("meta"))
