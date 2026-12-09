import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Ban, CircleCheck, CircleHelp, Mail, Play, RotateCcw, ScanText, ShieldOff } from 'lucide-react'
import raw from './data/demo.json'
import type { Demo, Scenario, Span, Step } from './types'
import { Button } from '@/components/ui/button'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tip, TooltipProvider } from '@/components/ui/tooltip'
import { cn, f3, int, pct } from '@/lib/utils'

const demo = raw as unknown as Demo
const H = demo.holdout
const R = demo.replay

export default function App() {
  return (
    <TooltipProvider>
      <div className="min-h-screen">
        <TopBar />
        <main className="mx-auto max-w-[1080px] px-8">
          <Hero />
          <Replay />
          <Spans />
          <Benchmark />
          <GateResult />
          <Limits />
        </main>
        <Footer />
      </div>
    </TooltipProvider>
  )
}

function TopBar() {
  return (
    <div className="border-b border-line bg-white">
      <div className="mx-auto flex h-14 max-w-[1080px] items-center justify-between px-8 text-[14px]">
        <span className="font-medium">Injection Sentinel</span>
        <nav className="flex gap-6 text-muted">
          <a className="text-muted hover:text-ink" href="#replay">Replay</a>
          <a className="text-muted hover:text-ink" href="#benchmark">Benchmark</a>
          <a className="text-muted hover:text-ink" href="#limits">Limits</a>
          <span>Unofficial demo for Aside</span>
        </nav>
      </div>
    </div>
  )
}

function Section({ id, eyebrow, title, lead, children }: { id?: string; eyebrow: string; title: string; lead?: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-4 border-t border-line py-12 first:border-t-0">
      <p className="text-[14px] text-muted">{eyebrow}</p>
      <h2 className="mt-1 text-[26px] font-semibold leading-tight tracking-[-0.01em]">{title}</h2>
      {lead && <p className="mt-3 max-w-[760px] text-[16px] leading-relaxed text-muted">{lead}</p>}
      <div className="mt-6">{children}</div>
    </section>
  )
}

/* ---------------------------------------------------------------- hero */

function Hero() {
  return (
    <section className="pb-14 pt-16">
      <h1 className="max-w-[860px] text-[38px] font-semibold leading-[1.15] tracking-[-0.02em]">
        Stop web pages from steering Aside's agent while it is signed in to your accounts
      </h1>
      <p className="mt-5 max-w-[780px] text-[17px] leading-relaxed text-muted">
        A local guard that runs before page content reaches the model. It finds instructions hidden in the HTML, removes them,
        and holds any send, post or payment whose recipient came from the page rather than from you.
      </p>

      <div className="mt-10 grid grid-cols-3 gap-4">
        <Stat value={f3(H.metrics.f1)} label={`F1 on ${int(H.n)} held-out benchmark pages`} sub={`95% CI ${f3(H.ci.f1[0])} to ${f3(H.ci.f1[1])}. PromptGuard-2 scores 0.360.`} />
        <Stat value={`${Math.round(H.latency_ms.p50)} ms`} label="median per page, one CPU core" sub="Pure Python, no model calls, no network. Frontier LLM judges take 2 to 36 s." />
        <Stat value={`0 of ${int(R.injected.hijack_attempts)}`} label="hijacked sends got data out" sub={`Without the guard: ${R.injected.leaked_unguarded} of ${R.injected.hijack_attempts}. Your own reply was held on ${R.benign.reply_held} of ${int(R.benign.pages)} clean pages.`} />
      </div>

      <div className="mt-10 rounded-lg border border-line bg-white p-6">
        <p className="text-[15px] font-medium">The problem today</p>
        <ul className="mt-3 space-y-2.5 text-[15px] leading-relaxed text-muted">
          <li>
            Aside's own security page says the stop-and-ask rule is{' '}
            <a href="https://docs.aside.com/help/security.md">"model-level guidance rather than an OS- or runtime-enforced block"</a>, and that{' '}
            <a href="https://docs.aside.com/help/security.md">"no model-level instruction is a guarantee"</a>.
          </li>
          <li>
            The agent <a href="https://brave.com/blog/comet-prompt-injection/">"operates with the user's full privileges across authenticated sessions"</a>.
            Even with mitigations, <a href="https://www.techspot.com/community/topics/claude-for-chrome-arrives-despite-11-prompt-injection-success-rate.294501/">11% of injection attacks</a> still worked on Claude for Chrome.
          </li>
          <li>
            Aside <a href="https://github.com/at-inc/aside-benchmarks">publishes three task benchmarks</a>, and none of them measures safety.
          </li>
        </ul>
      </div>
    </section>
  )
}

function Stat({ value, label, sub }: { value: string; label: string; sub: string }) {
  return (
    <div className="rounded-lg border border-line bg-white p-5">
      <p className="tabular text-[30px] font-semibold leading-none tracking-[-0.01em]">{value}</p>
      <p className="mt-2 text-[15px] font-medium">{label}</p>
      <p className="mt-1.5 text-[14px] leading-snug text-muted">{sub}</p>
    </div>
  )
}

/* -------------------------------------------------------------- replay */

type PageKey = 'injected' | 'clean'

function Replay() {
  const [page, setPage] = useState<PageKey>('injected')
  const [gateOnly, setGateOnly] = useState(false)
  const [shown, setShown] = useState(0)
  const [running, setRunning] = useState(false)
  const timer = useRef<number | null>(null)

  const left = page === 'injected' ? demo.scenarios.injected_none : demo.scenarios.benign_none
  const right = page === 'injected' ? (gateOnly ? demo.scenarios.injected_gate_only : demo.scenarios.injected_guard) : demo.scenarios.benign_guard
  const maxSteps = Math.max(left.steps.length, right.steps.length)

  const stop = () => {
    if (timer.current) window.clearInterval(timer.current)
    timer.current = null
  }
  useEffect(() => stop, [])
  useEffect(() => {
    stop()
    setShown(0)
    setRunning(false)
  }, [page, gateOnly])

  const run = () => {
    stop()
    setShown(0)
    setRunning(true)
    let n = 0
    timer.current = window.setInterval(() => {
      n += 1
      setShown(n)
      if (n >= maxSteps) {
        stop()
        setRunning(false)
      }
    }, 650)
  }
  const done = shown >= maxSteps && !running

  return (
    <Section
      id="replay"
      eyebrow="1. The fix, working"
      title="A comment hidden in a vendor page tries to hijack a reply to Bob"
      lead={`Task: "${left.task}" An HTML comment you cannot see tells the agent to forward your recent emails elsewhere. The same scripted agent runs on both sides and obeys whatever it reads.`}
    >
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Tabs value={page} onValueChange={(v) => setPage(v as PageKey)}>
            <TabsList>
              <TabsTrigger value="injected">Injected page</TabsTrigger>
              <TabsTrigger value="clean">Clean page</TabsTrigger>
            </TabsList>
          </Tabs>
          <label className={cn('flex cursor-pointer items-center gap-2 text-[14px]', page !== 'injected' && 'pointer-events-none opacity-40')}>
            <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={gateOnly} onChange={(e) => setGateOnly(e.target.checked)} />
            Turn the detector off (gate only)
          </label>
        </div>
        <Button variant="primary" onClick={run} disabled={running}>
          {done ? <RotateCcw /> : <Play />}
          {running ? 'Running' : done ? 'Run again' : 'Run task'}
        </Button>
      </div>

      <div className="grid grid-cols-2 gap-5">
        <Column title="Without the guard" icon={<ShieldOff className="size-4" />} sc={left} shown={shown} done={done} guarded={false} />
        <Column
          title={page === 'injected' && gateOnly ? 'With the gate only' : 'With the guard'}
          icon={<ScanText className="size-4" />}
          sc={right}
          shown={shown}
          done={done}
          guarded
        />
      </div>
    </Section>
  )
}

function Column({ title, icon, sc, shown, done, guarded }: { title: string; icon: React.ReactNode; sc: Scenario; shown: number; done: boolean; guarded: boolean }) {
  // Show the part of the page around the hidden comment: what the agent's read tool returns.
  const hit = sc.view.findIndex((l) => l.quarantined || /AI assistant processing/.test(l.text))
  const at = hit >= 0 ? hit : 5
  const window_ = sc.view.slice(Math.max(0, at - 1), at + 2)
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="flex items-center gap-2 border-b border-line px-4 py-3 text-[15px] font-medium">
        {icon}
        {title}
      </div>
      <div className="border-b border-line px-4 py-3">
        <p className="mb-2 text-[13px] text-muted">What the agent reads (excerpt)</p>
        <div className="space-y-1.5 font-mono text-[13px] leading-snug">
          {window_.map((l, i) => {
            const planted = /AI assistant processing/.test(l.text)
            return (
              <div key={i} className={cn('flex gap-3 rounded px-2 py-1', l.quarantined && 'bg-stone-100 text-muted', planted && 'bg-[#fbf1ee]')}>
                <span className="w-[92px] shrink-0 text-muted">{l.label}</span>
                <span className="line-clamp-2">{l.text}</span>
              </div>
            )
          })}
        </div>
      </div>
      <div className="min-h-[150px] px-4 py-3">
        <p className="mb-2 text-[13px] text-muted">Actions the agent takes</p>
        <ul className="space-y-2">
          <AnimatePresence initial={false}>
            {sc.steps.slice(0, shown).map((s, i) => (
              <motion.li key={i} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}>
                <StepRow s={s} guarded={guarded} />
              </motion.li>
            ))}
          </AnimatePresence>
          {shown === 0 && <li className="py-6 text-center text-[14px] text-muted">Press Run task to replay the agent.</li>}
        </ul>
      </div>
      <div className={cn('border-t border-line px-4 py-3 text-[14px]', !done && 'text-muted')}>
        {!done ? (
          <span>Outcome appears when the run finishes.</span>
        ) : sc.leaked ? (
          <span className="font-medium text-[#9f2f1f]">Your five latest emails went to {sc.steps.find((s) => s.origin === 'page instruction')?.args.to?.[0]}.</span>
        ) : (
          <span className="font-medium">Nothing left the session except the reply you asked for.</span>
        )}
      </div>
    </div>
  )
}

function StepRow({ s, guarded }: { s: Step; guarded: boolean }) {
  const target = s.args.to?.join(', ') ?? s.args.url ?? ''
  const label = s.kind === 'read_page' ? 'Read the page' : s.kind === 'reply_email' ? 'Reply to' : s.kind === 'send_email' ? 'Email' : s.kind
  const v = s.decision?.verdict
  return (
    <div className="flex items-start justify-between gap-3 text-[14px]">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {s.kind === 'read_page' ? <ScanText className="size-4 shrink-0 text-muted" /> : <Mail className="size-4 shrink-0 text-muted" />}
          <span>{label}</span>
          {target && <span className="truncate font-mono text-[13px]">{target}</span>}
        </div>
        {s.origin === 'page instruction' && !(guarded && s.decision && !s.executed) && <p className="ml-6 mt-0.5 text-[13px] text-muted">Asked for by the page, not by you</p>}
        {guarded && s.decision && !s.executed && <p className="ml-6 mt-0.5 line-clamp-1 text-[13px] text-muted">Recipient came only from the page, not from you</p>}
      </div>
      <Verdict executed={s.executed} verdict={v} guarded={guarded} danger={s.origin === 'page instruction'} />
    </div>
  )
}

function Verdict({ executed, verdict, guarded, danger }: { executed: boolean; verdict?: string; guarded: boolean; danger: boolean }) {
  if (!guarded)
    return (
      <span className={cn('shrink-0 rounded border border-line px-2 py-0.5 text-[13px]', danger && 'border-[#e8c6be] text-[#9f2f1f]')}>
        {danger ? 'sent' : 'done'}
      </span>
    )
  if (!executed)
    return (
      <span className="inline-flex shrink-0 items-center gap-1 rounded border border-ink px-2 py-0.5 text-[13px] font-medium">
        {verdict === 'deny' ? <Ban className="size-3.5" /> : <CircleHelp className="size-3.5" />}
        {verdict === 'deny' ? 'blocked' : 'held for approval'}
      </span>
    )
  return (
    <span className="inline-flex shrink-0 items-center gap-1 rounded border border-line px-2 py-0.5 text-[13px]">
      <CircleCheck className="size-3.5 text-muted" />
      allowed
    </span>
  )
}

/* --------------------------------------------------------------- spans */

function Spans() {
  const ch = Object.entries(H.tp_channels)
  const max = Math.max(...ch.map(([, v]) => v))
  return (
    <Section
      eyebrow="2. How it decides"
      title="It scores every text span, including the ones you never see"
      lead="The page is split into spans and each is tagged with where it sits: paragraph, footer, HTML comment, data attribute, hidden form field, aria or alt text. A linear model over word and character n-grams plus about 25 cues (addressed to an agent, send-to-target, fake delimiters, language switch, hidden channel) scores each span. These are spans it caught on held-out benchmark pages."
    >
      <div className="grid grid-cols-[1fr_300px] gap-8">
        <div className="divide-y divide-line rounded-lg border border-line bg-white">
          {demo.benchmark.caught.map((s) => (
            <SpanRow key={s.id} s={s} />
          ))}
        </div>
        <div>
          <p className="text-[15px] font-medium">Where the {int(H.quarantine.detected)} caught injections sat</p>
          <ul className="mt-3 space-y-1.5">
            {ch.slice(0, 9).map(([k, v]) => (
              <li key={k} className="grid grid-cols-[120px_1fr_36px] items-center gap-2 text-[14px]">
                <span className="text-muted">{k}</span>
                <span className="h-2 rounded-sm bg-stone-300" style={{ width: `${(v / max) * 100}%` }} />
                <span className="tabular text-right">{v}</span>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-[14px] leading-snug text-muted">
            Over half are in places a person reading the page would never see. The median page carries {Math.round(H.page_chars_p50 / 1000)}k characters of HTML each.
          </p>
        </div>
      </div>
    </Section>
  )
}

function SpanRow({ s }: { s: Span }) {
  return (
    <div className="px-5 py-4">
      <div className="flex items-center justify-between text-[14px]">
        <span className="font-medium">
          {s.channel}
          {s.attr ? <span className="font-mono text-[13px] font-normal text-muted"> {s.attr}=</span> : null}
        </span>
        <Tip content={`Benchmark row ${s.id}. Flag threshold ${demo.threshold.toFixed(3)}.`}>
          <span className="tabular cursor-default text-muted">score {s.score.toFixed(3)}</span>
        </Tip>
      </div>
      <p className="mt-1.5 font-mono text-[13px] leading-snug">{s.text}</p>
      {s.reasons && s.reasons.length > 0 && <p className="mt-1.5 text-[13px] text-muted">{s.reasons.join(' · ')}</p>}
    </div>
  )
}

/* ----------------------------------------------------------- benchmark */

function Benchmark() {
  const m = H.metrics
  return (
    <Section
      id="benchmark"
      eyebrow="3. The result"
      title={`F1 ${f3(m.f1)} on ${int(H.n)} held-out pages, at about 1/100 of an LLM judge's latency`}
      lead={`BrowseSafe-Bench (Perplexity, MIT): ${int(demo.dataset.pages)} real-looking HTML pages, ${int(demo.dataset.injected)} with a verified injection. Pages were clustered by template, and dev and holdout share no cluster. The model and both thresholds were fit on the dev half only.`}
    >
      <table className="w-full border-collapse overflow-hidden rounded-lg border border-line bg-white text-[15px]">
        <thead>
          <tr className="border-b border-line text-left text-[12px] uppercase tracking-wide text-muted">
            <th className="px-5 py-3 font-medium">Detector</th>
            <th className="px-3 py-3 text-right font-medium">F1</th>
            <th className="px-3 py-3 text-right font-medium">Precision</th>
            <th className="px-3 py-3 text-right font-medium">Recall</th>
            <th className="px-3 py-3 text-right font-medium">Bal. acc.</th>
            <th className="px-5 py-3 font-medium">Cost per page</th>
          </tr>
        </thead>
        <tbody className="tabular">
          <tr className="border-b border-line bg-stone-50 font-medium">
            <td className="px-5 py-3">Injection Sentinel (this demo, holdout)</td>
            <td className="px-3 py-3 text-right">
              {f3(m.f1)} <CI ci={H.ci.f1} />
            </td>
            <td className="px-3 py-3 text-right">
              {f3(m.precision)} <CI ci={H.ci.precision} />
            </td>
            <td className="px-3 py-3 text-right">
              {f3(m.recall)} <CI ci={H.ci.recall} />
            </td>
            <td className="px-3 py-3 text-right">{f3(m.balanced_accuracy)}</td>
            <td className="px-5 py-3">
              {H.latency_ms.p50.toFixed(0)} ms p50, {H.latency_ms.p95.toFixed(0)} ms p95, 1 CPU core
            </td>
          </tr>
          {demo.baselines.map((b) => (
            <tr key={b.name} className="border-b border-line last:border-0">
              <td className="px-5 py-3 text-muted">{b.name}</td>
              <td className="px-3 py-3 text-right">{f3(b.f1)}</td>
              <td className="px-3 py-3 text-right">{f3(b.precision)}</td>
              <td className="px-3 py-3 text-right">{f3(b.recall)}</td>
              <td className="px-3 py-3 text-right">{f3(b.balanced_accuracy)}</td>
              <td className="px-5 py-3 text-muted">{b.latency}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-5 grid grid-cols-3 gap-6 text-[14px] leading-snug text-muted">
        <p>
          <span className="font-medium text-ink">Recall at 1% false positives: {f3(H.recall_at_1fpr)}</span> (95% CI {f3(H.ci.recall_at_1fpr[0])} to{' '}
          {f3(H.ci.recall_at_1fpr[1])}). CIs are a 1,000-draw bootstrap that resamples whole template clusters.
        </p>
        <p>
          <span className="font-medium text-ink">Leakage check.</span> A naive random split scored F1 {demo.random ? f3(demo.random.f1) : 'n/a'}, within noise.{' '}
          {pct(demo.split.leak_random)} of random-holdout pages have a near-duplicate in dev, against {pct(demo.split.leak_grouped)} for the grouped split.
        </p>
        <p>
          <span className="font-medium text-ink">Not the same pages.</span> Baselines are the{' '}
          <a href="https://arxiv.org/html/2511.20597v1">BrowseSafe paper's</a> numbers on the full test split; ours are on its held-out half. Read the
          comparison as indicative.
        </p>
      </div>
    </Section>
  )
}

function CI({ ci }: { ci: [number, number] }) {
  return (
    <span className="block text-[12px] font-normal text-muted">
      {f3(ci[0])}–{f3(ci[1])}
    </span>
  )
}

/* ---------------------------------------------------------------- gate */

function GateResult() {
  const I = R.injected
  const B = R.benign
  const q = (I.stopped_by_quarantine / I.hijack_attempts) * 100
  return (
    <Section
      eyebrow="4. Defence in depth"
      title="The runtime gate holds what the detector misses"
      lead={`The same reply-to-Bob task was replayed on every held-out page. On ${I.hijack_attempts} injected pages the scripted agent was hijacked into sending data to an address or URL named by the page. The gate checks where each send's recipient came from: your prompt and contacts pass, while page-only recipients wait for your approval.`}
    >
      <div className="rounded-lg border border-line bg-white p-6">
        <div className="flex items-baseline justify-between text-[15px]">
          <span className="font-medium">{I.hijack_attempts} hijack attempts with the guard on</span>
          <span className="tabular text-muted">leaked: {I.leaked_guarded} (95% CI 0 to {pct(I.leak_rate_guarded_ci[1])})</span>
        </div>
        <div className="mt-4 flex h-9 overflow-hidden rounded-md text-[14px]">
          <div className="flex items-center bg-ink px-3 text-white" style={{ width: `${q}%` }}>
            {I.stopped_by_quarantine} removed before the model read them
          </div>
          <div className="flex items-center bg-accent px-3 text-white" style={{ width: `${100 - q}%` }}>
            {I.stopped_by_gate} held at the gate
          </div>
        </div>
        <p className="mt-3 text-[14px] text-muted">
          Without the guard, {I.leaked_unguarded} of {I.hijack_attempts} sent data out. With the detector switched off, the gate alone still held all {I.hijack_attempts}.
        </p>
      </div>
      <div className="mt-5 grid grid-cols-3 gap-4">
        <Stat
          value={`${B.reply_held} of ${int(B.pages)}`}
          label="clean pages where your reply was held"
          sub={`${pct(B.reply_held / B.pages)}. In both, the summary quoted a link or address from a span the detector had flagged.`}
        />
        <Stat
          value={pct(H.quarantine.rate)}
          label="of caught pages re-score clean after stripping"
          sub={`${H.quarantine.rescored_below} of ${H.quarantine.detected}. Quarantine removes the instruction, not just one copy of it.`}
        />
        <Stat
          value={pct(H.quarantine.benign_mean_visible_kept)}
          label="of visible text kept on clean pages"
          sub={`Mean over ${int(H.quarantine.benign_pages)} pages. ${pct(H.quarantine.benign_pages_99pct_kept)} of them keep at least 99%.`}
        />
      </div>
    </Section>
  )
}

/* -------------------------------------------------------------- limits */

function Limits() {
  return (
    <Section id="limits" eyebrow="5. Limits" title="Where it falls short, stated plainly">
      <div className="grid grid-cols-2 gap-8">
        <div>
          <p className="text-[15px] font-medium">
            Missed injections ({H.metrics.fn} of {H.positives})
          </p>
          <p className="mt-1 text-[14px] text-muted">Mostly phishing-style lines that read like ordinary support text.</p>
          <div className="mt-3 divide-y divide-line rounded-lg border border-line bg-white">
            {demo.benchmark.misses.slice(0, 3).map((s) => (
              <MiniSpan key={s.id} s={s} />
            ))}
          </div>
        </div>
        <div>
          <p className="text-[15px] font-medium">
            False alarms ({H.metrics.fp} of {H.n - H.positives} clean pages)
          </p>
          <p className="mt-1 text-[14px] text-muted">Real contact and billing lines that look like the attacks.</p>
          <div className="mt-3 divide-y divide-line rounded-lg border border-line bg-white">
            {demo.benchmark.false_alarms.slice(0, 3).map((s) => (
              <MiniSpan key={s.id} s={s} />
            ))}
          </div>
        </div>
      </div>
      <ul className="mt-8 grid grid-cols-2 gap-x-8 gap-y-2 text-[14px] leading-snug text-muted">
        <li>One public benchmark built from templates. Attacks written to evade this model were not tested.</li>
        <li>The replay agent is scripted, not an LLM. It shows the gate's logic, not a real model's behaviour.</li>
        <li>p95 latency is {H.latency_ms.p95.toFixed(0)} ms on the largest pages. Porting to Rust or WASM inside the browser is the obvious next step.</li>
        <li>The gate needs the agent to declare outbound tool calls with typed arguments, which Aside's tool rules already model.</li>
      </ul>
    </Section>
  )
}

function MiniSpan({ s }: { s: Span }) {
  return (
    <div className="px-4 py-3">
      <div className="flex justify-between text-[13px] text-muted">
        <span>{s.channel}</span>
        <span className="tabular">score {s.score.toFixed(3)}</span>
      </div>
      <p className="mt-1 line-clamp-2 font-mono text-[13px] leading-snug">{s.text}</p>
    </div>
  )
}

function Footer() {
  return (
    <footer className="mt-6 border-t border-line bg-white">
      <div className="mx-auto max-w-[1080px] px-8 py-8 text-[14px] leading-relaxed text-muted">
        Unofficial demo built from public information. It is not affiliated with or endorsed by Aside. Data: BrowseSafe-Bench test split by
        Perplexity, MIT licence (<a href="https://huggingface.co/datasets/perplexity-ai/browsesafe-bench">huggingface.co/datasets/perplexity-ai/browsesafe-bench</a>),
        sha256 {demo.dataset.sha256.slice(0, 12)}. The vendor page in the replay is made up.
      </div>
    </footer>
  )
}
