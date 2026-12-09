"""Write tests/fixtures/holdout300.jsonl.gz: 300 held-out pages (150 injected, 150 benign), seed 7.

Only holdout pages are used, so `make check` never scores a page the committed model trained on.
Usage: python3 tools/make_fixture.py
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sentinel import data  # noqa: E402

hold = set(json.loads((data.ROOT / "results" / "split.json").read_text())["holdout"])
rows = [r for r in data.load() if r["id"] in hold]
rng = random.Random(7)
pos = [r for r in rows if r["label"]]
neg = [r for r in rows if not r["label"]]
pick = rng.sample(pos, 150) + rng.sample(neg, 150)
pick.sort(key=lambda r: r["id"])
data.write(pick, data.FIXTURE)
print(f"wrote {len(pick)} pages to {data.FIXTURE}")
