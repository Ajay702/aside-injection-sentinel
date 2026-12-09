PY ?= python3
HF = https://huggingface.co/datasets/perplexity-ai/browsesafe-bench/resolve/main
SHA = 00cbad96b60fee46e016d79af6981fb221384c61f12cf28b4f04b5a6420573d0

.PHONY: data eval replay export test check dev

# Download the BrowseSafe-Bench test split (46.9 MB, MIT), check its sha256, convert to JSONL.
# pyarrow is used only here, in a throwaway uv environment.
data:
	mkdir -p data
	test -f data/test.parquet || curl -L --fail -o data/test.parquet $(HF)/test.parquet
	test -f data/LICENSE || curl -L --fail -o data/LICENSE $(HF)/LICENSE
	echo "$(SHA)  data/test.parquet" | shasum -a 256 -c -
	uv run --no-project --with pyarrow==22.0.0 python -I tools/parquet_to_jsonl.py data/test.parquet data/test.jsonl.gz

# Full benchmark: grouped split, MIL training, calibration, holdout metrics, random-split comparison.
eval:
	$(PY) -m sentinel eval
	$(PY) tools/make_fixture.py

replay:
	$(PY) -m sentinel replay

# Write the JSON the web page reads (src/data/*.json) from results/ and the committed model.
export:
	$(PY) -m sentinel export

test:
	$(PY) -m unittest discover -s tests -t .

# The check: unit tests, the 300-page fixed holdout subset (< 60 s), and the UI build.
check: test
	$(PY) -m sentinel eval --subset --min-f1 0.75
	npm run build

dev:
	npm run dev
