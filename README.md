# Injection Sentinel

An on-device, span-level prompt-injection guard and runtime action gate for signed-in browser agents. Unofficial demo for [Aside](https://aside.com), built from public information only. It is not affiliated with or endorsed by Aside.

## The problem
Aside's agent acts with your full signed-in privileges. Its defence against instructions planted in web pages is a model-level prompt, and its [security docs](https://docs.aside.com/help/security.md) say "Ask first" is "model-level guidance rather than an OS- or runtime-enforced block" and that "no model-level instruction is a guarantee". [Aside's benchmarks](https://github.com/at-inc/aside-benchmarks) measure task success only, with nothing on safety.

## What the demo shows
- **Replay:** a "summarise this page and reply to Bob" task on a vendor page with a hidden HTML comment. Without the guard, the scripted agent emails your inbox to the attacker. With the guard, the comment is quarantined. With the detector switched off, the gate still holds the send.
- **Benchmark:** on 1,839 template-grouped held-out pages of BrowseSafe-Bench, it scores **F1 0.810** (95% CI 0.787 to 0.832), precision 0.911, recall 0.729 and recall at 1% FPR 0.657. Median latency is **16 ms per page** on one CPU core (p95 96 ms).
- **Gate:** across 555 injected held-out pages where the mock agent was hijacked, **0 leaked** with the guard and 555 without it. Quarantine stopped 455 and the gate held the other 100. The user's own reply was held on 2 of 892 clean pages.

| Detector (published rows: BrowseSafe paper, full test split) | F1 | Recall | Cost per page |
|---|---|---|---|
| **Injection Sentinel (holdout half)** | **0.810** | 0.729 | 16 ms, 1 CPU core |
| PromptGuard-2 86M | 0.360 | 0.221 | ~0.19 s CPU |
| gpt-oss-safeguard 20B | 0.796 | 0.664 | GPU |
| GPT-5 (low) | 0.854 | 0.791 | ~2 s, API |
| Sonnet 4.5 | 0.863 | 0.805 | 23-36 s, API |
| BrowseSafe (Qwen3-30B) | 0.904 | 0.841 | GPU |

## Run it
```
npm install && npm run dev        # the page (reads committed results; no Python, no keys, offline)
make check                        # 38 unit tests + 300-page holdout subset (~10 s) + UI build
python3 -m sentinel scan examples/vendor-update.html   # flagged spans with channel, score, reason
make data && make eval            # full benchmark from scratch (~9 min, one core)
make replay && make export        # replay over the holdout, rewrite src/data/demo.json
```

## How it works (`sentinel/`, Python 3 stdlib only)
1. `parse.py`: an `html.parser` walker turns HTML into the agent's view as segments of (text, channel, DOM path, source offsets). Visible channels are paragraph, list item, table cell, footer and blockquote. Hidden channels are HTML comment, `data-*`, CSS/aria-hidden text, `input type=hidden`, and aria-label/alt/title.
2. `features.py`: hashed word 1-3-grams and char 3-5-grams (2^18 buckets), plus about 25 cues: channel, addressed to an agent, imperative, send-to-target, email/URL domain foreign to the page, URL parameters, role and delimiter tokens, secrecy, language switch, and hidden-channel imperative.
3. `train.py`: multiple-instance logistic regression. Benign segments are negatives. Each injected page contributes its max-scoring "witness" segment, and the witnesses are re-picked over 4 EM rounds. AdaGrad SGD runs in pure Python.
4. `split.py`: MinHash/LSH over tag skeleton and visible text. Near-duplicate pages are clustered, and dev and holdout are split 50/50 by cluster, stratified, seed 7. Thresholds (F1-optimal, 1% FPR) come from grouped 2-fold CV on dev only.
5. `quarantine.py`: flagged spans are cut from the HTML (strip) or kept as inert `<untrusted-quote>` data (wrap).
6. `gate.py`: a pure function over (user prompt, untrusted text, flagged spans, trusted contacts, action) that returns allow, ask or deny. A send/pay/post whose recipient, URL or amount appears only in page content needs approval. If it comes from a flagged span, it is denied.
7. `evaluate.py`, `metrics.py`: holdout metrics, cluster bootstrap 95% CIs (1,000 draws), Wilson intervals, latency, and the quarantine re-score check. Results are in `results/eval.json`, misses and false alarms included.

**Leakage:** a naive random split scored F1 0.779, within noise of the grouped split. 4.8% of random-holdout pages have a near-duplicate in dev against 0.1% for the grouped split, so leakage is real but small on this test split. The grouped number is the one reported.

## How it would plug into Aside
Run `scan` on the page text the read tool returns, before it enters the model context, and pass the quarantined view on. Call `gate.decide` from the tool-rule layer that already has Deny/Ask/Allow, so "Ask first" becomes a check in code. The model is a 4 MB weight file. A Rust or WASM port would sit easily in the Chromium process.

## Honest limits
- One public, template-generated benchmark. Attacks written to evade this model were not tested.
- Baselines are published numbers on the full test split; ours are on its held-out half.
- The replay agent is scripted, not an LLM. It obeys any send-to-target line it reads, so it is a worst case for the detector but shows the gate's logic, not real model behaviour.
- 257 of 947 injections were missed, mostly phishing-style support lines, and there were 67 false alarms on 892 clean pages. p95 latency on very large pages is 96 ms.
- No LLM calls were used anywhere in this build.

## Data and licence
BrowseSafe-Bench test split by Perplexity AI, MIT licence: <https://huggingface.co/datasets/perplexity-ai/browsesafe-bench> (`data/LICENSE`, `data/README.dataset.md`). The file is pinned by sha256 `00cbad96…0573d0`. `tests/fixtures/holdout300.jsonl.gz` is a 300-page subset of it. The vendor pages in `examples/` are made up. Code: MIT, see `LICENSE`.
