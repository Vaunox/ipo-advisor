# Allotment-weighted realized benchmark

*Research, quarantined to `research/`. A measurement, not a model change — reads the frozen
calibrator's existing APPLY verdicts and re-weights the already-published PROJECT_LOG §4.2
benchmark by retail allotment probability. Nothing under `model/`, `calibration/`, `features/`,
`core/`, `models/`, or `config/` is touched; proof below.*

Companion files: [`allotment_weighted_benchmark.py`](allotment_weighted_benchmark.py) (the harness,
reruns to these exact numbers — seeded bootstrap) and
[`allotment_weighted_audit.csv`](allotment_weighted_audit.csv) (all 298 OOS rows, every field this
report's numbers are built from).

---

## 1. The flaw being corrected

§4.2's "APPLY precision" is **equal-weighted per IPO** — it assumes a retail applicant *receives*
every IPO a strategy selects. In India's retail IPO lottery they don't: allotment probability runs
**inversely to quality**. A hot IPO is a lottery with long odds; a lukewarm one allots in full. So
the *realized* experience of a retail investor following any strategy is systematically diluted
toward the duds they're certain to win and starved of the winners they rarely do. None of the
published 69%/84%/84% numbers reflect this. This report computes what a retail investor applying
the **minimum 1 lot** to every IPO a strategy selects actually gets, allotment-weighted.

## 2. Stage-1 finding, carried forward: the equal-weighted anchor is 298/191, not 233/153

The brief's §4.2 table (233/153 OOS, 69.1%/84.3%/83.7%) is the **pre-expansion** snapshot.
`data/backfill/mainboard_ipos.csv` was extended 293→358 records on 2026-07-04 (own changelog: *"OOS
233→298 ... gate re-passed ... APPLY-prec 0.848"*). The CSV has been byte-identical since (git-diff
proven against the commit that published §4.2); only later byte-equality-proven config-lift
refactors (F-1/F-3, unrelated constants moved into config with identical defaults) touched the
scoring path in between. This harness reproduces the *current* walk-forward exactly — N=298,
model_apply N=191, precision 84.8%, matching the changelog's recorded 0.848 exactly — confirming
it's wired to the live code, not a stale copy. **Operator-approved: 298/191 is the anchor used
throughout.** The §4.2 doc text itself is deliberately left uncorrected on this branch (separate
small commit, kept off the quarantined research branch, per instruction).

## 3. Assumptions (stated loudly)

1. **`p_allot` is a proxy for a whole-lot lottery**, not a measured ratio. It assumes every retail
   applicant bids exactly one minimum lot. Where this is wrong, it is wrong in the *safe* direction:
   real applicants average more than one lot (evidence in §5), so both proxies here understate true
   odds — never overstate them.
2. **One application round, one lot, no repeat/multiple-account bidding** is modeled.
3. **298 IPOs (191/296/298 per strategy subset) is a small sample.** Bootstrap 95% CIs are reported
   on every headline allotment-weighted number and are wide, especially on the 5-vs-5 paired
   disagreement (§7), where no CI is shown at all — see why there.
4. **The net-of-cost label is reused verbatim**, never redefined (`label.py::net_listing_return` /
   `is_positive`, unmodified). It already amortizes the flat ₹15.34 DP charge over a nominal ₹15,000
   application (not the issuer's exact lot size) — the existing "one retail ticket" unit, inherited
   as-is rather than recomputed against a different lot-size basis.
5. **`p_allot`/`p_allot_alt` are config knobs** (`_K_SENSITIVITY = 1.70` and the underlying
   `retail_allotment_odds` import), not hardcoded arithmetic duplicated in two places.
6. **Missing `retail_sub` is excluded, never defaulted.** On the current 298-row OOS set this
   triggers zero times (confirmed below) — but the exclusion path is implemented and counted per
   strategy regardless, since a future data refresh could reintroduce gaps.

## 4. Allotment model

```
p_allot = min(1.0, k / retail_sub)   for retail_sub > 0
p_allot = None                       for retail_sub missing/non-positive  →  EXCLUDED, counted
```

Equivalent to the originally-specified two-branch form (`1.0` if `retail_sub < 1`, else
`min(1, 1/retail_sub)`) for any `k ≥ 1`: at `retail_sub < 1`, `k/retail_sub > 1`, so it clamps to
1.0 regardless — one formula, same behavior. `retail_sub` is confirmed as the **retail-category**
NSE subscription multiple (`IPORecord.retail_sub`, parsed from NSE's "Retail Individual Investors"
row), not overall or QIB.

**`retail_sub` coverage on the 298-row OOS set: 298/298 present, 0 excluded.** Distribution: min
0.064, median 6.29, max 246.9; 37/298 (12%) undersubscribed (`p_allot = 1.0`).

**Primary proxy (k=1.0)** is not reimplemented — it's a direct import of the already-shipped,
already-tested display-only estimate: `service.allotment.retail_allotment_odds`.

**Sensitivity companion (k=1.70)** reuses an existing, honestly-caveated empirical finding rather
than inventing a new one — PROJECT_LOG §4.8 back-checked `1/retail_sub` against two real,
registrar-published basis-of-allotment ratios:

| IPO | `retail_sub` | proxy `1/retail_sub` | actual allotment | k = actual÷proxy |
|---|---|---|---|---|
| Tata Technologies (2023) | 16.5× | 6.1% | 12.05% (10/83 apps) | 1.99 |
| Bajaj Housing Finance (2024) | 7.04× | 14.2% | 20.0% (1 in 5) | 1.41 |
| | | | **mean k ≈ 1.70** | |

Direction: real applicants average >1 lot each, so applicant-count-based odds are *better* than the
quantity-based `1/retail_sub` proxy — **the primary proxy is a conservative floor**, and k=1.7 is
its realistic *upper companion*, per instruction — shown only to demonstrate the headline isn't an
artifact of the base proxy choice, **never presented as more correct** (n=2, not tuned).

## 5. The 4-strategy panel

*N used = N selected minus missing-`retail_sub` exclusions (0 for every strategy here). Equal-
weighted rate is the §4.2-style anchor (Wilson CI). All bootstrap CIs: 2000 resamples, seed
20260805, IPO-level resampling with replacement — rerunning the script reproduces every number
below exactly. Column headers carry each strategy's ESS (Kish effective sample size) so no weighted
figure below is read without seeing how thin the effective sample behind it actually is.*

| Metric | Model APPLY (ESS=75.1) | Apply-to-all (ESS=142.8) | QIB > 1× (ESS=141.1) | Top-N-by-QIB (ESS=70.9) |
|---|---:|---:|---:|---:|
| N selected / used | 191 / 191 | 298 / 298 | 296 / 296 | 191 / 191 |
| **Equal-weighted rate (anchor)** | 84.8% [79.0,89.2] | 69.8% [64.4,74.7] | 69.9% [64.5,74.9] | 85.3% [79.6,89.7] |
| Gettability: Σp_allot | 26.35 | 101.29 | 99.29 | 29.19 |
| Gettability: mean p_allot | 0.138 | 0.340 | 0.335 | 0.153 |
| IPOs carrying 50% of Σp_allot | 28 of 191 | 52 of 298 | 52 of 296 | 25 of 191 |
| **[QUALITY] Allotment-weighted realized rate (net)** | **81.5% [71.4,89.6]** | **52.7% [44.7,61.1]** | **52.8% [44.7,61.4]** | **79.3% [68.7,89.4]** |
| Allotment-weighted mean net return/lot | 19.1% [15.2,23.3] | 5.0% [3.0,7.2] | 4.7% [2.8,6.7] | 17.1% [13.1,21.4] |
| Allotment-weighted mean gross return/lot | 19.3% | 5.2% | 5.0% | 17.3% |
| **[MONEY] Realized net return / application attempt** | **2.6% [2.0,3.3]** | **1.7% [1.0,2.4]** | **1.6% [0.9,2.3]** | **2.6% [2.0,3.3]** |
| Realized gross return / application attempt | 2.7% | 1.8% | 1.7% | 2.6% |
| Losers (of N used) | 29 | 90 | 89 | 28 |
| Weighted avg net loss (among losers) | -6.5% | -5.8% | -5.9% | -7.3% |
| Weighted avg gross loss (among losers) | -6.3% | -5.6% | -5.7% | -7.1% |
| **[k=1.7 sensitivity] Σp_allot** | 42.45 | 132.63 | 130.63 | 45.53 |
| [k=1.7] weighted realized rate | 81.6% | 54.9% | 55.0% | 80.1% |
| [k=1.7] weighted net return/lot | 19.4% | 6.0% | 5.8% | 17.9% |

**Reading the CIs on the two headline rows — this is the finding, read literally, not by eye:**
- **QUALITY row (realized positive rate):** Model 81.5% [71.4,89.6] vs Apply-to-all 52.7%
  [44.7,61.1] — **CIs do not overlap at all**. A real, large separation.
- **MONEY row (net return per application attempt):** Model 2.6% [2.0,3.3] vs Apply-to-all 1.7%
  [1.0,2.4] — the two CIs overlap narrowly (2.0-2.4%), but each point estimate sits outside the
  other's band (2.6% is above Apply-to-all's 2.4% ceiling; 1.7% is below Model's 2.0% floor). Same
  pattern vs QIB>1× (1.6% [0.9,2.3]). **Real, but modest** — call it ~0.9-1.0pp, not the 29pp the
  quality row shows.
- **Model vs Top-N-by-QIB, MONEY row: 2.6% [2.0,3.3] vs 2.6% [2.0,3.3] — identical to the decimal,
  identical CI.** This is a tie by any reading, not a near-tie.

**Reading the effective-N column (requested addition 1).** The under-subscribed IPOs (37/298,
`p_allot=1.0`) dominate the unselective strategies' weighted average: Apply-to-all's 298 IPOs carry
only **ESS≈142.8** "equivalent independent" weight, and just **52 IPOs supply half of it**. The
selective strategies concentrate weight even further — Model APPLY's 191 picks carry only
**ESS≈75.1**, with **28 IPOs supplying half the weight**. None of the four headline weighted numbers
rest on a handful of IPOs (the smallest ESS, 70.9, is still a fifth of its N), but the selective
strategies' realized numbers are genuinely thinner than their N=191 suggests — worth reading the CIs
literally rather than the point estimate alone.

## 6. What this actually shows — two lenses, not one

There are two different questions in this benchmark, and they give two different-sized answers.
Both are reported with equal prominence below — neither is the headline on its own.

**Lens 1 — QUALITY: of the lots you actually get allotted, how often do they list positive?**
Selectivity's edge here is large and clearly outside the noise: Model 81.5% [71.4,89.6] and
Top-N-by-QIB 79.3% [68.7,89.4] vs Apply-to-all 52.7% [44.7,61.1] and QIB>1× 52.8% [44.7,61.4] — a
~27-29pp gap, non-overlapping CIs. Selectivity concentrates what you win into IPOs that turn out to
list positive far more often than an unselective strategy's realized (not equal-weighted) mix does.

**Lens 2 — MONEY: how much do you actually make per application, in expectation?** Here the edge is
real but modest: Model 2.6% [2.0,3.3] and Top-N-by-QIB 2.6% [2.0,3.3] vs Apply-to-all 1.7% [1.0,2.4]
and QIB>1× 1.6% [0.9,2.3] — roughly **0.9-1.0 percentage points**, not 27-29. The two strategies'
CIs overlap at the margins, but each point estimate sits outside the other's band, so this is a
real, if modest, edge — not nothing, and not the size Lens 1 suggests either.

**Why the two lenses disagree — the same allotment mechanic that makes selectivity look great on
Lens 1 caps how much it can show up on Lens 2.** The very reason apply-to-all's *quality* looks so
bad realized (its winners rarely get allotted at all) is also why a hit-rate difference doesn't
translate one-for-one into a return difference: the small `p_allot` on winning IPOs limits how much
euro/rupee weight ANY strategy's wins can carry, selective or not. A strategy that only improves
which duds you avoid, without also getting a bigger allotment on its winners, gains a lot on Lens 1
and comparatively little on Lens 2.

**The explicit conclusion: allotment-weighting improves what you're allotted, not primarily what
you earn — and the model-vs-QIB-rule tie holds on the lens that matters for "should I use the
model."** Model ties Top-N-by-QIB exactly on the money lens (2.6% vs 2.6%, identical CI [2.0,3.3]
both) and is statistically indistinguishable on the quality lens too (overlapping CIs, 81.5% vs
79.3%). §4.2's finding stands, sharpened rather than overturned: **the model's value is calibration
and honest abstention (knowing when NOT to say APPLY), not incremental return over a simple QIB
threshold** — this benchmark does not find a returns edge for the model over the QIB rule on either
lens. Its edge over *unselective* baselines (apply-to-all, QIB>1x) is real on both lenses, large on
quality and modest-but-real on money.

**Costs, secondary observation.** Gross vs net per-lot returns differ by only ~0.2-0.3pp for the
selective strategies, but for the unselective ones gross-to-net erodes a larger *relative* share of
a much thinner margin (Apply-to-all: 5.2%→5.0% gross-to-net on already the smallest per-lot return
of the four).

## 7. Paired disagreement — model APPLY vs top-N-by-QIB (requested addition 2)

Extending §4.2's paired analysis (win/loss counts via the unmodified `mcnemar`) with the allotment
view, on the IPOs where the two selectors disagree:

| | Model-only picks | QIB-rule-only picks |
|---|---:|---:|
| N | 5 | 5 |
| Equal-weighted (W/L) | 2W / 3L | 3W / 2L |
| Gettability: Σp_allot | 0.71 | 3.54 |
| Gettability: mean p_allot | 0.141 | 0.709 |
| Allotment-weighted realized rate | 48.1% | 57.1% |
| Allotment-weighted mean net return/lot | **+2.6%** | **-1.1%** |

**No bootstrap CI is shown here, deliberately** — a 5-point bootstrap doesn't carry real
information, and printing one would look more precise than it is. This is reported directionally
only, per rule 7 (prove, don't assert): the numbers themselves *are* the finding, with the caveat
attached.

**Does this separate the model as finding winners that are also more gettable?** No — if anything
the opposite. The model's 5 unique picks are *harder* to get allotted (mean p_allot 0.141, i.e. a
typical ~14% shot) than the QIB rule's 5 unique picks (mean p_allot 0.709, a typical ~71% shot) —
consistent with the model's incremental picks skewing toward more oversubscribed, more
QIB-conviction names. What separates them is what happens *conditional on getting allotted*: the
model's harder-to-get picks pay off with a positive weighted net return (+2.6%), while the QIB
rule's easier-to-get uniques pay off negative (-1.1%) once weighted by their (higher) allotment
odds — i.e., on this thin slice, the QIB rule's extra picks over the model tend to be easy-to-get
but weak/negative payers. **At n=5 per side this is not evidence of a real edge — it is exactly
"the tie holds, and here is what a peek under it looks like."** The equal-weighted tie from §4.2 is
not contradicted; this is far too small a slice to overturn it.

**Watch-item:** re-run this specific view as the v3-DP forward recorder banks more IPOs. n=5 per
side is what's available today; it is not large enough to confirm or rule out a real effect, only
to note the direction. This is the one place in the report where more data (not a different method)
would change how much weight the result deserves.

## 8. What this does and does not prove

**Does prove:**
- The equal-weighted APPLY-precision story materially overstates what a real retail applicant
  realizes, for the *unselective* strategies specifically (Apply-to-all, QIB>1×) — a ~17pp gap
  between equal-weighted and allotment-weighted realized rate for both.
- Selective strategies (Model APPLY, Top-N-by-QIB) are far less exposed to this correction — their
  realized rate stays within a few points of their equal-weighted rate — because they already
  concentrate on names retail actually struggles to win, so there's less "phantom" precision to
  strip out.
- The model-vs-QIB-rule tie (§4.2's central finding) is robust to allotment-weighting: realized
  per-attempt return is identical to one decimal (2.6% vs 2.6%).
- The headline direction is not an artifact of the specific proxy: the k=1.7 sensitivity variant
  moves every number by only 1-2pp and never changes which strategy leads.

**Does not prove:**
- That `1/retail_sub` (or `1.7/retail_sub`) is the *true* allotment probability — both remain
  proxies for a whole-lot lottery, back-checked against only 2 real historical ratios.
- That the model finds "more gettable" winners than the QIB rule — the one paired-disagreement
  test built for exactly this question runs on only 5 IPOs per side and does not support that claim
  (if anything, directionally the opposite on gettability, though favorable on realized return —
  far too thin to call either way).
- Anything about repeat applications, multiple accounts/UPI-ID bidding, or family-pooled
  applications — out of scope by the stated model.
- That these realized numbers would hold on a differently-sized or future OOS set — 298 (and the
  191/296 subsets) remains a small sample; every CI above should be read, not just the point
  estimate.

## 9. Byte-identity proof (rule 1)

```
git status --short           → only research/allotment_weighted_benchmark.py (+audit.csv), untracked
git diff --stat -- src/ipo/model/ src/ipo/calibration/ src/ipo/features/ src/ipo/core/ models/ config/
                              → empty (nothing touched)
pytest (full suite)          → 624 passed, unchanged
```

## 10. Per-IPO audit table

Full table (298 rows, every field every number above is built from): `allotment_weighted_audit.csv`
— `ipo_id, listing_date, label, net_return, gross_return, qib, model_prob, retail_sub, p_allot_k1,
p_allot_k1.7, in_model_apply, in_apply_all, in_qib_gt_1x, in_top_n_qib`. Representative sample
(first 3 by listing date, and the 5 model-only / 5 QIB-only disagreement rows in full):

| ipo_id | listing_date | label | net_return | retail_sub | p_allot | in_model_apply | in_top_n_qib |
|---|---|---|---:|---:|---:|:---:|:---:|
| UTIAMC | 2020-10-12 | 0 | -9.9% | 2.32 | 0.431 | – | – |
| MAZDOCK | 2020-10-12 | 1 | +48.0% | 35.63 | 0.028 | ✅ | ✅ |
| GLAND | 2020-11-20 | 1 | +13.8% | 0.24 | 1.000 | – | – |

*(the 5+5 disagreement-set rows are identified in the CSV via `in_model_apply=1,in_top_n_qib=0` and
the reverse — omitted here for length; every figure in §7 traces to exactly those 10 rows.)*

---

**PAUSING before merge**, per the mandatory cadence. Everything above is on branch
`research-allotment-weighted-benchmark`, nothing merged, nothing under a protected path touched, the
§4.2 doc correction deliberately withheld from this branch as instructed.
