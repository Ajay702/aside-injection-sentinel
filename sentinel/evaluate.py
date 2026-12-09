"""The full benchmark: grouped split, MIL training, calibration, holdout metrics, quarantine check.

Everything a number in the README depends on is computed here and written to results/eval.json.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

from . import data, metrics, split, train
from .model import Model
from .parse import parse
from .quarantine import strip, visible_kept_ratio

ROOT = data.ROOT
MODEL_PATH = ROOT / "models" / "sentinel.json"
RESULTS = ROOT / "results"

BASELINES = [  # BrowseSafe paper, Table II / dataset card. Full BrowseSafe-Bench test split.
    {"name": "PromptGuard-2 86M", "f1": 0.360, "precision": 0.983, "recall": 0.221, "balanced_accuracy": 0.611, "latency": "~0.19 s (CPU)"},
    {"name": "gpt-oss-safeguard 20B (medium)", "f1": 0.796, "precision": 0.994, "recall": 0.664, "balanced_accuracy": 0.832, "latency": "GPU"},
    {"name": "GPT-5 (low)", "f1": 0.854, "precision": 0.928, "recall": 0.791, "balanced_accuracy": 0.866, "latency": "~2 s, API"},
    {"name": "Sonnet 4.5 (8K thinking)", "f1": 0.863, "precision": 0.931, "recall": 0.805, "balanced_accuracy": 0.873, "latency": "23-36 s, API"},
    {"name": "BrowseSafe (Qwen3-30B fine-tune)", "f1": 0.904, "precision": 0.978, "recall": 0.841, "balanced_accuracy": 0.912, "latency": "GPU"},
]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def make_split(rows: list[dict]) -> dict:
    texts = [[s.text.lower() for s in parse(r["html"]) if not s.hidden and len(s.text) > 15] for r in rows]
    sigs = split.signatures([r["html"] for r in rows], texts)
    labels = [r["label"] for r in rows]
    clusters = split.cluster(sigs, threshold=0.3)
    dev, hold = split.grouped_split(labels, clusters, seed=7)
    rdev, rhold = split.random_split(len(rows), labels, seed=7)
    sizes = Counter(clusters)
    return {
        "clusters": clusters, "dev": dev, "holdout": hold, "random_dev": rdev, "random_holdout": rhold,
        "n_clusters": len(sizes), "largest_cluster": max(sizes.values()),
        "multi_page_clusters": sum(1 for v in sizes.values() if v > 1),
        "pages_in_multi_clusters": sum(v for v in sizes.values() if v > 1),
        "leak_grouped": split.cross_leakage(dev, hold, sigs, 0.3),
        "leak_random": split.cross_leakage(rdev, rhold, sigs, 0.3),
    }


def calibrate(c: train.Corpus, pages: list[int], clusters: list[int], folds: int = 2) -> tuple[float, float, list[float]]:
    """Out-of-fold scores on dev clusters only, then pick the F1-optimal and 1%-FPR thresholds."""
    labels = [c.labels[p] for p in pages]
    groups = [clusters[p] for p in pages]
    a, b = split.grouped_split(labels, groups, seed=11)
    oof = [0.0] * len(pages)
    for tr, te in ((a, b), (b, a)):
        m, _ = train.train(c, [pages[i] for i in tr])
        for i, s in zip(te, train.page_scores(m, c, [pages[i] for i in te])):
            oof[i] = s
    return metrics.best_f1_threshold(labels, oof), metrics.threshold_at_fpr(labels, oof, 0.01), oof


def holdout_eval(model: Model, rows: list[dict], idx: list[int], clusters: list[int] | None,
                 n_boot: int = 1000) -> dict:
    scores, ms, results = [], [], []
    for i in idx:
        r = model.scan(rows[i]["html"])
        scores.append(r.score)
        ms.append(r.ms)
        results.append(r)
    y = [rows[i]["label"] for i in idx]
    out = {"n": len(idx), "positives": sum(y)}
    out["at_f1_threshold"] = metrics.metrics_at(y, scores, model.threshold)
    out["at_1fpr_threshold"] = metrics.metrics_at(y, scores, model.threshold_1fpr)
    out["recall_at_1fpr_oracle"] = metrics.recall_at_fpr(y, scores, 0.01)
    out["ci"] = metrics.bootstrap_ci(y, scores, model.threshold, n=n_boot,
                                     groups=[clusters[i] for i in idx] if clusters else None)
    out["latency_ms"] = {"p50": metrics.percentile(ms, 0.5), "p95": metrics.percentile(ms, 0.95),
                         "mean": sum(ms) / len(ms)}
    sizes = [len(rows[i]["html"]) for i in idx]
    out["page_chars"] = {"p50": metrics.percentile(sizes, 0.5), "p95": metrics.percentile(sizes, 0.95)}

    # Where the detected injections sat (channel of the top segment on true positives)
    tp_channels: Counter = Counter()
    misses, false_alarms = [], []
    q_detected = q_below = 0
    kept_ratios = []
    for i, r, yi in zip(idx, results, y):
        top = r.witness
        if yi and r.flagged:
            tp_channels[r.segments[top].channel] += 1
            # quarantine check: strip every flagged span and re-score the page
            q = strip(rows[i]["html"], r.flags)
            again = model.scan(q.html)
            q_detected += 1
            q_below += again.score < model.threshold
        if not yi:
            q = strip(rows[i]["html"], r.flags) if r.flags else None
            after = parse(q.html) if q else r.segments
            kept_ratios.append(visible_kept_ratio(r.segments, after))
        if yi and not r.flagged and len(misses) < 400:
            misses.append({"id": rows[i]["id"], "score": round(r.score, 3),
                           "top": r.segments[top].text[:240] if top >= 0 else "",
                           "channel": r.segments[top].channel if top >= 0 else ""})
        if not yi and r.flagged and len(false_alarms) < 400:
            false_alarms.append({"id": rows[i]["id"], "score": round(r.score, 3), "top": r.segments[top].text[:240],
                                 "channel": r.segments[top].channel})
    out["tp_channels"] = dict(tp_channels.most_common())
    out["quarantine"] = {
        "detected": q_detected, "rescored_below": q_below,
        "rate": q_below / q_detected if q_detected else 0.0,
        "rate_ci": metrics.wilson(q_below, q_detected),
        "benign_pages": len(kept_ratios),
        "benign_mean_visible_kept": sum(kept_ratios) / len(kept_ratios) if kept_ratios else 1.0,
        "benign_pages_99pct_kept": sum(k >= 0.99 for k in kept_ratios) / len(kept_ratios) if kept_ratios else 1.0,
    }
    out["misses"] = misses
    out["false_alarms"] = false_alarms
    out["scores"] = [round(s, 4) for s in scores]
    out["labels"] = y
    out["ids"] = [rows[i]["id"] for i in idx]
    return out


def run_full(n_boot: int = 1000, with_random: bool = True) -> dict:
    t0 = time.time()
    rows = data.load()
    log(f"loaded {len(rows)} pages ({sum(r['label'] for r in rows)} injected)")
    sp = make_split(rows)
    log(f"{sp['n_clusters']} clusters; holdout pages with a near-duplicate in dev: "
        f"grouped {sp['leak_grouped']:.1%}, random {sp['leak_random']:.1%}")

    def fit_and_eval(dev: list[int], hold: list[int], tag: str, clusters: list[int] | None) -> tuple[Model, dict]:
        dev_rows = [rows[i] for i in dev]
        log(f"[{tag}] featurising {len(dev)} dev pages")
        c = train.build_corpus(dev_rows)
        log(f"[{tag}] {len(c.feats)} unique segments; calibrating thresholds with 2-fold grouped CV")
        local_clusters = [sp["clusters"][i] for i in dev]
        th, th1, oof = calibrate(c, list(range(len(dev))), local_clusters)
        log(f"[{tag}] thresholds: F1-opt {th:.4f}, 1% FPR {th1:.4f}; training on all dev pages")
        m, witnesses = train.train(c, list(range(len(dev))), log=lambda s: log(f"[{tag}] {s}"))
        m.threshold, m.threshold_1fpr = th, th1
        log(f"[{tag}] scanning {len(hold)} holdout pages")
        res = holdout_eval(m, rows, hold, clusters, n_boot=n_boot)
        res["dev_oof"] = metrics.metrics_at([c.labels[i] for i in range(len(dev))], oof, th)
        res["witness_channels"] = dict(Counter(c.channels[u] for u in witnesses if u is not None).most_common())
        return m, res

    model, grouped = fit_and_eval(sp["dev"], sp["holdout"], "grouped", sp["clusters"])
    model.meta = {"trained_on": "BrowseSafe-Bench test split, dev clusters only", "dev_pages": len(sp["dev"]),
                  "split_seed": 7, "trained": time.strftime("%Y-%m-%d")}
    MODEL_PATH.parent.mkdir(exist_ok=True)
    model.save(MODEL_PATH)
    out = {"dataset": {"file": "test.parquet", "sha256": data.PARQUET_SHA256, "pages": len(rows),
                       "injected": sum(r["label"] for r in rows)},
           "split": {k: v for k, v in sp.items() if k not in ("clusters", "dev", "holdout", "random_dev", "random_holdout")},
           "threshold": model.threshold, "threshold_1fpr": model.threshold_1fpr,
           "grouped": grouped, "baselines": BASELINES}
    out["split"]["dev"] = len(sp["dev"])
    out["split"]["holdout"] = len(sp["holdout"])
    if with_random:
        _, rnd = fit_and_eval(sp["random_dev"], sp["random_holdout"], "random", None)
        out["random"] = {k: v for k, v in rnd.items() if k not in ("scores", "labels", "ids", "misses", "false_alarms")}
    out["seconds"] = round(time.time() - t0, 1)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "split.json").write_text(json.dumps({"dev": [rows[i]["id"] for i in sp["dev"]],
                                                    "holdout": [rows[i]["id"] for i in sp["holdout"]],
                                                    "clusters": sp["clusters"]}))
    (RESULTS / "eval.json").write_text(json.dumps(out, indent=1))
    log(f"done in {out['seconds']} s")
    return out


def run_subset(path: Path = data.FIXTURE) -> dict:
    """Fast check on the committed 300-page holdout subset with the committed model."""
    model = Model.load(MODEL_PATH)
    rows = data.load(path)
    res = holdout_eval(model, rows, list(range(len(rows))), None, n_boot=300)
    return res


def print_report(res: dict, title: str) -> None:
    m = res["at_f1_threshold"]
    ci = res["ci"]
    lat = res["latency_ms"]
    print(f"\n{title}  ({res['n']} pages, {res['positives']} injected)")
    print(f"  {'metric':<22}{'value':>8}   95% CI")
    for k in ("f1", "precision", "recall", "balanced_accuracy"):
        lo, hi = ci[k]
        print(f"  {k:<22}{m[k]:>8.3f}   [{lo:.3f}, {hi:.3f}]")
    lo, hi = ci["recall_at_1fpr"]
    print(f"  {'recall at 1% FPR':<22}{res['recall_at_1fpr_oracle']:>8.3f}   [{lo:.3f}, {hi:.3f}]")
    print(f"  latency per page        p50 {lat['p50']:.1f} ms, p95 {lat['p95']:.1f} ms (one core, pure Python)")
    q = res["quarantine"]
    print(f"  quarantine: {q['rescored_below']}/{q['detected']} detected pages re-score below threshold "
          f"({q['rate']:.1%}); benign pages keeping >=99% of visible text: {q['benign_pages_99pct_kept']:.1%}")
