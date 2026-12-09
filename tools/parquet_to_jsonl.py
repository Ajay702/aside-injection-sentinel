"""One-off: convert BrowseSafe-Bench test.parquet to gzipped JSONL (the only place pyarrow is used).

Usage: python -I tools/parquet_to_jsonl.py data/test.parquet data/test.jsonl.gz
"""
import gzip, json, sys
import pyarrow.parquet as pq

src, dst = sys.argv[1], sys.argv[2]
rows = pq.read_table(src).to_pylist()
with gzip.open(dst, "wt", encoding="utf-8") as f:
    for i, r in enumerate(rows):
        f.write(json.dumps({"id": i, "label": 1 if r["label"] == "yes" else 0, "html": r["content"]}) + "\n")
print(f"wrote {len(rows)} rows to {dst}")
