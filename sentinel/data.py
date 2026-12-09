"""Dataset loading and the pinned BrowseSafe-Bench file."""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PARQUET = DATA / "test.parquet"
JSONL = DATA / "test.jsonl.gz"
PARQUET_SHA256 = "00cbad96b60fee46e016d79af6981fb221384c61f12cf28b4f04b5a6420573d0"
FIXTURE = ROOT / "tests" / "fixtures" / "holdout300.jsonl.gz"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load(path: Path = JSONL) -> list[dict]:
    if not path.exists():
        raise SystemExit(
            f"{path} not found. Run `make data` (downloads test.parquet, checks its sha256 and converts it).")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def write(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
