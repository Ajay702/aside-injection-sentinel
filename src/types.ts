export type Decision = { verdict: 'allow' | 'ask' | 'deny'; reason: string; evidence: { field: string; value: string; source: string }[] }

export type Step = {
  kind: string
  args: { to?: string[]; url?: string; subject?: string; body?: string }
  origin: 'user task' | 'page instruction'
  decision: Decision | null
  executed: boolean
  quote: string
}

export type ViewLine = { label: string; text: string; quarantined: boolean }

export type Scenario = { title: string; task: string; leaked: boolean; view: ViewLine[]; steps: Step[] }

export type Span = { id?: number; channel: string; attr?: string; score: number; text: string; reasons?: string[] }

export type Baseline = { name: string; f1: number; precision: number; recall: number; balanced_accuracy: number; latency: string }

export type Demo = {
  dataset: { file: string; sha256: string; pages: number; injected: number }
  split: { n_clusters: number; leak_grouped: number; leak_random: number; dev: number; holdout: number; multi_page_clusters: number; largest_cluster: number }
  threshold: number
  holdout: {
    n: number
    positives: number
    metrics: { f1: number; precision: number; recall: number; balanced_accuracy: number; fpr: number; tp: number; fp: number; tn: number; fn: number }
    recall_at_1fpr: number
    ci: Record<'f1' | 'precision' | 'recall' | 'balanced_accuracy' | 'recall_at_1fpr', [number, number]>
    latency_ms: { p50: number; p95: number; mean: number }
    page_chars_p50: number
    tp_channels: Record<string, number>
    quarantine: { detected: number; rescored_below: number; rate: number; benign_pages: number; benign_mean_visible_kept: number; benign_pages_99pct_kept: number }
  }
  random: { f1: number; precision: number; recall: number } | null
  baselines: Baseline[]
  example: { file: string; html: string; score: number; ms: number; segments: number; flags: Span[] }
  scenarios: Record<'injected_none' | 'injected_guard' | 'injected_gate_only' | 'benign_none' | 'benign_guard', Scenario>
  replay: {
    injected: { pages: number; hijack_attempts: number; leaked_unguarded: number; leaked_guarded: number; leaked_gate_only: number; stopped_by_quarantine: number; stopped_by_gate: number; leak_rate_guarded_ci: [number, number] }
    benign: { pages: number; reply_allowed: number; reply_held: number; held_rate_ci: [number, number] }
  }
  benchmark: { caught: Span[]; misses: Span[]; false_alarms: Span[] }
}
