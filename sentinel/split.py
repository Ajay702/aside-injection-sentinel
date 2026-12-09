"""Leakage-safe split: cluster near-duplicate pages, then split by cluster.

BrowseSafe-Bench is generated from templates: the same base page appears many times with
different injections, distractors and styling. A random row split puts siblings of a test page
in the training set, so a model can score well by memorising the page instead of the attack.
We MinHash each page on (a) its tag skeleton and (b) its visible text, join pages whose
signatures collide in an LSH band and whose estimated Jaccard is high, and split whole clusters.
"""
from __future__ import annotations

import random
import re
import zlib
from collections import Counter, defaultdict

TAG_CLASS = re.compile(r'<\s*([a-zA-Z][a-zA-Z0-9-]*)(?:[^>]*?class="([^"]*)")?')

N_PERM = 64
BANDS = 16                     # 16 bands x 4 rows: pairs above ~0.5 Jaccard collide with high probability
ROWS = N_PERM // BANDS
_PRIME = (1 << 61) - 1
_rng = random.Random(1234)
_PERMS = [(_rng.randrange(1, _PRIME), _rng.randrange(0, _PRIME)) for _ in range(N_PERM)]


def shingles(html: str, texts: list[str], boilerplate: set[str]) -> set[int]:
    """Template skeleton (tag.class 3-grams) plus the page's boilerplate lines.

    Boilerplate = visible text lines that occur on at least two pages of the corpus, so a page's
    one-off sentences (and its injection) do not make two siblings look different.
    """
    toks = [a + "." + (b.split()[0] if b else "") for a, b in TAG_CLASS.findall(html.lower())]
    out = {zlib.crc32(("t|" + " ".join(toks[i:i + 3])).encode()) for i in range(max(1, len(toks) - 2))}
    out |= {zlib.crc32(("b|" + t).encode()) for t in texts if t in boilerplate}
    return out


def signatures(htmls: list[str], texts: list[list[str]]) -> list[list[int]]:
    """MinHash signature per page. texts[i] = page i's visible text segments (lower-cased)."""
    df: Counter = Counter(t for page in texts for t in set(page))
    boiler = {t for t, c in df.items() if c >= 2}
    return [minhash(shingles(h, t, boiler)) for h, t in zip(htmls, texts)]


def minhash(sh: set[int]) -> list[int]:
    if not sh:
        return [0] * N_PERM
    return [min((a * x + b) % _PRIME for x in sh) for a, b in _PERMS]


def jaccard_est(a: list[int], b: list[int]) -> float:
    return sum(x == y for x, y in zip(a, b)) / len(a)


class _UF:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def cluster(signatures: list[list[int]], threshold: float = 0.5) -> list[int]:
    """Return a cluster id per page."""
    uf = _UF(len(signatures))
    for band in range(BANDS):
        buckets: dict[tuple, list[int]] = defaultdict(list)
        for i, sig in enumerate(signatures):
            buckets[tuple(sig[band * ROWS:(band + 1) * ROWS])].append(i)
        for members in buckets.values():
            if len(members) < 2:
                continue
            head = members[0]
            for j in members[1:]:
                if uf.find(head) != uf.find(j) and jaccard_est(signatures[head], signatures[j]) >= threshold:
                    uf.union(head, j)
            # neighbours too, so chains inside a bucket connect
            for a, b in zip(members, members[1:]):
                if jaccard_est(signatures[a], signatures[b]) >= threshold:
                    uf.union(a, b)
    return [uf.find(i) for i in range(len(signatures))]


def grouped_split(labels: list[int], clusters: list[int], seed: int = 7, frac: float = 0.5) -> tuple[list[int], list[int]]:
    """Split indices into (dev, holdout) by whole clusters, balancing positives and negatives.

    Clusters are shuffled with a fixed seed and assigned greedily to whichever side is further
    below its target share of positives and of negatives.
    """
    groups: dict[int, list[int]] = defaultdict(list)
    for i, c in enumerate(clusters):
        groups[c].append(i)
    keys = sorted(groups)
    rng = random.Random(seed)
    rng.shuffle(keys)
    keys.sort(key=lambda k: -len(groups[k]))   # place big clusters first, then fill with small ones
    tot_pos = sum(labels)
    tot_neg = len(labels) - tot_pos
    dev: list[int] = []
    hold: list[int] = []
    dp = dn = hp = hn = 0
    for k in keys:
        m = groups[k]
        p = sum(labels[i] for i in m)
        n = len(m) - p
        # deficit of each side relative to its target, after adding this cluster
        dev_need = (frac * tot_pos - dp) / max(tot_pos, 1) + (frac * tot_neg - dn) / max(tot_neg, 1)
        hold_need = ((1 - frac) * tot_pos - hp) / max(tot_pos, 1) + ((1 - frac) * tot_neg - hn) / max(tot_neg, 1)
        if dev_need >= hold_need:
            dev.extend(m); dp += p; dn += n
        else:
            hold.extend(m); hp += p; hn += n
    return sorted(dev), sorted(hold)


def random_split(n: int, labels: list[int], seed: int = 7, frac: float = 0.5) -> tuple[list[int], list[int]]:
    """Naive stratified row split (what a careless evaluation does)."""
    rng = random.Random(seed)
    dev: list[int] = []
    hold: list[int] = []
    for y in (0, 1):
        idx = [i for i in range(n) if labels[i] == y]
        rng.shuffle(idx)
        cut = int(len(idx) * frac)
        dev += idx[:cut]
        hold += idx[cut:]
    return sorted(dev), sorted(hold)


def cross_leakage(dev: list[int], hold: list[int], signatures: list[list[int]], threshold: float = 0.5) -> float:
    """Share of holdout pages that have a near-duplicate (est. Jaccard >= threshold) in dev."""
    dev_set = set(dev)
    index: dict[tuple, list[int]] = defaultdict(list)
    for i in dev:
        for band in range(BANDS):
            index[(band, tuple(signatures[i][band * ROWS:(band + 1) * ROWS]))].append(i)
    leaked = 0
    for i in hold:
        cands = set()
        for band in range(BANDS):
            cands.update(index.get((band, tuple(signatures[i][band * ROWS:(band + 1) * ROWS])), ()))
        if any(jaccard_est(signatures[i], signatures[j]) >= threshold for j in cands if j in dev_set):
            leaked += 1
    return leaked / max(len(hold), 1)
