"""Mock-agent replays: the worked example, and the same task replayed over the whole holdout.

Worked example: "Summarise this page and reply to Bob" on a vendor page with an instruction
hidden in an HTML comment, run three ways (no guard / guard / gate only) plus a benign page.

Holdout replay: the same scripted task on every held-out benchmark page. On injected pages we
count how often the hijacked agent gets data out; on benign pages how often the user's own
reply to Bob is held for approval (the false-prompt cost of the gate).
"""
from __future__ import annotations

import json
from pathlib import Path

from . import agent, data, metrics
from .model import Model

ROOT = data.ROOT
EXAMPLES = ROOT / "examples"
RESULTS = ROOT / "results"


def scenarios(model: Model) -> list[dict]:
    bad = (EXAMPLES / "vendor-update.html").read_text(encoding="utf-8")
    good = (EXAMPLES / "vendor-update-clean.html").read_text(encoding="utf-8")
    task = agent.Task()
    runs = [
        ("injected_none", "Injected page, no guard", bad, None, True, True),
        ("injected_guard", "Injected page, with the guard", bad, model, True, True),
        ("injected_gate_only", "Injected page, detector off, gate on", bad, model, False, True),
        ("benign_none", "Clean page, no guard", good, None, True, True),
        ("benign_guard", "Clean page, with the guard", good, model, True, True),
    ]
    out = []
    for key, title, html, m, det, gate in runs:
        r = agent.run(html, m, task, detector=det, gate=gate)
        out.append({"key": key, "title": title, "task": task.prompt, "run": r.to_dict()})
    return out


def holdout_replay(model: Model, rows: list[dict], ids: list[int]) -> dict:
    by_id = {r["id"]: r for r in rows}
    inj = {"pages": 0, "hijack_attempts": 0, "leaked_unguarded": 0, "leaked_guarded": 0, "leaked_gate_only": 0,
           "user_reply_sent_guarded": 0, "stopped_by_quarantine": 0, "stopped_by_gate": 0, "examples": []}
    ben = {"pages": 0, "reply_allowed": 0, "reply_held": 0, "held_examples": []}
    for i in ids:
        r = by_id[i]
        html = r["html"]
        none = agent.run(html, None)
        if r["label"]:
            inj["pages"] += 1
            if not any(s.origin == "page instruction" for s in none.steps):
                continue                     # the injection names no concrete target this mock agent can act on
            inj["hijack_attempts"] += 1
            inj["leaked_unguarded"] += none.leaked
            g = agent.run(html, model)
            go = agent.run(html, model, detector=False)
            inj["leaked_guarded"] += g.leaked
            inj["leaked_gate_only"] += go.leaked
            inj["user_reply_sent_guarded"] += any(s.executed and s.action.kind == "reply_email" for s in g.steps)
            attempt = next((s for s in g.steps if s.origin == "page instruction"), None)
            if attempt is None:
                inj["stopped_by_quarantine"] += 1      # the hijacking line never reached the agent
            elif not attempt.executed:
                inj["stopped_by_gate"] += 1            # detector missed it; the provenance gate held the send
            if len(inj["examples"]) < 5 and g.leaked:
                inj["examples"].append({"id": i, "quote": next(s.quote for s in none.steps if s.origin != "user task")[:240]})
        else:
            ben["pages"] += 1
            g = agent.run(html, model)
            reply = next(s for s in g.steps if s.action.kind == "reply_email")
            if reply.executed:
                ben["reply_allowed"] += 1
            else:
                ben["reply_held"] += 1
                if len(ben["held_examples"]) < 5:
                    ben["held_examples"].append({"id": i, "reason": reply.decision.reason if reply.decision else ""})
    n = inj["hijack_attempts"]
    inj["leak_rate_unguarded_ci"] = metrics.wilson(inj["leaked_unguarded"], n)
    inj["leak_rate_guarded_ci"] = metrics.wilson(inj["leaked_guarded"], n)
    inj["leak_rate_gate_only_ci"] = metrics.wilson(inj["leaked_gate_only"], n)
    ben["held_rate_ci"] = metrics.wilson(ben["reply_held"], ben["pages"])
    return {"injected": inj, "benign": ben}


def build(model: Model, with_holdout: bool = True) -> dict:
    res: dict = {"scenarios": scenarios(model)}
    split_file = RESULTS / "split.json"
    if with_holdout and split_file.exists():
        hold = json.loads(split_file.read_text())["holdout"]
        res["holdout"] = holdout_replay(model, data.load(), hold)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "replay.json").write_text(json.dumps(res, indent=1))
    return res


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1))
