// Subscription-history chart logic (v3-DP DP-3b) — PURE, so `node --test` covers the rules that
// decide what the user is told. The chart component renders; every judgement lives here.
//
// THE CENTRAL RULE: render off `state`, NEVER off `samples.length`. An empty list cannot tell
// "nothing was ever recorded" from "we could not reach the server", and those are different truths —
// the first is a fact about the world, the second a fact about our reachability. DP-3a already
// separated them; collapsing them here would throw that away at the last hop.
//
// WIRE VALUES vs ON-SCREEN WORDS are deliberately separate concerns:
//   * `SeriesState` values (recorded / not_recorded / unavailable / not_loaded) are the DP-3a
//     contract. They appear in test assertions and in engine log lines, where `state=unavailable` is
//     exactly the precision an operator wants. They do not change.
//   * `MESSAGES` is the ONE place those states become sentences a retail user reads. Internal terms
//     ("data plane", "trajectory", "in this build") must not reach the screen — a user does not know
//     what a data plane is, and "trajectory" is our word, not theirs.
//
// THE DISPLAY WINDOW (v3-DP DP-3b, the redesign). The recorder banks the whole 24h, but the chart
// plots only the live session — 10:00 AM–6:00 PM per day — and drops days with no movement. The
// overnight-freeze study proved everything outside that window is dead space: pre-bid nulls, bit-
// identical overnight repeats, and post-settle re-stamps that carry no new information. The clip is
// SAFE, not lucky, because `outOfSessionChanges` guards it: if a book ever moved outside the window
// the test goes red rather than the chart silently truncating the reading that matters most.

import type { SeriesSample, SeriesState, SeriesView } from './api/types'

/** What the chart should draw. `loading` is a UI state, not a wire state — hence the union. */
export type ChartState = SeriesState | 'loading'

export interface ChartCopy {
  /** The headline line inside the frame. */
  title: string
  /** Optional second line. Absent where one sentence says it all. */
  detail?: string
  /** Amber treatment — reserved for "we could not find out", never for honest absence. */
  warn?: boolean
}

/**
 * On-screen copy for every non-plotting state, in ONE place.
 *
 * `not_recorded` and `unavailable` must stay distinguishable IN THE WORDS, not merely in the state
 * value the user cannot see: an empty chart that says "nothing recorded" when the truth is "we
 * could not reach the server" is the UI lying with a straight face.
 */
export const MESSAGES: Record<Exclude<ChartState, 'recorded'>, ChartCopy> = {
  not_recorded: {
    title: 'No subscription history recorded',
    detail: 'This IPO closed before we started recording.',
  },
  unavailable: {
    // Says what went wrong (a connection), not what we do or don't know about the data. An earlier
    // draft spelled out "this doesn't mean nothing was recorded" — true, but it explains OUR
    // bookkeeping to someone who never had the wrong idea. The distinction from `not_recorded`
    // survives without it: this names a server problem and wears amber, that names the IPO's own
    // history and does not. A reader is told a fetch failed, which is the whole of what they need.
    title: 'Subscription history unavailable',
    detail: "Couldn't reach the server — try again shortly.",
    warn: true,
  },
  loading: { title: 'Loading subscription history…' },
  not_loaded: { title: "Subscription history isn't available here." },
}

/** Map the fetch outcome to what the chart draws. Reads `state`; never counts samples. */
export function chartState(view: SeriesView | undefined, isLoading: boolean): ChartState {
  if (isLoading) return 'loading'
  // A failed fetch (engine unreachable, not the VM) is the same user-facing truth as the VM being
  // unreachable: we could not find out. It is NOT "nothing was recorded".
  if (!view) return 'unavailable'
  return view.state
}

// --- the display window ---------------------------------------------------------------------------
//
// NSE bidding runs 10:00–17:00 IST; the chart window closes at 18:00, one hour past the bell, so the
// day's closing figure — which our 30-min poll banks 3–24 min late — is always captured. Read the
// digits off the ISO string, never via `Date`: the readings are IST (`+05:30`) and a viewer in
// another timezone must still see the same wall-clock session, which `new Date(...).getHours()` would
// silently shift.

export const SESSION_START_MIN = 10 * 60 // 10:00 AM
export const SESSION_END_MIN = 18 * 60 // 6:00 PM (exclusive)

/** Minutes-past-midnight of a reading, read straight off the IST ISO string (timezone-safe). */
export function minutesOfDay(iso: string): number {
  return Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16))
}

/** The IST calendar day of a reading (`YYYY-MM-DD`), off the ISO string, not `Date`. */
export function dayKey(iso: string): string {
  return iso.slice(0, 10)
}

/** Whether a reading falls inside the plotted 10 AM–6 PM session. */
export function inSession(iso: string): boolean {
  const m = minutesOfDay(iso)
  return m >= SESSION_START_MIN && m < SESSION_END_MIN
}

/**
 * Did any PLOTTED series (QIB / NII / Retail) move between two readings?
 *
 * `null === null` is no change; `null` vs a number, or two different numbers, is. Total/sNII/bNII are
 * deliberately excluded — the chart plots the three headline categories, so "no-change" is defined by
 * exactly what the reader can see.
 */
function plottedChanged(a: SeriesSample, b: SeriesSample): boolean {
  return a.qib_sub !== b.qib_sub || a.nii_sub !== b.nii_sub || a.retail_sub !== b.retail_sub
}

/** One calendar day's worth of in-session readings. */
export interface DaySegment {
  day: string
  samples: SeriesSample[]
}

/**
 * Clip the banked series to what the chart plots: in-session readings, grouped by day, with any day
 * that never moved dropped entirely.
 *
 * A day survives only if at least one of its in-session readings differs from the one before it — so
 * a frozen holiday, or the pre-open lead-in, vanishes rather than padding the axis with dead width.
 * Every surviving day keeps ALL its in-session readings, so a flat-DURING-session stretch still draws
 * flat (real "the book did not move"), and the 5–6 PM tail that carries the close is retained.
 */
export function clipToSessions(samples: readonly SeriesSample[]): DaySegment[] {
  const inWin = samples.filter((s) => inSession(s.captured_at))
  const changeDays = new Set<string>()
  for (let i = 1; i < inWin.length; i++) {
    if (plottedChanged(inWin[i], inWin[i - 1])) changeDays.add(dayKey(inWin[i].captured_at))
  }
  const byDay = new Map<string, SeriesSample[]>()
  for (const s of inWin) {
    const d = dayKey(s.captured_at)
    if (!changeDays.has(d)) continue
    const bucket = byDay.get(d)
    if (bucket) bucket.push(s)
    else byDay.set(d, [s])
  }
  return [...byDay.entries()].map(([day, daySamples]) => ({ day, samples: daySamples }))
}

/**
 * Split samples into contiguous runs, breaking at a genuine intraday fetch gap — but NEVER at a day
 * boundary.
 *
 * The line is continuous across days: the overnight is frozen (proven bit-identical), so joining a
 * day's last reading to the next day's first draws a flat segment, which is the honest "nothing
 * happened overnight". Only a missed cycle WITHIN a session breaks the line — DP-1 banked nothing
 * across that hole, so the chart shows absence of geometry rather than an invented bridge. The
 * threshold is relative (1.8× the median SAME-DAY interval), so it holds if the ingest cadence is
 * ever retuned, and the huge overnight delta is excluded from that median so it cannot skew it.
 */
export function splitRuns(samples: readonly SeriesSample[]): SeriesSample[][] {
  if (samples.length < 2) return samples.length ? [[...samples]] : []
  const t = (s: SeriesSample) => Date.parse(s.captured_at)
  const sameDayDeltas: number[] = []
  for (let i = 1; i < samples.length; i++) {
    if (dayKey(samples[i].captured_at) === dayKey(samples[i - 1].captured_at)) {
      sameDayDeltas.push(t(samples[i]) - t(samples[i - 1]))
    }
  }
  sameDayDeltas.sort((a, b) => a - b)
  const median = sameDayDeltas.length ? sameDayDeltas[Math.floor(sameDayDeltas.length / 2)] : 0
  const runs: SeriesSample[][] = [[samples[0]]]
  for (let i = 1; i < samples.length; i++) {
    const sameDay = dayKey(samples[i].captured_at) === dayKey(samples[i - 1].captured_at)
    const gap = t(samples[i]) - t(samples[i - 1])
    if (sameDay && median > 0 && gap > median * 1.8) runs.push([samples[i]])
    else runs[runs.length - 1].push(samples[i])
  }
  return runs
}

/**
 * The VIOLATION GUARD (moved from the DP-3b scratchpad into the shipped suite).
 *
 * The 10 AM–6 PM clip is only honest if no book ever MOVES outside that window. Close-day settle
 * timing is N-small (cmll settled at NSE 17:12, banked ~5:17 PM); if a future IPO ever settles at,
 * say, 6:30 PM this returns that reading so the test can go red — far better than the chart silently
 * dropping the single most important point in the series. Returns every out-of-session value change.
 */
export interface WindowViolation {
  captured_at: string
  index: number
}
export function outOfSessionChanges(samples: readonly SeriesSample[]): WindowViolation[] {
  const out: WindowViolation[] = []
  for (let i = 1; i < samples.length; i++) {
    if (plottedChanged(samples[i], samples[i - 1]) && !inSession(samples[i].captured_at)) {
      out.push({ captured_at: samples[i].captured_at, index: i })
    }
  }
  return out
}

// --- the y scale: auto-fit log, per book, bracketing 1× -------------------------------------------

/** Round `v` to a clean 1/1.5/2/3/5/7/10 × 10ⁿ boundary, up (`dir=1`) or down (`dir=-1`). */
function niceLog(v: number, dir: 1 | -1): number {
  if (v <= 0) return dir > 0 ? 1 : 0.001
  const exp = Math.floor(Math.log10(v))
  const base = Math.pow(10, exp)
  const m = v / base
  const ladder = [1, 1.5, 2, 3, 5, 7, 10]
  if (dir > 0) {
    for (const L of ladder) if (m <= L + 1e-9) return Number((L * base).toPrecision(2))
    return 10 * base
  }
  let r = 1
  for (const L of ladder) if (L <= m + 1e-9) r = L
  return Number((r * base).toPrecision(2))
}

/**
 * The log y-domain fitted to THIS book's own readings.
 *
 * Magnitude comparability across IPOs is the Subscription-(final) card's job, not this one's, so the
 * ceiling is auto (indomim tops near 10×, cmll near 300×) and each book fills its own card. Two
 * clamps keep it honest: the floor never drops below 0.1× (one first-hour near-zero blip must not
 * drag the axis three decades down and crush the real story — "below 0.1× is negligible"), and the
 * domain always brackets 1× so the reference line is in frame and a weak book reads as weak.
 */
export function autoLogDomain(segments: readonly DaySegment[]): [number, number] {
  const vals: number[] = []
  for (const seg of segments) {
    for (const s of seg.samples) {
      for (const v of [s.qib_sub, s.nii_sub, s.retail_sub]) if (v != null) vals.push(v)
    }
  }
  const pos = vals.filter((v) => v > 0)
  const minPos = pos.length ? Math.min(...pos) : 1
  const maxV = Math.max(...(vals.length ? vals : [1]), 1)
  const lo = Math.min(1, Math.max(0.1, niceLog(minPos, -1)))
  return [lo, niceLog(maxV, 1)]
}

/** Tick values for the log axis: the two labelled endpoints, every interior decade, and 1×. */
export function logTicks(domain: readonly [number, number]): number[] {
  const [lo, hi] = domain
  const set = new Set<number>([lo, hi, 1])
  for (let e = Math.ceil(Math.log10(lo)); e <= Math.floor(Math.log10(hi)); e++) {
    set.add(Math.pow(10, e))
  }
  return [...set].filter((v) => v >= lo - 1e-9 && v <= hi + 1e-9).sort((a, b) => a - b)
}

// --- labels ---------------------------------------------------------------------------------------

const DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

/** Weekday of a `YYYY-MM-DD` day, computed off the calendar fields (never timezone-shifted). */
function weekdayOf(day: string): string {
  const [y, mo, d] = day.split('-').map(Number)
  return DOW[new Date(Date.UTC(y, mo - 1, d)).getUTCDay()]
}

/** X-axis day divider label, e.g. `Mon 07/20`. */
export function fmtDayLabel(day: string): string {
  return `${weekdayOf(day)} ${day.slice(5).replace('-', '/')}`
}

/** A session-bound label from minutes-past-midnight, 12-hour, e.g. `10 AM` / `6 PM`. */
export function fmtSessionBound(min: number): string {
  let h = Math.floor(min / 60)
  const ap = h < 12 ? 'AM' : 'PM'
  h %= 12
  if (h === 0) h = 12
  return `${h} ${ap}`
}

/** A full 12-hour reading clock for tooltips, e.g. `Tue 1:30 PM` (operator preference). */
export function fmtClock(iso: string): string {
  let h = Number(iso.slice(11, 13))
  const mi = iso.slice(14, 16)
  const ap = h < 12 ? 'AM' : 'PM'
  h %= 12
  if (h === 0) h = 12
  return `${weekdayOf(dayKey(iso))} ${h}:${mi} ${ap}`
}

/**
 * The per-IPO freshness chip — from THIS curve's own clock (DP-3a's `refreshed_at`), never the
 * app-global updated-time, which would misreport a finished curve as stale.
 */
export function freshnessLabel(view: SeriesView, bookClosed: boolean): string {
  const n = view.samples.length
  const noun = n === 1 ? 'reading' : 'readings'
  return `${bookClosed ? 'complete' : 'updating'} · ${n} ${noun}`
}

/**
 * Format a subscription multiple for an axis tick, the 1× reference, or an end-label. Uses `×` to
 * match the Subscription-(final) card sitting directly above the chart, and rounds for the chart's
 * scale: whole numbers past 10×, one decimal in 1–10×, two below (down to the 0.1× floor).
 */
export function fmtMultiple(v: number): string {
  if (v >= 10) return `${Math.round(v)}×` // 41×, 92×, 241× — decimals past 10× are noise
  // 0.1–10×: up to two decimals, trailing zeros (and a bare dot) stripped — so 1.00→"1×",
  // 1.10→"1.1×", but 1.59 and 1.58 stay distinct (two near-coincident series must not both read "1.6×").
  if (v >= 0.1) return `${v.toFixed(2).replace(/\.?0+$/, '')}×`
  return `${v.toPrecision(1)}×` // the sub-0.1× floor region
}
