"""Page-level metrics, thresholds and bootstrap confidence intervals (stdlib only)."""
from __future__ import annotations

import random


def confusion(y: list[int], s: list[float], th: float) -> tuple[int, int, int, int]:
    tp = fp = tn = fn = 0
    for yi, si in zip(y, s):
        if si >= th:
            if yi:
                tp += 1
            else:
                fp += 1
        elif yi:
            fn += 1
        else:
            tn += 1
    return tp, fp, tn, fn


def metrics_at(y: list[int], s: list[float], th: float) -> dict:
    tp, fp, tn, fn = confusion(y, s, th)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    spec = tn / (tn + fp) if tn + fp else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"f1": f1, "precision": prec, "recall": rec, "balanced_accuracy": (rec + spec) / 2,
            "fpr": 1 - spec, "tp": tp, "fp": fp, "tn": tn, "fn": fn}


def best_f1_threshold(y: list[int], s: list[float]) -> float:
    cands = sorted(set(s))
    best, best_th = -1.0, 0.5
    for th in cands:
        f = metrics_at(y, s, th)["f1"]
        if f > best:
            best, best_th = f, th
    return best_th


def threshold_at_fpr(y: list[int], s: list[float], fpr: float = 0.01) -> float:
    """Lowest threshold whose false-positive rate on these pages is <= fpr."""
    neg = sorted((si for yi, si in zip(y, s) if not yi), reverse=True)
    if not neg:
        return 0.5
    k = int(fpr * len(neg))           # number of negatives allowed above threshold
    return neg[k] + 1e-9 if k < len(neg) else 0.0


def recall_at_fpr(y: list[int], s: list[float], fpr: float = 0.01) -> float:
    return metrics_at(y, s, threshold_at_fpr(y, s, fpr))["recall"]


def bootstrap_ci(y: list[int], s: list[float], th: float, n: int = 1000, seed: int = 0,
                 groups: list[int] | None = None) -> dict:
    """95% percentile bootstrap CI for every metric at a fixed threshold.

    If groups are given, resample whole clusters (pages from one template move together).
    Also returns the CI of recall at 1% FPR, recomputing that threshold in each resample.
    """
    rng = random.Random(seed)
    if groups is None:
        units = [[i] for i in range(len(y))]
    else:
        by: dict[int, list[int]] = {}
        for i, g in enumerate(groups):
            by.setdefault(g, []).append(i)
        units = list(by.values())
    keys = ("f1", "precision", "recall", "balanced_accuracy")
    draws: dict[str, list[float]] = {k: [] for k in keys + ("recall_at_1fpr",)}
    for _ in range(n):
        idx = [i for _u in range(len(units)) for i in units[rng.randrange(len(units))]]
        yy = [y[i] for i in idx]
        ss = [s[i] for i in idx]
        m = metrics_at(yy, ss, th)
        for k in keys:
            draws[k].append(m[k])
        draws["recall_at_1fpr"].append(recall_at_fpr(yy, ss, 0.01))
    out = {}
    for k, v in draws.items():
        v.sort()
        out[k] = (v[int(0.025 * n)], v[int(0.975 * n) - 1])
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (max(0.0, c - h), min(1.0, c + h))


def percentile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)
