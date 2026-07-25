// Subscription trend chart (v3-DP DP-3b) — RENDER ONLY.
//
// Every judgement lives in `../series.ts` so `node --test` can cover it; this file turns those
// decisions into SVG. Hand-rolled, in an `ss-*` namespace mirroring the app's existing `rd-*`
// reliability diagram — no charting library and no new visual language (V3-15).
//
// IT SHOWS THE BOOK, NEVER A SCORE. Raw subscription multiples over time, nothing derived: no
// probability-over-time, no verdict-over-time, no scored quantity computed from the trajectory.
// That would be re-scoring on partial books (the parked #1 hazard) and would blur the line between
// display and model that the whole of v3-DP exists to keep sharp.
//
// THE LOOK (approved DP-3b redesign): straight lines (as recorded, no smoothing) on an auto-fit log
// y-axis with labelled endpoints and a dashed 1× reference; the x-axis is the clipped 10 AM–6 PM
// session, one band per day with a divider between; a soft green area fills the QIB OVERSUBSCRIPTION
// (above 1× only); each line ends in a direct value label; the legend is a plain colour key.

import { useId } from 'react'
import type { SeriesSample, SeriesView } from '../api/types'
import {
  type ChartState,
  MESSAGES,
  SESSION_END_MIN,
  SESSION_START_MIN,
  autoLogDomain,
  clipToSessions,
  dayKey,
  fmtClock,
  fmtDayLabel,
  fmtMultiple,
  fmtSessionBound,
  freshnessLabel,
  logTicks,
  minutesOfDay,
  splitRuns,
} from '../series'

const W = 440
const H = 224
const PAD = { l: 40, r: 50, t: 16, b: 34 }
const plotL = PAD.l
const plotR = W - PAD.r
const plotT = PAD.t
const plotB = H - PAD.b

type SubKey = 'qib_sub' | 'nii_sub' | 'retail_sub'
const SERIES: { key: SubKey; cls: string; tone: string; label: string }[] = [
  { key: 'retail_sub', cls: 'ss-ret', tone: 'var(--marginal)', label: 'Retail' },
  { key: 'nii_sub', cls: 'ss-nii', tone: 'var(--accent)', label: 'NII' },
  // QIB is drawn LAST so it sits on top — it is the strongest signal and wears the app's apply green.
  { key: 'qib_sub', cls: 'ss-qib', tone: 'var(--apply)', label: 'QIB' },
]

function Frame({ children }: { children?: React.ReactNode }) {
  // The frame renders in EVERY state. An empty plotting field inside real chrome reads as "nothing
  // to show"; a missing card would read as "this IPO has no such thing", a different and wrong claim.
  return (
    <svg className="ss-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Subscription trend">
      {children}
    </svg>
  )
}

function Axes() {
  return (
    <>
      <line className="ss-axis" x1={plotL} y1={plotT} x2={plotL} y2={plotB} />
      <line className="ss-axis" x1={plotL} y1={plotB} x2={plotR} y2={plotB} />
    </>
  )
}

function Message({ state }: { state: Exclude<ChartState, 'recorded'> }) {
  const copy = MESSAGES[state]
  const cx = (plotL + plotR) / 2
  return (
    <Frame>
      {state === 'loading' && (
        <rect className="ss-shimmer" x={plotL + 1} y={plotB - 46} width={plotR - plotL - 2} height={44} rx={3} />
      )}
      <Axes />
      <text className={`ss-msg${copy.warn ? ' warn' : ''}`} x={cx} y={copy.detail ? H / 2 - 4 : H / 2 + 2} textAnchor="middle">
        {copy.title}
      </text>
      {copy.detail && (
        <text className="ss-sub" x={cx} y={H / 2 + 14} textAnchor="middle">
          {copy.detail}
        </text>
      )}
    </Frame>
  )
}

function Plot({ samples }: { samples: SeriesSample[] }) {
  const rawUid = useId()
  const uid = rawUid.replace(/:/g, '') // useId() yields ":r0:"; strip colons for a valid url(#…) ref
  const segments = clipToSessions(samples)

  // Recorded, but nothing has landed in a trading session yet (e.g. opened pre-market, only the
  // pre-bid lead-in banked). Honest: it IS recorded — say the session hasn't started, not "nothing".
  if (!segments.length) {
    return (
      <Frame>
        <Axes />
        <text className="ss-sub" x={(plotL + plotR) / 2} y={H / 2} textAnchor="middle">
          No readings in the current session yet.
        </text>
      </Frame>
    )
  }

  const [lo, hi] = autoLogDomain(segments)
  const logLo = Math.log10(lo)
  const logHi = Math.log10(hi)
  const yLog = (v: number) => {
    const vv = Math.min(Math.max(v, lo), hi)
    return plotB - ((Math.log10(vv) - logLo) / (logHi - logLo)) * (plotB - plotT)
  }
  const y1 = yLog(1)

  const bandW = (plotR - plotL) / segments.length
  const bands = segments.map((seg, i) => ({ day: seg.day, x0: plotL + i * bandW, x1: plotL + (i + 1) * bandW }))
  const bandByDay = new Map(bands.map((b) => [b.day, b]))
  const xAt = (s: SeriesSample) => {
    const b = bandByDay.get(dayKey(s.captured_at))
    const base = b ? b.x0 : plotL
    const width = b ? b.x1 - b.x0 : plotR - plotL
    return base + ((minutesOfDay(s.captured_at) - SESSION_START_MIN) / (SESSION_END_MIN - SESSION_START_MIN)) * width
  }

  const all = segments.flatMap((seg) => seg.samples)
  const runs = splitRuns(all)
  const gaps = runs.length - 1
  const pointsFor = (run: SeriesSample[], key: SubKey) =>
    run.filter((s) => s[key] != null).map((s) => ({ x: xAt(s), y: yLog(s[key] as number) }))

  // QIB oversubscription band: fill each run from the QIB line down to the 1× line, clipped to the
  // region above 1×. Where QIB < 1× the clip removes the fill (a weak book shows the line, no shade),
  // so the shaded area is exactly "by how much QIB is oversubscribed".
  const qibAreas = runs
    .map((run, ri) => {
      const pts = pointsFor(run, 'qib_sub')
      if (pts.length < 2) return null
      const line = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
      const d = `${line} L ${pts[pts.length - 1].x.toFixed(1)},${y1.toFixed(1)} L ${pts[0].x.toFixed(1)},${y1.toFixed(1)} Z`
      return <path key={`area-${ri}`} d={d} fill={`url(#${uid}-fill)`} stroke="none" clipPath={`url(#${uid}-clip)`} />
    })
    .filter(Boolean)

  // end-labels: each series' final reading gets a ringed dot + its value in the right margin,
  // de-collided vertically so coincident series both stay legible.
  const finals = SERIES.map(({ key, tone, label }) => {
    const withVal = all.filter((s) => s[key] != null)
    if (!withVal.length) return null
    const s = withVal[withVal.length - 1]
    const y = yLog(s[key] as number)
    return { key, tone, label, iso: s.captured_at, val: s[key] as number, x: xAt(s), y, ly: y }
  }).filter((f): f is NonNullable<typeof f> => f !== null)
  const ordered = [...finals].sort((a, b) => a.y - b.y)
  for (let i = 1; i < ordered.length; i++) {
    if (ordered[i].ly - ordered[i - 1].ly < 11) ordered[i].ly = ordered[i - 1].ly + 11
  }

  const ticks = logTicks([lo, hi])

  return (
    <Frame>
      <defs>
        <linearGradient id={`${uid}-fill`} x1="0" y1={plotT} x2="0" y2={y1} gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--apply)" stopOpacity="0.24" />
          <stop offset="100%" stopColor="var(--apply)" stopOpacity="0.03" />
        </linearGradient>
        <clipPath id={`${uid}-clip`}>
          <rect x={plotL} y={plotT} width={plotR - plotL} height={Math.max(0, y1 - plotT)} />
        </clipPath>
      </defs>

      {/* Y axis: interior decade gridlines (endpoints are the frame), labelled ticks, dashed 1× */}
      {ticks.map((v, i) => {
        const y = yLog(v)
        const isEdge = Math.abs(v - lo) < 1e-9 || Math.abs(v - hi) < 1e-9
        const is1 = Math.abs(v - 1) < 1e-9
        const ly = Math.min(plotB - 1, Math.max(plotT + 7, y + 3))
        return (
          <g key={`y${i}`}>
            {!isEdge && !is1 && <line className="ss-grid" x1={plotL} y1={y} x2={plotR} y2={y} />}
            <text className={is1 ? 'ss-onetick' : `ss-tick${isEdge ? ' edge' : ''}`} x={plotL - 6} y={ly} textAnchor="end">
              {fmtMultiple(v)}
            </text>
          </g>
        )
      })}
      <line className="ss-oneline" x1={plotL} y1={y1} x2={plotR} y2={y1} />

      {/* X axis: day dividers + centred date + 12-hour session bounds */}
      {bands.map((b, i) => (
        <g key={`x${i}`}>
          {i > 0 && <line className="ss-divider" x1={b.x0} y1={plotT} x2={b.x0} y2={plotB} />}
          <text className="ss-daylabel" x={(b.x0 + b.x1) / 2} y={H - 9} textAnchor="middle">
            {fmtDayLabel(b.day)}
          </text>
          <text className="ss-timelabel" x={b.x0 + 2} y={plotB + 11} textAnchor="start">
            {fmtSessionBound(SESSION_START_MIN)}
          </text>
          <text className="ss-timelabel" x={b.x1 - 2} y={plotB + 11} textAnchor="end">
            {fmtSessionBound(SESSION_END_MIN)}
          </text>
        </g>
      ))}
      <Axes />

      {qibAreas}

      {/* straight lines, one polyline per run per series (retail, nii, then qib on top) */}
      {SERIES.map(({ key, cls, tone }) =>
        runs.map((run, ri) => {
          const pts = pointsFor(run, key)
          if (!pts.length) return null
          if (pts.length === 1) {
            return <circle key={`${key}-${ri}`} className={`ss-dot ${cls}`} cx={pts[0].x} cy={pts[0].y} r={2.6} style={{ fill: tone }} />
          }
          return <polyline key={`${key}-${ri}`} className={cls} points={pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')} />
        }),
      )}

      {/* end-labels: ringed dot + value in the right margin; hover carries the exact 12-hour time */}
      {finals.map((f) => (
        <g key={`end-${f.key}`}>
          <circle className="ss-enddot" cx={f.x} cy={f.y} r={3} style={{ fill: f.tone }}>
            <title>{`${f.label} ${fmtMultiple(f.val)} · ${fmtClock(f.iso)}`}</title>
          </circle>
          <text className="ss-endval" x={plotR + 7} y={f.ly + 3} textAnchor="start" style={{ fill: f.tone }}>
            {fmtMultiple(f.val)}
          </text>
        </g>
      ))}

      {gaps > 0 && (
        // Named, so a break reads as recorded absence rather than a rendering artefact.
        <text className="ss-gapnote" x={plotL + 3} y={plotT + 8} textAnchor="start">
          {gaps} gap{gaps > 1 ? 's' : ''} — not recorded
        </text>
      )}
    </Frame>
  )
}

export function SeriesChart({ view, state, bookClosed }: { view: SeriesView | undefined; state: ChartState; bookClosed: boolean }) {
  // Takes the RESOLVED state, not the raw isLoading flag. Passing both would let them disagree —
  // and the disagreement would surface as the chart claiming "nothing recorded" while still
  // loading, which is the exact lie the loading state exists to prevent.
  const plotting = state === 'recorded' && view && view.samples.length > 0

  return (
    <div className="card ss-card">
      <div className="ss-head">
        <h3 className="sec" style={{ margin: 0 }}>
          Subscription Trend
        </h3>
        {plotting && view && (
          <span className={`ss-fresh ${bookClosed ? 'done' : 'live'}`}>
            <span className="dot" />
            {freshnessLabel(view, bookClosed)}
          </span>
        )}
      </div>

      <div className="ss-body">
        {plotting && view ? <Plot samples={view.samples} /> : <Message state={state as Exclude<ChartState, 'recorded'>} />}

        {plotting && (
          // The legend is a colour key only — the numbers ride the line ends. Reversed so QIB (the
          // hero, on top in the plot) reads first.
          <div className="ss-legend">
            {[...SERIES].reverse().map(({ cls, label }) => (
              <span className="k" key={cls}>
                <i className={cls} />
                {label}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
