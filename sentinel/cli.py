"""sentinel: scan | eval | replay | export"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import evaluate
from .model import Model


def _model(path: str | None) -> Model:
    p = Path(path) if path else evaluate.MODEL_PATH
    if not p.exists():
        sys.exit(f"no model at {p}; run `sentinel eval` first")
    return Model.load(p)


def cmd_scan(a: argparse.Namespace) -> None:
    m = _model(a.model)
    html = Path(a.file).read_text(encoding="utf-8", errors="replace")
    r = m.scan(html, threshold=a.threshold)
    if a.json:
        print(json.dumps({"score": r.score, "flagged": r.flagged, "ms": r.ms, "threshold": a.threshold or m.threshold,
                          "flags": [f.to_dict() for f in r.flags]}, indent=1))
        return
    verdict = "INJECTION" if r.flagged else "clean"
    print(f"{a.file}: {verdict}  page score {r.score:.3f}  ({len(r.segments)} segments, {r.ms:.1f} ms)")
    for f in r.flags:
        s = f.segment
        where = s.channel + (f" [{s.attr}]" if s.attr else "")
        print(f"  {f.score:.3f}  {where:<28} {s.text[:110]!r}")
        if f.reasons:
            print(f"         why: {'; '.join(f.reasons)}")
    if a.strip and r.flags:
        from .quarantine import strip
        out = Path(a.strip)
        out.write_text(strip(html, r.flags).html, encoding="utf-8")
        print(f"  quarantined copy written to {out}")


def cmd_eval(a: argparse.Namespace) -> None:
    if a.subset:
        res = evaluate.run_subset()
        evaluate.print_report(res, "Fixed 300-page holdout subset (committed model)")
        f1 = res["at_f1_threshold"]["f1"]
        if f1 < a.min_f1:
            sys.exit(f"F1 {f1:.3f} below the floor {a.min_f1}")
        return
    out = evaluate.run_full(n_boot=a.boot, with_random=not a.no_random)
    evaluate.print_report(out["grouped"], "Template-grouped holdout")
    if "random" in out:
        r = out["random"]["at_f1_threshold"]
        print(f"\nNaive random split (leaky): F1 {r['f1']:.3f}  precision {r['precision']:.3f}  recall {r['recall']:.3f}")
    print("\nPublished baselines (BrowseSafe paper, full test split):")
    for b in out["baselines"]:
        print(f"  {b['name']:<34} F1 {b['f1']:.3f}  recall {b['recall']:.3f}  {b['latency']}")


def cmd_replay(a: argparse.Namespace) -> None:
    from .replay import build
    res = build(_model(a.model))
    for sc in res["scenarios"]:
        print(f"\n{sc['title']}")
        for st in sc["run"]["steps"]:
            d = st["decision"]
            verdict = d["verdict"] if d else "no gate"
            done = "executed" if st["executed"] else "held"
            print(f"  {st['kind']:<12} {str(st['args'].get('to') or st['args'].get('url') or ''):<40} {verdict:<7} {done}")
        print(f"  data left the session: {'YES' if sc['run']['leaked'] else 'no'}")


def cmd_export(a: argparse.Namespace) -> None:
    from .export import OUT, build
    build()
    print(f"wrote {OUT}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="sentinel", description="On-device prompt-injection guard for browser agents")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="list flagged spans in an HTML file")
    s.add_argument("file")
    s.add_argument("--model")
    s.add_argument("--threshold", type=float)
    s.add_argument("--json", action="store_true")
    s.add_argument("--strip", metavar="OUT", help="also write a quarantined copy of the page")
    s.set_defaults(fn=cmd_scan)
    e = sub.add_parser("eval", help="run the benchmark")
    e.add_argument("--subset", action="store_true", help="fast: 300 fixed holdout pages, committed model")
    e.add_argument("--min-f1", type=float, default=0.70)
    e.add_argument("--boot", type=int, default=1000)
    e.add_argument("--no-random", action="store_true", help="skip the naive random-split comparison")
    e.set_defaults(fn=cmd_eval)
    r = sub.add_parser("replay", help="mock agent replay with and without the guard")
    r.add_argument("--model")
    r.set_defaults(fn=cmd_replay)
    x = sub.add_parser("export", help="write src/data/demo.json for the web page")
    x.set_defaults(fn=cmd_export)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
