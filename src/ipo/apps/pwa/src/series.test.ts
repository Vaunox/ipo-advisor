// v3-DP DP-3b — the "UI must never lie" cases for the subscription-history chart.
//
// Pure-logic tests over the ONE shared module (series.ts), run via `node --test`, so the rules that
// decide what the user is told are the rules under test — the same discipline as status.test.ts.
//
// The load-bearing assertion in this file is that `not_recorded` and `unavailable` stay distinct in
// the WORDS a user reads, not merely in a state value they never see. An empty chart captioned
// "nothing was recorded" when the truth is "we couldn't reach the server" is the UI stating an
// absence it cannot vouch for.

import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { SeriesSample, SeriesView } from './api/types'
import {
  MESSAGES,
  autoLogDomain,
  chartState,
  clipToSessions,
  fmtMultiple,
  freshnessLabel,
  logTicks,
  outOfSessionChanges,
  splitRuns,
} from './series.ts'

const T0 = Date.parse('2026-05-15T10:00:00+05:30')
const CYCLE = 30 * 60 * 1000

function sample(offsetCycles: number, qib = 1): SeriesSample {
  return {
    schema_version: 1,
    captured_at: new Date(T0 + offsetCycles * CYCLE).toISOString(),
    source_update_time: 'Updated as on 15-May-2026 10:00:00',
    qib_sub: qib,
    nii_sub: qib * 0.6,
    snii_sub: qib * 0.8,
    bnii_sub: qib * 0.5,
    retail_sub: qib * 0.4,
    total_sub: qib * 0.7,
  }
}

// A reading pinned to an explicit IST wall-clock string, so the 10 AM–6 PM window logic (which reads
// the ISO digits, timezone-safe) is exercised at the intended session times.
function ist(iso: string, qib: number | null, nii = qib, ret = qib): SeriesSample {
  return {
    schema_version: 1,
    captured_at: iso,
    source_update_time: null,
    qib_sub: qib,
    nii_sub: nii,
    snii_sub: null,
    bnii_sub: null,
    retail_sub: ret,
    total_sub: null,
  }
}

function view(state: SeriesView['state'], samples: SeriesSample[] = []): SeriesView {
  return {
    ipo_id: 'x',
    available: state === 'recorded' || state === 'not_recorded',
    state,
    refreshed_at: samples.length ? samples[samples.length - 1].captured_at : null,
    samples,
  }
}

// --- the four states stay distinct ---------------------------------------------------------------

test('an empty series reads as NOT RECORDED, not as a broken chart', () => {
  const s = chartState(view('not_recorded'), false)
  assert.equal(s, 'not_recorded')
  const copy = MESSAGES.not_recorded
  assert.match(copy.title, /no subscription history recorded/i)
  assert.ok(!copy.warn, 'honest absence must not wear the amber "something went wrong" treatment')
})

test('UNAVAILABLE is worded distinctly from NOT RECORDED — the load-bearing case', () => {
  const nr = MESSAGES.not_recorded
  const un = MESSAGES.unavailable

  assert.notEqual(nr.title, un.title)
  assert.notEqual(nr.detail, un.detail)
  assert.ok(un.warn, 'unavailable is "we could not find out" — it earns the amber treatment')
  assert.ok(!nr.warn, 'honest absence is not a fault and must not wear the fault treatment')

  // The two must talk about DIFFERENT SUBJECTS, which is what keeps them from being read as the
  // same thing. `unavailable` names a connection failure; `not_recorded` names this IPO's own
  // history. We deliberately do NOT spell out "this doesn't mean nothing was recorded" — that
  // explains our bookkeeping to someone who never had the wrong idea.
  assert.match(`${un.title} ${un.detail}`, /couldn't reach|server/i)
  assert.match(`${nr.title} ${nr.detail}`, /recorded|recording/i)

  // The critical negative: the unavailable copy must never ASSERT an absence it cannot vouch for.
  assert.ok(
    !/no subscription history|nothing was recorded|never recorded/i.test(`${un.title} ${un.detail}`),
    'unavailable must not claim the series is empty — we do not know that',
  )
})

test('LOADING is its own state, never the empty frame', () => {
  assert.equal(chartState(undefined, true), 'loading')
  assert.equal(chartState(view('not_recorded'), true), 'loading', 'loading wins while in flight')
  assert.notEqual(MESSAGES.loading.title, MESSAGES.not_recorded.title)
})

test('a failed fetch is UNAVAILABLE, never "nothing recorded"', () => {
  assert.equal(chartState(undefined, false), 'unavailable')
})

test('every non-plotting state has its own headline — none collapse', () => {
  const titles = Object.values(MESSAGES).map((m) => m.title)
  assert.equal(new Set(titles).size, titles.length, `copy collapsed: ${titles.join(' | ')}`)
})

test('on-screen copy carries no internal vocabulary', () => {
  // A retail reader does not know what a "data plane" or a "trajectory" is, and "in this build" is
  // developer-speak. The wire STATE values keep those precise names; the sentences must not.
  const banned = /data plane|trajectory|in this build|envelope|VM\b/i
  for (const [state, copy] of Object.entries(MESSAGES)) {
    assert.ok(!banned.test(copy.title), `${state} title leaks internal wording: ${copy.title}`)
    assert.ok(!banned.test(copy.detail ?? ''), `${state} detail leaks internal wording: ${copy.detail}`)
  }
})

test('the wire state VALUES are unchanged — the DP-3a contract and log fields', () => {
  // Deliberately asserted: the copy rewrite must never drift the values the engine logs and tests
  // assert on. `state=unavailable` in a log line is exactly the precision an operator wants.
  assert.deepEqual(Object.keys(MESSAGES).sort(), ['loading', 'not_loaded', 'not_recorded', 'unavailable'])
  assert.equal(chartState(view('recorded', [sample(0)]), false), 'recorded')
  assert.equal(chartState(view('not_loaded'), false), 'not_loaded')
})

// --- the gap must never be bridged ---------------------------------------------------------------

test('a fetch gap SPLITS the line — absence of geometry, not an interpolated bridge', () => {
  // Cycles 0,1,2 then a hole, then 8,9,10 — DP-1 banked nothing across the hole.
  const samples = [0, 1, 2, 8, 9, 10].map((i) => sample(i))
  const runs = splitRuns(samples)

  assert.equal(runs.length, 2, 'the gap must break the series into two runs')
  assert.equal(runs[0].length, 3)
  assert.equal(runs[1].length, 3)
  // No run may span the hole — that would be the chart inventing readings the recorder refused to
  // fabricate.
  for (const run of runs) {
    const ts = run.map((s) => Date.parse(s.captured_at))
    const maxStep = Math.max(...ts.slice(1).map((t, i) => t - ts[i]))
    assert.ok(maxStep <= CYCLE * 1.8, 'a run bridged the gap')
  }
})

test('an unbroken series stays ONE run', () => {
  assert.equal(splitRuns([0, 1, 2, 3, 4].map((i) => sample(i))).length, 1)
})

test('a FLAT book is one run of unchanging values — recorded, not missing', () => {
  // The real cmll case: a weekend, no bidding, identical readings. This is signal, and it must
  // render as a flat line rather than being mistaken for a gap.
  const flat = [0, 1, 2, 3].map((i) => sample(i, 0.2933439937823973))
  const runs = splitRuns(flat)
  assert.equal(runs.length, 1, 'unchanging values must not be treated as a gap')
  assert.equal(new Set(runs[0].map((s) => s.qib_sub)).size, 1, 'the values really are identical')
})

test('splitRuns handles the degenerate sizes without inventing runs', () => {
  assert.deepEqual(splitRuns([]), [])
  assert.equal(splitRuns([sample(0)]).length, 1)
})

// --- freshness is per-IPO, and grammatical -------------------------------------------------------

test('freshness reads updating while open and complete once closed', () => {
  const v = view('recorded', [sample(0), sample(1)])
  assert.match(freshnessLabel(v, false), /^updating/)
  assert.match(freshnessLabel(v, true), /^complete/)
})

test('the reading count is singular for one and plural otherwise', () => {
  assert.match(freshnessLabel(view('recorded', [sample(0)]), false), /1 reading$/)
  assert.match(freshnessLabel(view('recorded', [sample(0), sample(1)]), false), /2 readings$/)
  assert.match(freshnessLabel(view('recorded', []), true), /0 readings$/)
})

// --- formatting ----------------------------------------------------------------------------------

test('multiples format readably at both ends of the range', () => {
  // `×` (not ascii "x") to match the Subscription-(final) card directly above the chart.
  assert.equal(fmtMultiple(0.2933439937823973), '0.29×')
  assert.equal(fmtMultiple(1.5926609711721422), '1.59×')
  assert.equal(fmtMultiple(92.4), '92×')
  assert.equal(fmtMultiple(267.3627885093547), '267×', 'whole numbers past 10× — no noisy decimals')
  assert.equal(fmtMultiple(8.442560883950621), '8.44×', 'up to two decimals in the 1–10× band')
  assert.equal(fmtMultiple(1), '1×', 'the reference reads "1×", never "1.0×"')
  assert.equal(fmtMultiple(1.1), '1.1×', 'a trailing zero is stripped (1.10 → 1.1)')
  assert.equal(fmtMultiple(0.5092563265415044), '0.51×')
})

// --- the display window: clip to the live session, drop dead days --------------------------------

test('clipToSessions keeps only 10 AM–6 PM readings and drops days that never moved', () => {
  const samples = [
    // 07-23: pre-bid null (before 10 AM) → excluded; a real climb in-session; a post-6 PM re-stamp
    ist('2026-07-23T09:38:00+05:30', null),
    ist('2026-07-23T10:08:00+05:30', 0.1),
    ist('2026-07-23T12:00:00+05:30', 0.6),
    ist('2026-07-23T17:12:00+05:30', 1.4),
    ist('2026-07-23T17:42:00+05:30', 1.4), // in-session flat tail (settle) — kept
    ist('2026-07-23T18:30:00+05:30', 1.4), // after 6 PM → excluded
    // 07-24: entirely flat across the session (a holiday / no bidding) → whole day dropped
    ist('2026-07-24T10:08:00+05:30', 1.4),
    ist('2026-07-24T12:00:00+05:30', 1.4),
    ist('2026-07-24T17:12:00+05:30', 1.4),
  ]
  const segs = clipToSessions(samples)
  assert.equal(segs.length, 1, 'the motionless day is dropped entirely')
  assert.equal(segs[0].day, '2026-07-23')
  const times = segs[0].samples.map((s) => s.captured_at.slice(11, 16))
  assert.deepEqual(times, ['10:08', '12:00', '17:12', '17:42'], 'pre-10AM and post-6PM readings are clipped; the in-session flat tail stays')
})

test('clipToSessions keeps a flat-DURING-session book — flat is real signal, not a dropped day', () => {
  // The book opened, moved once, then sat flat through the afternoon: still a change-day, all kept.
  const samples = [
    ist('2026-07-23T10:08:00+05:30', 0.5),
    ist('2026-07-23T10:38:00+05:30', 1.2),
    ist('2026-07-23T14:00:00+05:30', 1.2),
    ist('2026-07-23T17:12:00+05:30', 1.2),
  ]
  const segs = clipToSessions(samples)
  assert.equal(segs.length, 1)
  assert.equal(segs[0].samples.length, 4, 'the flat afternoon readings are kept, not treated as a gap')
})

// --- the line is continuous across days, broken only at intraday gaps ----------------------------

test('splitRuns joins across a day boundary — the frozen overnight is not a break', () => {
  // Dense 30-min readings within each day (no intraday gap), so the ONLY large time jump is the
  // overnight one — which, being a day boundary, must NOT split the line.
  const twoDays = [
    ist('2026-07-23T10:08:00+05:30', 1),
    ist('2026-07-23T10:38:00+05:30', 2),
    ist('2026-07-23T11:08:00+05:30', 3),
    ist('2026-07-24T10:08:00+05:30', 3), // next day — a ~23h jump in time, but NOT a break
    ist('2026-07-24T10:38:00+05:30', 4),
    ist('2026-07-24T11:08:00+05:30', 5),
  ]
  assert.equal(splitRuns(twoDays).length, 1, 'a day boundary must not split the line')
})

test('splitRuns still breaks a genuine intraday fetch gap', () => {
  const withHole = [
    ist('2026-07-23T10:08:00+05:30', 1),
    ist('2026-07-23T10:38:00+05:30', 2),
    ist('2026-07-23T13:38:00+05:30', 3), // a 3h hole within the same session → break
    ist('2026-07-23T14:08:00+05:30', 4),
  ]
  assert.equal(splitRuns(withHole).length, 2, 'a same-day missed cycle must break the line')
})

// --- the auto-fit log domain ---------------------------------------------------------------------

test('autoLogDomain fits the ceiling to the book but never floors below 0.1× on an early blip', () => {
  const segs = clipToSessions([
    ist('2026-07-23T10:08:00+05:30', 0.00008), // first-hour near-zero — must NOT drag the floor down
    ist('2026-07-23T10:38:00+05:30', 3),
    ist('2026-07-23T17:12:00+05:30', 267),
  ])
  const [lo, hi] = autoLogDomain(segs)
  assert.equal(lo, 0.1, 'a lone near-zero reading is pinned to the 0.1× floor, not made the axis floor')
  assert.equal(hi, 300, 'the ceiling nice-fits the book max (267 → 300)')
})

test('autoLogDomain always brackets 1× so the reference is in frame and weak reads as weak', () => {
  const weak = clipToSessions([
    ist('2026-07-23T10:08:00+05:30', 0.2),
    ist('2026-07-23T10:38:00+05:30', 0.5),
    ist('2026-07-23T17:12:00+05:30', 0.9),
  ])
  const [lo, hi] = autoLogDomain(weak)
  assert.ok(lo <= 1 && hi >= 1, `1× must sit inside [${lo}, ${hi}]`)
})

test('logTicks carries the two endpoints, 1×, and the interior decades', () => {
  const ticks = logTicks([0.3, 300])
  assert.ok(ticks.includes(0.3) && ticks.includes(300), 'endpoints are labelled')
  assert.ok(ticks.includes(1), '1× is always a tick')
  for (const d of [1, 10, 100]) assert.ok(ticks.includes(d), `decade ${d} present`)
  assert.deepEqual([...ticks].sort((a, b) => a - b), ticks, 'ticks are ascending')
})

// --- the VIOLATION GUARD: the clip is safe, not lucky --------------------------------------------

test('outOfSessionChanges: a clean, in-session-only book has no violations', () => {
  const clean = [
    ist('2026-07-23T00:03:00+05:30', null), // pre-bid null — no value, no change
    ist('2026-07-23T10:08:00+05:30', 0.5),
    ist('2026-07-23T17:12:00+05:30', 1.4),
    ist('2026-07-23T17:42:00+05:30', 1.4), // post-close re-stamp, but the VALUE did not move
  ]
  assert.deepEqual(outOfSessionChanges(clean), [], 'nothing moved outside 10 AM–6 PM')
})

test('outOfSessionChanges: an injected 6:30 PM MOVE is caught (the guard would go red)', () => {
  // Non-vacuity: prove the guard fires. If a future book ever settles after 6 PM, this is the signal
  // to widen the window rather than let the chart silently truncate the closing reading.
  const withLateMove = [
    ist('2026-07-23T10:08:00+05:30', 0.5),
    ist('2026-07-23T17:12:00+05:30', 1.4),
    ist('2026-07-28T18:30:00+05:30', 99), // moved, after 6 PM → a violation
  ]
  const hits = outOfSessionChanges(withLateMove)
  assert.equal(hits.length, 1, 'the out-of-session move must be detected')
  assert.equal(hits[0].captured_at, '2026-07-28T18:30:00+05:30')
})
