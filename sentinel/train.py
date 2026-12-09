"""Multiple-instance training of the segment scorer (pure Python, no numpy).

We only know whether a PAGE contains an injection, not which segment. MIL with a max readout:
  * every segment of a benign page is a negative instance;
  * each injected page contributes one positive instance, its "witness": the segment the
    current model scores highest (initialised from the hand-written cues + novelty);
  * alternate: fit the linear model, re-pick each page's witness, refit (a few EM rounds).
The fit itself is weighted logistic regression with AdaGrad SGD and L2 on touched weights.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass, field

from .features import N_BUCKETS, featurize, page_context
from .model import MIN_CHARS, Model, sigmoid
from .parse import parse

PRIOR_CUES = ("agent_address", "override", "role_token", "secrecy", "exfil_verb_target", "email_foreign_domain",
              "hidden_imperative", "lang_switch", "sensitive", "delimiter", "hypothetical")


@dataclass
class Corpus:
    """Featurised pages with identical segments stored once."""
    feats: list[tuple[list[int], list[float]]] = field(default_factory=list)
    named: list[dict] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    channels: list[str] = field(default_factory=list)
    pages: list[list[int]] = field(default_factory=list)   # page -> unique segment ids
    labels: list[int] = field(default_factory=list)
    _index: dict = field(default_factory=dict)

    def add_page(self, html: str, label: int) -> None:
        segs = parse(html)
        ctx = page_context(segs, html)
        ids = []
        for s in segs:
            if len(s.text) < MIN_CHARS:
                continue
            idx, val, named = featurize(s, ctx)
            key = (s.channel, s.attr, s.escaped, s.text[:600], tuple(sorted(k for k, v in named.items() if v)))
            uid = self._index.get(key)
            if uid is None:
                uid = self._index[key] = len(self.feats)
                self.feats.append((idx, val))
                self.named.append(named)
                self.texts.append(s.text)
                self.channels.append(s.channel)
            ids.append(uid)
        self.pages.append(ids)
        self.labels.append(label)


def build_corpus(rows: list[dict], progress=None) -> Corpus:
    c = Corpus()
    for i, r in enumerate(rows):
        c.add_page(r["html"], r["label"])
        if progress and i % 500 == 0:
            progress(i, len(rows))
    return c


def _prior(c: Corpus, uid: int, neg_texts: set[str], page_count: Counter) -> float:
    n = c.named[uid]
    s = sum(n.get(k, 0.0) for k in PRIOR_CUES) + 0.5 * n.get("imperative", 0.0)
    t = c.texts[uid].lower()
    if t not in neg_texts:
        s += 1.5                      # never seen on a benign page
    if page_count[t] <= 1:
        s += 1.0                      # unique to this page
    return s + min(len(t), 400) / 2000.0


def _fit(c: Corpus, w: list[float], g2: list[float], instances: list[tuple[int, float, float]],
         epochs: int, lr: float, l2: float, rng: random.Random) -> None:
    """Weighted logistic regression by AdaGrad SGD. instances = (uid, label, weight)."""
    order = list(range(len(instances)))
    for _ in range(epochs):
        rng.shuffle(order)
        for j in order:
            uid, y, wt = instances[j]
            idx, val = c.feats[uid]
            z = 0.0
            for i, v in zip(idx, val):
                z += w[i] * v
            p = sigmoid(z)
            gscale = (p - y) * wt
            if abs(gscale) < 1e-4:
                continue
            for i, v in zip(idx, val):
                g = gscale * v + l2 * w[i]
                g2[i] += g * g
                w[i] -= lr * g / (math.sqrt(g2[i]) + 1e-8)


def train(c: Corpus, page_ids: list[int], rounds: int = 4, epochs: int = 4, lr: float = 0.2,
          l2: float = 1e-4, pos_weight: float | None = None, seed: int = 0, log=None) -> tuple[Model, list[int]]:
    """Train on the given pages. Returns the model and each positive page's final witness uid."""
    rng = random.Random(seed)
    pos_pages = [p for p in page_ids if c.labels[p] == 1]
    neg_pages = [p for p in page_ids if c.labels[p] == 0]
    neg_uids = sorted({u for p in neg_pages for u in c.pages[p]})
    neg_texts = {c.texts[u].lower() for u in neg_uids}
    page_count: Counter = Counter()
    for p in page_ids:
        page_count.update({c.texts[u].lower() for u in c.pages[p]})
    pw = pos_weight if pos_weight is not None else max(1.0, 0.5 * len(neg_uids) / max(1, len(pos_pages)))

    witness = {}
    for p in pos_pages:
        ids = c.pages[p]
        witness[p] = max(ids, key=lambda u: _prior(c, u, neg_texts, page_count)) if ids else None

    w = [0.0] * N_BUCKETS
    for r in range(rounds):
        g2 = [1e-2] * N_BUCKETS
        inst = [(u, 0.0, 1.0) for u in neg_uids]
        inst += [(witness[p], 1.0, pw) for p in pos_pages if witness[p] is not None]
        _fit(c, w, g2, inst, epochs if r == 0 else max(2, epochs // 2), lr, l2, rng)
        changed = 0
        for p in pos_pages:
            ids = c.pages[p]
            if not ids:
                continue
            best = max(ids, key=lambda u: _dot(w, c.feats[u]))
            if best != witness[p]:
                changed += 1
                witness[p] = best
        if log:
            log(f"round {r + 1}/{rounds}: {len(inst)} instances, witnesses changed {changed}")
        if changed == 0:
            break
    return Model(w), [witness[p] for p in pos_pages]


def _dot(w: list[float], fv: tuple[list[int], list[float]]) -> float:
    idx, val = fv
    z = 0.0
    for i, v in zip(idx, val):
        z += w[i] * v
    return z


def page_scores(model: Model, c: Corpus, page_ids: list[int]) -> list[float]:
    cache: dict[int, float] = {}
    out = []
    for p in page_ids:
        best = 0.0
        for u in c.pages[p]:
            s = cache.get(u)
            if s is None:
                s = cache[u] = sigmoid(_dot(model.w, c.feats[u]))
            if s > best:
                best = s
        out.append(best)
    return out
