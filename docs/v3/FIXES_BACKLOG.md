# Fixes backlog

Running list of known issues to fix. Not a progress log (see `V3_PROGRESS.md` for shipped work) —
these are open items. Append new ones below as they're found; update status in place once resolved
and fold a summary into the progress log then.

## Index

| # | Item | Status |
|---|---|---|
| 1 | Exclude InvIT/REIT from live scoring | ✅ fixed 2026-12-11 (structural category signal + narrow name backstop) |
| 2 | Time format mixing — 12h IST vs 24h | ✅ already resolved by the trend-chart redesign (`fmtClock`: 12h, IST read off the ISO string) |
| 3 | Broker cost defaults can't reach a persisted install | ✅ fixed 2026-12-11 (`costs` version stamp + one-time `oth` re-seed) |
| 4 | Technical names leaking into user-facing text | ✅ fixed 2026-12-17 (feature labels, `P=` → plain wording) |
| 5 | Listing prices dropped for non-`EQ` series | ✅ **closed** — merged + deployed 2026-08-03; 2026-12-11 follow-up: price retry no longer hard-stops at 10 days (`PRICE_RETRY_MAX_DAYS=120`), so rows past the overdue flag self-heal |
| 6 | NSE holiday calendar expires 2026-12-31 | **open, blocked** — NSE's official 2027 circular not confirmable from here; third-party lists only. Load it from nsearchives.nseindia.com, don't guess |
| 7 | Bidding open/close dates never shown | ✅ fixed 2026-12-17 (Detail 'Bidding' line + close date on open Live rows) |
| 8 | Close-day countdown rolls to "23h left" after 17:00 | ✅ fixed 2026-12-11 |
| 9 | Upcoming anchor day: `disclosed` (9a) + calendar-day bug (9b) | 9b ✅ fixed 2026-12-11 (server-computed trading-day `anchor_date`); 9a date now shown; rest → **10** |
| 10 | Full UI text & wording sweep | partly done 2026-12-17 (column headers, verdict badge, sidebar, reason text); rest needs operator voice |
| 11 | Closed issues never resolving when NSE's past-issues feed has no listing date (trust units, renamed symbols, feed lag) | ✅ fixed 2026-12-17 — listing day + prices inferred from NSE's own bhavcopy |
| 12 | Renamed symbols never found; withdrawn IPOs pending forever | ✅ fixed 2026-12-17 — company-name+close-date match to the new ticker; terminal `listing_lapsed` state after 30 days |

Suggested order: functional first (**8** → **9b** → **1** → **3**), then **10** as the consolidating
copy pass, with **6** on its own December clock.

---

## 1. Exclude InvIT/REIT from live scoring

**Status:** decided (exclude) — not yet implemented.

**Finding:** Cube Highways Trust (`cubeinvit`), a currently-open InvIT, renders `INSUFFICIENT_SIGNAL`
("missing qib_sub") despite NSE returning real subscription data (Overall 9.35x). Root cause: NSE's
official `ipo-active-category` response for this issue uses `Institutional Investors` (13.20x) /
`Other Investors` (4.74x) / `Total` (9.35x) — not the equity-IPO categories `Qualified Institutional
Buyers` / `Non Institutional Investors` / `Retail Individual Investors` that
[`parse_subscription`](../../src/ipo/data/sources/nse.py:180) (and the duplicate predicate logic in
[`recorder.py`](../../src/ipo/series/recorder.py:122)) match against. `qib`/`nii`/`retail` all parse
to `None`; only `total` matches (it's a literal, category-agnostic label on every issue type) — hence
Overall is populated but the three category fields are blank and the engine (whose one critical
scoring feature is `qib_sub`) correctly abstains on that missing value.

**Not a labeling quirk — a real regulatory difference.** Equity IPOs are governed by SEBI's ICDR
Regulations, 2018 (QIB/NII/RII split). InvITs/REITs are governed by the separate SEBI (InvIT)/(REIT)
Regulations, 2014, whose bidding categories are Institutional / Non-Institutional(Other) / Strategic
Investors — there is no QIB bidding category for these instruments at all. (QIB *is* referenced in the
InvIT/REIT rules, but only as an eligibility test for who may apply as a Strategic Investor — a
pre-IPO allotment, not a public-bidding category — per SEBI's 2025 harmonization amendment.)

**Scale — confirmed against NSE's own `public-past-issues?index=equities` feed** (the same endpoint
this app's historical backfill uses), all tagged `segment=mainboard` by the current classifier:

| Symbol | Name | Listed |
|---|---|---|
| IRBINVIT | IRB InvIT Fund | 2017-05-18 |
| EMBASSY | Embassy Office Parks REIT | 2019-04-01 |
| MINDSPACE | Mindspace Business Parks REIT | 2020-08-07 |
| BIRET | Brookfield India Real Estate Trust | 2021-02-16 |
| INDIGRID | India Grid Trust | 2021-05-10 |
| PGINVIT | POWERGRID Infrastructure Investment Trust | 2021-05-14 |
| NHIT | National Highways Infra Trust | 2022-10-28 |
| NXST | Nexus Select Trust | 2023-05-19 |
| BHINVIT | Bharat Highways InvIT | 2024-03-12 |
| CAPINVIT | Capital Infra Trust | 2025-01-17 |
| KRT | Knowledge Realty Trust | 2025-08-18 |
| ANANTAM | Anantam Highways Trust | 2025-10-16 |
| RIIT | Raajmarg Infra Investment Trust | 2026-03-24 |
| CITIUSINVT | Citius Transnet Investment Trust | 2026-04-29 |
| BAGMANE | Bagmane Prime Office REIT | 2026-05-14 |

Plus **CUBEINVIT** (Cube Highways Trust), currently open, not yet in past-issues.

Not rare: ~1–2/year 2017–2024, then 3 in 2025, already 4 in 2026 (Mar/Apr/May/current) — accelerating.

There is already one precedent in this codebase for treating InvIT/REIT as excluded: the V3-8
`lot_size` Chittorgarh cross-check explicitly excluded `BAGMANE`/`RIIT` as "trust units, not a
like-for-like share lot" ([`V3_PROGRESS.md`](V3_PROGRESS.md), 2026-07-14 entry).

**Decision:** exclude InvIT/REIT from live scoring for now, the same way SME is excluded today —
rather than mapping `Institutional Investors` onto the `qib_sub` slot. That mapping would be a real
modeling assumption (treating InvIT institutional demand as equivalent to equity-IPO QIB demand for a
structurally different, yield-bearing instrument class) that hasn't been validated by the
feature-earns-its-place gate, not a parsing fix.

**Implementation note (not started):** SME exclusion is a one-line segment check
(`if issue.segment != SEGMENT_MAINBOARD: continue` in
[`build_live_records`](../../src/ipo/data/ingest/live.py:124)) because NSE's own feed flags SME via
`securityType`/series. InvIT/REIT issues are **not** distinguished that way — `_segment_of_series`
tags them `mainboard` like any equity IPO, so excluding them needs a different signal. Before
implementing: check whether NSE's `ipo-current-issue`/`all-upcoming-issues`/`public-past-issues`
payloads carry any field that cleanly flags InvIT/REIT (e.g. a distinct `series` value) rather than
falling back to a symbol/name-pattern allowlist against the table above (fragile — breaks silently on
the next new issue unless kept in sync).

---

## 2. Time format mixing — 12h IST vs 24h, inconsistent across the UI

**Status:** found, not yet fixed.

**Finding:** the standard everywhere ELSE in the app is 12-hour IST with AM/PM, explicitly pinned to
`Asia/Kolkata` regardless of the host system's timezone: [`istTimeOf`](../../src/ipo/apps/pwa/src/status.ts:178)
(`hour12: true`, `timeZone: 'Asia/Kolkata'`) is the shared formatter — used directly and as the
default `fmt` for freshness displays ([`status.ts:196`](../../src/ipo/apps/pwa/src/status.ts:196)),
and the same pattern is duplicated in [`Clock.tsx`](../../src/ipo/apps/pwa/src/components/Clock.tsx:8)
(header clock widget), [`Settings.tsx`](../../src/ipo/apps/pwa/src/screens/Settings.tsx:54) (last-refresh
time), and [`Allotment.tsx`](../../src/ipo/apps/pwa/src/screens/Allotment.tsx:16) (allotment dates).

**The outlier:** [`SeriesChart.tsx:27-31`](../../src/ipo/apps/pwa/src/components/SeriesChart.tsx:27)
(`fmtTime`, the Subscription Trend chart's x-axis labels — visible directly in the Detail screen,
e.g. "22/07 00:21" / "24/07 17:54") is a standalone formatter that neither reuses `istTimeOf` nor
matches its convention: it builds the string from raw `Date.getHours()`/`getMinutes()` — no AM/PM,
so it reads 24-hour — **and** it never pins the timezone, so it silently uses the host system's local
time rather than IST. In practice this likely renders correctly today only because the host is
IST-set; on any non-IST system clock (or once the app runs somewhere else) it would show the wrong
hour with no indication anything's off. Two bugs in one line: format inconsistency (visible) +
missing timezone pin (latent).

**Not in scope / ruled out:** [`notifications.ts:20-30`](../../src/ipo/apps/pwa/src/notifications.ts:20)
(`inQuietHours`) also builds a 24-hour hour number via `hour12: false`, but it's never rendered to the
user — it's purely an internal `hour >= 22 || hour < 8` comparison for suppressing notifications, so
it's not part of this inconsistency and doesn't need to match the display convention.

**Fix direction (not started):** rewrite `SeriesChart.tsx`'s `fmtTime` to route through (or mirror)
`istTimeOf` — 12-hour, `Asia/Kolkata`-pinned — for both correctness (timezone) and consistency
(format), keeping the existing `DD/MM` date prefix the chart also renders.

---

## 3. Broker cost assumptions — "Exchange + GST + SEBI (%)" shows 0, and a fixed default can never reach it

**Status:** found, not yet fixed.

**Symptom:** Settings → Broker cost assumptions shows `Exchange + GST + SEBI (%): 0`, alongside
correct-looking `STT on sell (%): 0.1` and `DP charge (₹, flat): 15.34`.

**The default in code is actually fine — this isn't it.** [`prefs.ts:49`](../../src/ipo/apps/pwa/src/state/prefs.ts:49)
ships `DEFAULT_COSTS = { stt: 0.1, dp: 15.34, oth: 0.0036 }`, and the `oth` figure is derived and
documented right above it: NSE cash-segment exchange transaction charge (0.00297%) + SEBI turnover
fee (0.0001%), grossed up by 18% GST ≈ 0.0036%, "verified vs NSE/SEBI Oct-2024 rates." A prior default
of 0.05% (a ~14x overstatement) was already caught and corrected to this value in commit `55e79fe`.
So a genuinely fresh install would show `0.0036`, not `0` — the screenshot's `0` cannot come from
`DEFAULT_COSTS` as it stands today.

**Real root cause: persisted prefs never pick up a corrected default.** [`prefs.ts:65`](../../src/ipo/apps/pwa/src/state/prefs.ts:65)
loads costs as `{ ...DEFAULT_COSTS, ...p.costs }` — once *any* `costs` object has ever been written to
`localStorage` (by the user editing a field, or by an older build whose `DEFAULT_COSTS.oth` was `0`
or some other stale figure before `55e79fe`), that persisted `oth` value overrides the shipped default
**forever**, with no version tag and no migration path. Fixing the constant in code (as `55e79fe`
correctly did) only helps installs that have never saved a `costs` object — anyone already past that
point is silently stuck on whatever they had, and the UI gives no signal that the shown value is stale
rather than intentional. This is a structural gap in `prefs.ts`'s load path, not specific to `oth` —
the same silent-stick behavior would hit `stt`/`dp` too if their defaults are ever corrected next.

**Effect:** "net-of-cost gains" in History silently understates true sell-side costs for any affected
install (here, by omitting exchange+SEBI+GST entirely) — no error, no staleness indicator, looks like
a deliberate zero.

**Fix direction (not started):** give `Prefs`/`costs` a schema version (or per-field "never explicitly
set by the user" sentinel) so a corrected `DEFAULT_COSTS` can override a stale persisted value instead
of being permanently shadowed by it; migrate the current persisted state once. Simplest variant: bump
a `costsVersion` alongside `costs` in `localStorage`, and re-seed from `DEFAULT_COSTS` whenever the
stored version is behind the code's current one (an explicit user edit thereafter bumps it to match).

---

## 4. UI copy — internal/technical names leaking into user-facing text

**Status:** found, not yet fixed. Scope needs a fuller copy audit; below are the concrete instances
found so far, not a complete list.

**Finding:** several verdict-facing strings are built by directly interpolating internal Python
identifiers or raw statistical notation, rather than a human-readable gloss:

- [`model/verdict.py:83`](../../src/ipo/model/verdict.py:83) —
  `reason=f"INSUFFICIENT_SIGNAL: missing {', '.join(missing)}"`. `missing` is a list of raw
  `IPOFeatures` attribute names ([`missing_critical`](../../src/ipo/model/verdict.py:27) does
  `getattr(features, name, ...)` straight off `config.features.critical_features`), so this renders
  verbatim as e.g. `"INSUFFICIENT_SIGNAL: missing qib_sub"` — an all-caps enum name plus a Python
  snake_case field name, shown directly in Detail under the label "grounded reason"
  ([`Detail.tsx:381-382`](../../src/ipo/apps/pwa/src/screens/Detail.tsx:381)). This is the exact
  string seen live on Cube Highways Trust's INSUFF. card. A missing `book_closed` reads the same way
  ("missing book_closed").
- [`model/reason.py:29-45`](../../src/ipo/model/reason.py:29) — the scored-verdict "what drove this"
  citations are built the same way: `f"GMP +{f.gmp_level:.0f}%"`, `f"QIB {f.qib_sub:.0f}×"`,
  `f"regime {f.market_regime:+.2f}"`, etc. — raw factor names, some already given a friendlier gloss
  elsewhere (the "Regime +0.3" factor duplicates what the reason-lead sentence already says in plain
  English, e.g. "Supportive market backdrop") but still surfaces the bare technical label a second
  time in the breakdown.
- [`model/reason.py:83,87`](../../src/ipo/model/reason.py:83) — `f"P={probability:.0%}"` — statistical
  notation ("P=75%") instead of plain English ("Probability: 75%").

**Fix direction (not started):** this is a copy/UX pass, not a single-line fix — needs the operator's
call on tone/wording throughout, plus a broader sweep of the rest of the UI (Live/Upcoming/Allotment/
Settings screens) for the same pattern before calling it done. Suggested approach: a small
name→human-label lookup (feature name → display name, e.g. `qib_sub` → "QIB subscription",
`book_closed` → "bidding window") used by both the abstention-reason and reason-citation builders, so
a technical name never reaches the render layer un-translated.

---

## 5. Listing-day price backfill only recognizes the `EQ` series — silently drops `BE`/`IV`/etc.

**Status:** ✅ **CLOSED 2026-08-03** — merged `f11d2d8`, pushed to `origin/main`, **deployed to the VM
and live-proven in production**. ALPINETEX repaired manually. Zero stranded listings remain.

**Finding:** [`parse_listing_prices`](../../src/ipo/data/sources/nse.py:300) matches a symbol's bhavcopy
row only when `SctySrs == "EQ"`, returning `None` (not an error) for any other series. Confirmed
against real bhavcopy data pulled directly from NSE's archive for three currently-`awaiting`
IPOs — every one of them has real, correct prices sitting in the file, just filed under a series
this filter doesn't recognize:

| Symbol | Listing date | Series in bhavcopy | Open / Close | Backfilled? |
|---|---|---|---|---|
| ALPINETEX | 2026-07-21 | `BE` | ₹105.00 / ₹99.75 | No |
| XTRANET | 2026-07-30 | `BE` | ₹136.00 / ₹129.20 | No |
| CUBEINVIT (Cube Highways Trust) | 2026-07-31 | `IV` | ₹155.00 / ₹156.96 | No |

`BE` (NSE's trade-for-trade/no-margin segment, commonly used for a stock's first sessions after
listing) and `IV` (InvIT/REIT trust units, which never trade as plain equity) are both real, common
series — `BE` in particular looks like it may be the *norm* for a fresh debut rather than the
exception, meaning this plausibly breaks listing-price backfill for most new IPOs, not a rare few.

**Why this is worse than it looks — no error is ever raised.** [`resolve_listings`](../../src/ipo/data/ingest/live.py:202)
only logs `listing_price_backfill_failed` on a `SourceError` (network/no-file-available). A row not
matching due to series only returns `None` through the *normal* path — same as "not published yet" —
so once the bhavcopy file itself becomes fetchable, these rows go **completely silent**: still
retried every ~30 min ingest cycle forever, still failing, zero log line, zero signal anywhere except
the derived "listing outcome overdue" badge once enough days pass (as first surfaced by ALPINETEX).
`resolve_listings` also only ever checks the bhavcopy for the *exact* `listing_date` — never a later
day — so even if a stock reclassifies to `EQ` on day 2+, this never gets a second chance to resolve.

**Cube Highways Trust is doubly affected:** independent of the QIB/InvIT category gap (item 1, which
keeps its verdict at `INSUFFICIENT_SIGNAL`), this series-filter gap independently keeps its listing
price null too — two unrelated bugs landing on the same IPO.

**Not a bug:** Manipal Health Enterprises (`MANIPALHOS`, book closed 2026-07-31) is genuinely not
listed yet — NSE's own `public-past-issues` feed still reports `listing_date=None` for it. Nothing to
fix there; it's correctly `pending`, not stuck.

**Fix as built:** rather than widening the allowlist to `EQ`+`BE` (the same bug with a longer list —
the next unseen series strands the next IPO), [`parse_listing_prices`](../../src/ipo/data/sources/nse.py:300)
now matches on **symbol alone**. The series describes *how* an instrument trades, not *which*
instrument it is, and the symbol already identifies the row — measured, a symbol is unique within a
bhavcopy in practice (1 duplicate across 3,440 rows on a sampled day, a debt instrument under the
N-series). Series survives only as a deterministic **tie-break** (`_SERIES_PREFERENCE = ("EQ", "BE")`,
anything else sorts last, `min` keeps first-seen) so a repeated symbol always resolves the same way —
it can no longer *exclude* a listing. `None` now means only "no row at all" (BSE-only listing, or a
debt issue settling outside the cash-market file).

**Logging fix (the silent half):** [`resolve_listings`](../../src/ipo/data/ingest/live.py:202) gained a
`try/except/else` so the found-nothing path emits `listing_price_row_absent` (symbol + listing_date).
Previously the `SourceError` branch logged `listing_price_backfill_failed` but a plain `None` return
logged *nothing* — which is precisely why these rows sat unpriced for weeks with no trace. Bounded by
the existing `PRICE_BACKFILL_DAYS`, so it can't spam indefinitely.

**Proof:** gate green — ruff/black/mypy(91 files)/pytest **624 passed** (615 + 9 new). Verified
against the three real, untouched bhavcopy files pulled from NSE's archive (not fixtures): ALPINETEX
`BE` → (105.0, 99.75); XTRANET `BE` → (136.0, 129.2); CUBEINVIT `IV` → (155.0, 156.96); EQ regressions
intact (INDOMIM → (700.0, 741.75), LCL → (461.0, 494.6)); absent symbol still `None`. New tests cover
non-EQ series (parametrized `BE`/`IV`/`EQ`/`BZ`), the pre-2024 bhavcopy format, absent-symbol, the
repeated-symbol tie-break (order-independent), bad-OHLC still raising, and the new log line.

**Deployed + live-proven in production (2026-08-03).** Both files `scp`'d to `/opt/ipo` (md5-verified
byte-identical), prior copies and `ipo_records.parquet` backed up on-box as `*.bak-preseriesfix`
first. An ingest cycle was then triggered manually, and the two in-window strands **self-healed with
no intervention** — exactly the predicted split:

| Symbol | Age at deploy | Self-healed? | Result |
|---|---|---|---|
| XTRANET (`BE`) | 4d — inside window | ✅ automatic | 136.0 / 129.2 |
| CUBEINVIT (`IV`) | 3d — inside window | ✅ automatic | 155.0 / 156.96 |
| ALPINETEX (`BE`) | 13d — **past** `PRICE_BACKFILL_DAYS=10` | ❌ needed repair | 105.0 / 99.75 |

**ALPINETEX repair (one-off, done).** `resolve_listings` only retries an unpriced row for
`PRICE_BACKFILL_DAYS = 10` after its listing date, so `needs_resolution` returned `False` and the fix
could never reach it. Repaired by fetching the price through the *fixed* `client.listing_prices` path
on the box (NSE-authoritative, not a hand-typed number) and upserting via `ParquetRepository`, then
re-reading from disk to confirm persistence. No code change, no window widening — the 10-day bound
stays as-is, since with the parser fixed a genuine listing now resolves on day 0–1.

**Final state — zero stranded listings.** Every record carrying a `listing_date` now carries prices;
the project's own strand detector agrees: `run_heartbeat.py --data-dir data` →
`[OK] Listing resolution - no stranded listings`. The four remaining price-less rows (`manipalhos`,
`mvelectro`, `jnpr`, `ardee`) all have `listing_date = None` — genuinely not yet listed per NSE's own
feed, correctly `pending` rather than stuck.

**Deploy note:** `/opt/ipo` on the VM is not a git clone — deployment is `scp` of changed files (the
DP-1 precedent). This fix touches two files (`src/ipo/data/sources/nse.py`,
`src/ipo/data/ingest/live.py`). No service restart needed: `ipo-ingest.service` is a oneshot that
spawns a fresh interpreter each cycle, and neither long-running unit (`ipo-vm-api`, `ipo-telegram-bot`)
calls these functions.

---

## 6. NSE holiday calendar expires 2026-12-31 — dated maintenance item, already flagged

**Status:** open, **not yet due but on a hard clock**. Surfaced by the heartbeat during the item-5
deploy (2026-08-03). Not a defect — the detector is working exactly as designed; this is the annual
action that detector exists to demand.

**Finding:** `NSE_TRADING_HOLIDAYS` ([`core/constants.py:46`](../../src/ipo/core/constants.py:46))
covers **2024–2026 only**. `run_heartbeat.py` currently reports:

```
[STALE  ] holiday calendar - covered only through 2026; add the next year's NSE circular
          (published each December)
```

The staleness check ([`review_due`](../../src/ipo/core/calendar.py:71)) fires once
`today.year >= latest_covered_year()`, so it has been true since 2026 began — deliberately early, to
give a full year of warning before the set actually runs out on **2027-01-01**.

**Degradation if missed — silent, and already demonstrable.** `is_trading_day` treats "not in the
set" as a trading day, so every unloaded 2027 holiday silently becomes a trading day. Verified today:

```python
is_trading_day(date(2027, 1, 26))  # Republic Day, a fixed-date NSE holiday
# -> True   (wrong; will be False once the 2027 circular is loaded)
```

**Blast radius is small and the error direction is safe — worth knowing before anyone panics.** The
only consumer is [`service/lifecycle.py:45`](../../src/ipo/service/lifecycle.py:45), which uses
`next_trading_day` for the overdue-strand grace buffer (finding-④'s T+3 + 2 trading days). With a
holiday missing, the buffer elapses in fewer real days, so the failure mode is a **premature/false
"listing overdue" flag**, never a missed one. **The scoring path is unaffected** — verdict features
are date-level (`book_closed = asof_date >= close_date`), not trading-day-level, so no probability or
verdict can move. Nothing else in `src/` calls the trading-day helpers.

**Fix (annual, ~10 minutes):** when NSE publishes the 2027 trading-holiday circular (each December),
append the 2027 weekday holidays to `NSE_TRADING_HOLIDAYS` and update the `Covers 2024-2026` comment.
Weekends are handled separately in `core/calendar.py`, so only weekday holidays need adding.

**Explicitly NOT an issue (so nobody chases it next time):** `run_heartbeat.py` on the VM also prints
`[MISSING]` for `vix.csv`, `nifty.csv` and `mainboard_ipos.csv`, and exits with
`result: ERROR - a required artifact is MISSING`. That is expected on the VM: those are local
backfill/calibration artifacts belonging to the operator's machine, and the VM's role is live ingest
only. The heartbeat script is written for the local repo, not the data plane. Pre-existing and
unrelated to any deploy.

---

## 7. App never shows the actual bidding open/close dates

**Status:** found, not yet fixed. Data is present and correct — this is purely a display gap.

**Finding:** the bidding window is one of the most basic facts about an IPO ("when can I apply?"),
and the app never states it outright. `open_date`/`close_date` are fetched and typed
([`api/types.ts:25`](../../src/ipo/apps/pwa/src/api/types.ts:25)) and are used heavily for *logic* —
routing rows between Live/Upcoming/History, `book_closed`, sorting — but are almost never *rendered*:

- **Detail screen — no dates at all.** `Detail.tsx` contains zero references to `open_date`,
  `close_date`, or `listing_date`, and no date formatter. The header renders only
  `{segment} · Issue {size} · Band {band}`
  ([`Detail.tsx:336`](../../src/ipo/apps/pwa/src/screens/Detail.tsx:336)) — matching the live
  screenshot: `mainboard · Issue — · Band ₹151–152`. The one screen dedicated to a single IPO never
  says when its book opens or closes.
- **Live / Upcoming — relative only, never absolute.** `opensLabel`
  ([`Upcoming.tsx:20`](../../src/ipo/apps/pwa/src/screens/Upcoming.tsx:20)) renders `opens in 5d` /
  `Open now` / `—`; Live's empty-state sentence uses `fmtOpen(nextUp.open_date)` for the *next* IPO
  only. So a user can see "Open now" without ever learning the closing date — the single most
  decision-relevant date, since the verdict itself only lands at close.
- **Allotment — the sole place a real date appears:** `closed {fmtDate(row.close_date)}` +
  `listed {fmtDate(...)}` ([`Allotment.tsx:54`](../../src/ipo/apps/pwa/src/screens/Allotment.tsx:54)),
  i.e. only *after* the window has already passed and it's too late to act on.

**Effect:** the app can tell a user an IPO is "Open now" and give it an APPLY verdict without ever
telling them the deadline to act on it.

**Fix direction (not started):** render the bidding window explicitly — at minimum on Detail (a
"Bidding: 22 Jul – 24 Jul" line in the hero meta, alongside segment/issue/band), and ideally add the
close date to Live rows so an open IPO always shows its deadline. `Allotment.tsx`'s `fmtDate` is the
existing formatter to reuse/lift rather than writing a fourth one — note it currently uses `en-IN`
`day/month`, and any new date/time rendering should also settle the 12h-IST convention in item 2.
Pairs naturally with item 4 (UI copy pass) if that's done as one sweep.

---

## 8. Close-day countdown rolls over to "23h left" after the 17:00 IST cutoff has passed

**Status:** found, not yet fixed. **Highest user-impact item in this doc** — it actively tells the
user they can still act when they cannot.

**Symptom (observed live, 2026-08-03 at 17:22 IST):** the Live banner read

> ⏱ **2 IPOs close today** — place bids before 17:00 IST · **23h 37m** left

The 17:00 IST cutoff had passed 22 minutes earlier. Instead of saying bidding had closed, the
countdown had silently rolled forward to *tomorrow's* 17:00 and offered a fresh ~24 hours. Both rows
(MV Electrosystems, Juniper Green Energy) still showed `CLOSES TODAY`, one carrying an `APPLY`
verdict at 94% — i.e. the app was recommending an action it implied there was a full day left to take.

**Root cause:** [`closeCountdown`](../../src/ipo/apps/pwa/src/screens/Live.tsx:20) is written as a
generic "time until the next occurrence of 17:00", not "time until *this book* closes":

```ts
const t = new Date(istNow)
t.setHours(17, 0, 0, 0)
if (t <= istNow) t.setDate(t.getDate() + 1)   // <-- rolls to tomorrow once 17:00 passes
```

That roll-forward is right for a recurring daily alarm and wrong here: these IPOs close *today*, so
after 17:00 there is no next 17:00 for them. 17:22 → next-day 17:00 is 23h38m, exactly the number on
screen. The countdown is also the only element that knows about 17:00 at all — the banner's
`place bids before 17:00 IST` text is static, and the row filter driving it
([`Live.tsx:219`](../../src/ipo/apps/pwa/src/screens/Live.tsx:219)) uses
[`statusLabel`](../../src/ipo/apps/pwa/src/status.ts:17), whose `closesToday` is a pure **date**
comparison (`+close === +t`) that stays true until midnight.

**Deliberately NOT a bug in the engine.** `book_closed` is date-level by design (`asof_date >=
close_date`), and `_CLOSE_EOD_HOUR = 18` is only a date-anchoring device — V3-7 established that the
cutoff *hour* has zero effect on any feature or probability, and that finding stands. So verdicts are
correct; the defect is confined to what the UI tells the user about time remaining. Any fix should
stay on the display side and must not introduce an intraday input to scoring.

**Fix direction (not started):** make the countdown close-day-aware rather than clock-generic —
clamp at zero instead of rolling forward, and once past 17:00 IST on the close day switch the banner
to a closed state ("bidding closed — verdict lands after the book settles" or similar) rather than
showing a countdown at all. Decide alongside it whether the row chip should still read `CLOSES TODAY`
after 17:00 or flip to something like `CLOSED TODAY` / `BIDDING CLOSED` — note `statusLabel` is
shared (Live, History, alert relevance in `alerts.ts`), and its `live`/`closesToday` flags feed
retention logic, so a change there needs checking against those consumers rather than being edited in
place. Ties into item 2 (the 12h-IST convention) since this is another IST-clock surface.

---

## 9. Upcoming: anchor day shows "disclosed" instead of the date — and is computed on calendar days

**Status:** found, not yet fixed. **Two defects in one function** — the reported display gap, plus a
correctness bug found while diagnosing it.

### 9a — reported: the anchor date is never shown

Observed live (2026-08-03): Upcoming's anchor column reads `anchor day: disclosed` for MV
Electrosystems and Juniper Green, and `anchor day: TOMORROW ★` for Ardee — never an actual date.
[`anchorLabel`](../../src/ipo/apps/pwa/src/screens/Upcoming.tsx:30) only ever emits relative/state
words:

```ts
if (days === 1) return { text: 'TOMORROW ★', ... }
if (days > 1)   return { text: `in ${days}d`, ... }
return { text: 'disclosed', ... }        // <-- any anchor day at/before today
```

So once the anchor day arrives or passes it collapses to the state word `disclosed`, and the date is
gone. Same root pattern as **item 7** — `opensLabel` on the same screen is identical (`opens in 2d` /
`Open now` / `—`, never a date), so the Upcoming *calendar* screen shows no calendar dates at all.
Should be fixed together with item 7 as one pass.

### 9b — found while diagnosing: anchor day uses calendar days, contradicting its own comment

[`Upcoming.tsx:29-32`](../../src/ipo/apps/pwa/src/screens/Upcoming.tsx:29):

```ts
// Anchor allotment is disclosed ~1 trading day before the issue opens.
const anchor = new Date(+midnight(row.open_date) - DAY)   // <-- 1 CALENDAR day
```

The comment says *trading* day; the code subtracts one *calendar* day. Verified:

| Open date | Computed anchor day | Correct? |
|---|---|---|
| Wed 2026-08-05 | Tue 2026-08-04 | ✅ |
| **Mon 2026-08-10** | **Sun 2026-08-09** | ❌ non-trading day (should be Fri 08-07) |

A Monday open is common, so this recurs; NSE holidays are ignored entirely too, so the error can run
1–3 days. It also drives the starred `TOMORROW ★` call-to-attention, meaning the app can point at a
Sunday, or say "TOMORROW" on the wrong day.

**Constraint worth knowing before fixing:** the frontend has **no** trading-day or holiday awareness
— `NSE_TRADING_HOLIDAYS` and the `is_trading_day`/`next_trading_day` helpers are Python-only
([`core/constants.py`](../../src/ipo/core/constants.py:46), [`core/calendar.py`](../../src/ipo/core/calendar.py:23)),
with nothing equivalent in TS (grep-confirmed). So a correct fix needs either the anchor day computed
server-side and served as a field, or the trading-day/holiday set exposed to the client — not a
one-line edit. Serving it computed is likely cleaner: it reuses the already-tested Python calendar,
keeps one holiday source of truth, and avoids a second calendar drifting from the first. Note this
also inherits **item 6** (the holiday set expiring after 2026).

**Not a defect (so it isn't chased):** the `—` in STRUCTURE PREVIEW, VALUATION, and `mainboard · —`
on this screen is honest degradation by design, not missing data. Live NSE ingest has no official
feed for anchor quality, valuation or OFS, so those stay `None` deliberately — see the
[`live.py`](../../src/ipo/data/ingest/live.py:1) module docstring. They populate only for
backfilled/enhanced historical records.

---

## 10. Full UI text & wording sweep — DO THIS LAST

**Status:** open. **Deliberately sequenced last** — this is the consolidating pass, and it should run
only after the functional items land, because several of them change what the UI needs to say.

**Why last, concretely.** Item 8 introduces a new closed/expired banner state, item 9b may move the
anchor day to a served field, item 7 adds date lines that don't exist yet, and item 1 changes what an
InvIT/REIT row displays. Doing the copy pass first would mean rewriting the same strings twice, and
worse, wording a state that is about to change. Fix behaviour → then make it read well.

**Absorbs these already-logged display items** — do them inside this sweep rather than piecemeal, so
the whole app ends up in one voice:

| Item | What it covers |
|---|---|
| **2** | 12h-IST time format; `SeriesChart.tsx` 24h + missing timezone pin |
| **4** | Technical names leaking into text (`INSUFFICIENT_SIGNAL: missing qib_sub`, `P=75%`, raw factor names) |
| **7** | Bidding open/close dates never rendered |
| **9a** | Anchor day shown as `disclosed` instead of a date; `opensLabel` likewise |

**Additional candidates found in a first scan** (not exhaustive — the sweep should re-scan; 23 files
across `screens/` + `components/`):

- **Column headers read as internal vocabulary**: `Grounded reason`
  ([`Live.tsx:256`](../../src/ipo/apps/pwa/src/screens/Live.tsx:256)), `Structure preview` /
  `Valuation` ([`Upcoming.tsx:86`](../../src/ipo/apps/pwa/src/screens/Upcoming.tsx:86)), `Prob.`
  ([`Live.tsx:254`](../../src/ipo/apps/pwa/src/screens/Live.tsx:254) — abbreviated). Rendered
  uppercase by `.lhead` CSS, which amplifies the jargon feel.
- **Truncated verdict label** `INSUFF.`
  ([`Detail.tsx:14`](../../src/ipo/apps/pwa/src/screens/Detail.tsx:14) and `:331`) — an abbreviation
  of an internal enum, shown as a headline badge.
- **Sidebar engine status is engineering-facing**: `Engine online` /
  `calibrator · gate passed` / `recalibrated 8×`
  ([`Sidebar.tsx:68-72`](../../src/ipo/apps/pwa/src/components/Sidebar.tsx:68)) — accurate, but
  written for whoever built the calibrator.
- **`RELIABILITY GATE PASSED`** badge ([`Detail.tsx:343`](../../src/ipo/apps/pwa/src/screens/Detail.tsx:343))
  — its tooltip is genuinely good plain English; the badge itself isn't.
- Sweep should also cover empty states, tooltips, and error/degraded copy, which weren't scanned here.

**Guardrails for whoever does it.** (1) **Copy-only** — this must not change behaviour, thresholds, or
which state is shown; if a wording change seems to require a logic change, that's a separate item.
(2) **Do not soften honest uncertainty.** Several of these strings are deliberately blunt about what
the app does and doesn't know — the abstention text, the "no number until the gate passes" rule, the
`—` for absent fields. Make them *plainer*, never vaguer or more confident; the honesty is the
product. (3) Verdict words `APPLY`/`MARGINAL`/`SKIP` are the product's vocabulary — likely keep.
(4) Tone/wording is the operator's call, so agree the voice on a couple of examples before rewriting
23 files.

---
