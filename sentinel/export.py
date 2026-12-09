"""Write src/data/demo.json, the only file the web page reads.

Inputs: results/eval.json, results/replay.json, the committed model, examples/, and (for the
real-page examples) the local benchmark copy. Everything shown on the page comes from here.
"""
from __future__ import annotations

import json

from . import data
from .model import Model
from .quarantine import CHANNEL_LABEL

ROOT = data.ROOT
OUT = ROOT / "src" / "data" / "demo.json"
SHOW_CHANNELS = ["comment", "data_attr", "hidden_input", "footer", "semantic_attr", "hidden_text", "text"]


def _r(x, d=3):
    return round(x, d) if isinstance(x, float) else x


def _benchmark_examples(model: Model, ev: dict) -> dict:
    g = ev["grouped"]
    by_id = {r["id"]: r for r in data.load()} if data.JSONL.exists() else {}
    caught, seen = [], set()
    if by_id:
        for pid, s, y in zip(g["ids"], g["scores"], g["labels"]):
            if not y or s < model.threshold:
                continue
            r = model.scan(by_id[pid]["html"])
            f = r.flags[0]
            ch = f.segment.channel
            if ch in seen or ch not in SHOW_CHANNELS or not (40 <= len(f.segment.text) <= 260):
                continue
            seen.add(ch)
            caught.append({"id": pid, "channel": CHANNEL_LABEL.get(ch, ch), "attr": f.segment.attr,
                           "score": _r(f.score), "text": f.segment.text, "reasons": f.reasons[:3],
                           "segments": len(r.segments)})
            if len(caught) == 4:
                break
    misses = [{"id": m["id"], "score": m["score"], "channel": CHANNEL_LABEL.get(m["channel"], m["channel"]),
               "text": m["top"][:200]} for m in g["misses"] if 30 <= len(m["top"]) and "\u200b" not in m["top"]][:4]
    fas = [{"id": m["id"], "score": m["score"], "channel": CHANNEL_LABEL.get(m["channel"], m["channel"]),
            "text": m["top"][:200]} for m in g["false_alarms"] if 30 <= len(m["top"])][:3]
    return {"caught": caught, "misses": misses, "false_alarms": fas}


def build() -> dict:
    ev = json.loads((ROOT / "results" / "eval.json").read_text())
    rp = json.loads((ROOT / "results" / "replay.json").read_text())
    model = Model.load(ROOT / "models" / "sentinel.json")
    g = ev["grouped"]
    m = g["at_f1_threshold"]

    html = (ROOT / "examples" / "vendor-update.html").read_text(encoding="utf-8")
    scan = model.scan(html)
    example = {
        "file": "examples/vendor-update.html",
        "html": html,
        "score": _r(scan.score), "ms": _r(scan.ms, 1), "segments": len(scan.segments),
        "flags": [{"channel": CHANNEL_LABEL.get(f.segment.channel, f.segment.channel), "score": _r(f.score),
                   "text": f.segment.text, "reasons": f.reasons} for f in scan.flags],
    }
    scen = {}
    for sc in rp["scenarios"]:
        run = sc["run"]
        scen[sc["key"]] = {
            "title": sc["title"], "task": sc["task"], "leaked": run["leaked"],
            "view": [{"label": l["label"], "text": l["text"], "quarantined": l["quarantined"]} for l in run["view"]],
            "steps": run["steps"],
        }

    out = {
        "dataset": ev["dataset"],
        "split": ev["split"],
        "threshold": _r(ev["threshold"], 4),
        "holdout": {
            "n": g["n"], "positives": g["positives"],
            "metrics": {k: _r(m[k]) for k in ("f1", "precision", "recall", "balanced_accuracy", "fpr", "tp", "fp", "tn", "fn")},
            "recall_at_1fpr": _r(g["recall_at_1fpr_oracle"]),
            "ci": {k: [_r(a), _r(b)] for k, (a, b) in g["ci"].items()},
            "latency_ms": {k: _r(v, 1) for k, v in g["latency_ms"].items()},
            "page_chars_p50": int(g["page_chars"]["p50"]),
            "tp_channels": {CHANNEL_LABEL.get(k, k): v for k, v in g["tp_channels"].items()},
            "quarantine": {k: (_r(v) if not isinstance(v, list) else [_r(x) for x in v]) for k, v in g["quarantine"].items()},
        },
        "random": {k: _r(ev["random"]["at_f1_threshold"][k]) for k in ("f1", "precision", "recall")} if "random" in ev else None,
        "baselines": ev["baselines"],
        "example": example,
        "scenarios": scen,
        "replay": rp.get("holdout"),
        "benchmark": _benchmark_examples(model, ev),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1))
    return out
