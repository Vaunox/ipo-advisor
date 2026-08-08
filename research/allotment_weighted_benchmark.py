"""Allotment-weighted realized benchmark (research, quarantined — CC_TASK_allotment_weighted).

READS the frozen model's existing APPLY verdicts and RE-WEIGHTS the already-published §4.2
equal-weighted benchmark by retail allotment probability. This is a measurement, not a model
change: nothing here retrains, retunes, or touches ``model/``, ``calibration/``, ``features/``,
``core/``, ``models/`` or ``config/`` — it only reads their outputs via the SAME unmodified
functions ``research/run_total_only_regime_check.py`` already uses (``load_oos_rows``,
``select_methods``, ``mcnemar``, ``wilson_ci``), plus the already-shipped, already-tested
display-only retail-allotment-odds proxy (``service.allotment.retail_allotment_odds``, v2 A3).

THE FLAW THIS CORRECTS: equal-weighted per-IPO precision assumes a retail applicant *receives*
every IPO a strategy selects. In the Indian retail lottery they don't — allotment probability is
inversely related to quality (good IPOs are oversubscribed lotteries with low odds; weak ones are
near-fully allotted). A strategy's REALIZED outcome is what you get weighted by what you actually
win, not the equal-weighted rate over every IPO you merely applied to.

STAGE-1 FINDING (see the paused report): the brief's §4.2 table (233/153 OOS, 69.1/84.3/83.7%) is
the PRE-EXPANSION snapshot. The dataset was expanded 293->358 records on 2026-07-04 (PROJECT_LOG
§4.1 changelog: "OOS 233->298"), gate re-passed. The CSV is byte-identical since that expansion
(git-diff proven against the commit that published §4.2), and this harness reproduces the CURRENT
walk-forward exactly: N=298, model_apply N=191, precision 84.8% — matching the changelog's
recorded 0.848 exactly. 298/191 is used throughout as the equal-weighted anchor, operator-approved.
The §4.2 doc correction itself is deliberately NOT made on this branch (separate small commit, kept
off the quarantined research branch).

ALLOTMENT MODEL (config-driven, exactly the approved spec):
    p_allot = min(1.0, k / retail_sub)   for retail_sub > 0
    p_allot = None                       for retail_sub missing/non-positive (EXCLUDED, counted)
Equivalent to the two-branch spec: at retail_sub < 1, k/retail_sub > 1 for any k >= 1, so it
clamps to 1.0 — the same "fully allotted when undersubscribed" outcome, one formula. Missing
retail_sub is never silently defaulted to 0 or 1.
k=1.0 (default, PRIMARY) is literally ``service.allotment.retail_allotment_odds`` — reused, not
reimplemented. k=1.7 (SENSITIVITY companion) reuses the existing, honestly-caveated empirical
back-check in PROJECT_LOG §4.8 / tests/fixtures/retail_allotment_ratios.json (n=2 real registrar
basis-of-allotment ratios: Tata Technologies k=1.99, Bajaj Housing Finance k=1.41, mean k~1.70) —
NOT re-derived, NOT tuned. Both proxies model a whole-lot lottery (min-lot retail application), and
both only ever LIFT the primary proxy (k>=1 always raises or holds p_allot) — the k=1.7 variant is
a realistic-floor's upper companion, never presented as "more correct."

Usage: PYTHONPATH=src python research/allotment_weighted_benchmark.py
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ipo.calibration.benchmark import BenchRow, load_oos_rows, mcnemar, select_methods, wilson_ci
from ipo.calibration.dataset import load_records_from_csv
from ipo.core.config import load_config
from ipo.core.types import IPORecord
from ipo.model.scorer import WeightedScorer
from ipo.service.allotment import retail_allotment_odds

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CSV = _REPO_ROOT / "data" / "backfill" / "mainboard_ipos.csv"

_K_SENSITIVITY = 1.70  # PROJECT_LOG §4.8 empirical mean (n=2), NOT tuned here
_BOOTSTRAP_N = 2000
_BOOTSTRAP_SEED = 20260805  # fixed for reproducibility — same seed reruns to the same CI

_STRATEGIES = ("model_apply", "apply_all", "qib_gt_1x", "top_n_qib")  # the 4 named in the task


# --- row assembly ------------------------------------------------------------------------------


@dataclass(frozen=True)
class AllotmentRow:
    """One OOS IPO extended with retail_sub, gross return, and both allotment-probability proxies.

    Everything except ``retail_sub``/``gross_return``/``p_allot``/``p_allot_alt`` is copied
    verbatim off the unmodified ``BenchRow`` (same net_return/label/model_prob/qib the equal-
    weighted anchor already uses) — this row only ADDS fields, never recomputes an existing one.
    """

    ipo_id: str
    listing_date: date
    label: int
    net_return: float
    gross_return: float
    qib: float
    model_prob: float
    retail_sub: float | None
    p_allot: float | None  # k=1.0, == retail_allotment_odds(retail_sub) — the shipped proxy
    p_allot_alt: float | None  # k=1.7 sensitivity companion


def _p_allot_with_k(retail_sub: float | None, k: float) -> float | None:
    """Same shape as ``retail_allotment_odds`` (None on missing/non-positive), generalized to k."""
    if retail_sub is None or retail_sub <= 0.0:
        return None
    return min(1.0, k / retail_sub)


def build_allotment_rows(
    rows: list[BenchRow], records_by_id: dict[str, IPORecord]
) -> list[AllotmentRow]:
    """Extend the UNMODIFIED benchmark rows with retail_sub/gross/p_allot.

    Excludes nothing here: exclusion (missing retail_sub -> p_allot is None) happens at the METRIC
    layer, never silently, so every OOS row survives into the audit table with its raw retail_sub
    visible (or absent).
    """
    out: list[AllotmentRow] = []
    for r in rows:
        rec = records_by_id[r.ipo_id]
        assert rec.listing_open is not None, f"{r.ipo_id}: load_oos_rows guarantees a listing price"
        gross = (rec.listing_open - rec.issue_price) / rec.issue_price
        out.append(
            AllotmentRow(
                ipo_id=r.ipo_id,
                listing_date=r.listing_date,
                label=r.label,
                net_return=r.net_return,
                gross_return=gross,
                qib=r.qib,
                model_prob=r.model_prob,
                retail_sub=rec.retail_sub,
                p_allot=retail_allotment_odds(rec.retail_sub),
                p_allot_alt=_p_allot_with_k(rec.retail_sub, _K_SENSITIVITY),
            )
        )
    return out


# --- weighted statistics -----------------------------------------------------------------------


def _weighted_positive_rate(rows: list[AllotmentRow]) -> float:
    total_p = sum(r.p_allot for r in rows if r.p_allot is not None)
    if total_p <= 0.0:
        return 0.0
    return sum(r.p_allot * r.label for r in rows if r.p_allot is not None) / total_p


def _weighted_mean(rows: list[AllotmentRow], value_of: Callable[[AllotmentRow], float]) -> float:
    total_p = sum(r.p_allot for r in rows if r.p_allot is not None)
    if total_p <= 0.0:
        return 0.0
    return sum(r.p_allot * value_of(r) for r in rows if r.p_allot is not None) / total_p


def _per_attempt_mean(rows: list[AllotmentRow], value_of: Callable[[AllotmentRow], float]) -> float:
    """Sum(p_allot * value) / N — the MONEY lens (per application, not per allotted lot)."""
    n = len(rows)
    if n == 0:
        return 0.0
    return sum(p * value_of(r) for r in rows if (p := r.p_allot) is not None) / n


def kish_ess(weights: list[float]) -> float:
    """Kish effective sample size: (sum w)^2 / sum(w^2). 0 if no weight."""
    total = sum(weights)
    total_sq = sum(w * w for w in weights)
    if total_sq <= 0.0:
        return 0.0
    return (total * total) / total_sq


def n_for_half_weight(weights: list[float]) -> int:
    """How many IPOs (largest p_allot first) it takes to reach 50% of the total weight."""
    total = sum(weights)
    if total <= 0.0:
        return 0
    ordered = sorted(weights, reverse=True)
    running = 0.0
    for i, w in enumerate(ordered, start=1):
        running += w
        if running >= 0.5 * total:
            return i
    return len(ordered)


def bootstrap_ci(
    rows: list[AllotmentRow],
    stat_fn: Callable[[list[AllotmentRow]], float],
    *,
    n_resamples: int = _BOOTSTRAP_N,
    seed: int = _BOOTSTRAP_SEED,
) -> tuple[float, float]:
    """Bootstrap 95% CI, resampling IPOs (with replacement) at the row level."""
    n = len(rows)
    if n == 0:
        return (0.0, 0.0)
    rng = random.Random(seed)
    stats = []
    for _ in range(n_resamples):
        sample = [rows[rng.randrange(n)] for _ in range(n)]
        stats.append(stat_fn(sample))
    stats.sort()
    lo_idx = int(0.025 * n_resamples)
    hi_idx = min(n_resamples - 1, int(0.975 * n_resamples))
    return (stats[lo_idx], stats[hi_idx])


# --- per-strategy panel -------------------------------------------------------------------------


@dataclass(frozen=True)
class StrategyPanel:
    """Everything reported for one strategy: equal-weighted anchor + the allotment-weighted view."""

    name: str
    n_selected: int
    n_excluded: int  # missing/invalid retail_sub
    n_used: int
    equal_weighted_rate: float
    equal_weighted_ci: tuple[float, float]
    sum_p_allot: float
    mean_p_allot: float
    ess: float
    n_half_weight: int
    weighted_rate: float
    weighted_rate_ci: tuple[float, float]
    weighted_net_per_lot: float
    weighted_net_per_lot_ci: tuple[float, float]
    weighted_gross_per_lot: float
    per_attempt_net: float
    per_attempt_net_ci: tuple[float, float]
    per_attempt_gross: float
    n_losers: int
    avg_loss_net_weighted: float | None
    avg_loss_gross_weighted: float | None
    # k=1.7 sensitivity companion (headline numbers only, not a full duplicate panel)
    sens_sum_p_allot: float
    sens_weighted_rate: float
    sens_weighted_net_per_lot: float


def compute_panel(name: str, rows: list[AllotmentRow]) -> StrategyPanel:
    """Compute one strategy's full panel: anchor, gettability, weighted view, sensitivity."""
    n_selected = len(rows)
    used = [r for r in rows if r.p_allot is not None]
    n_used = len(used)
    n_excluded = n_selected - n_used

    pos = sum(r.label for r in rows)
    eq_lo, eq_hi = wilson_ci(pos, n_selected)
    eq_rate = pos / n_selected if n_selected else 0.0

    weights = [r.p_allot for r in used if r.p_allot is not None]
    sum_p = sum(weights)
    mean_p = sum_p / n_used if n_used else 0.0

    losers = [r for r in used if r.label == 0]
    weighted_loss_net = _weighted_mean(losers, lambda r: r.net_return) if losers else None
    weighted_loss_gross = _weighted_mean(losers, lambda r: r.gross_return) if losers else None

    w_rate = _weighted_positive_rate(used)
    w_net = _weighted_mean(used, lambda r: r.net_return)
    w_gross = _weighted_mean(used, lambda r: r.gross_return)

    rate_ci = bootstrap_ci(used, _weighted_positive_rate)
    net_ci = bootstrap_ci(used, lambda rs: _weighted_mean(rs, lambda r: r.net_return))

    # MONEY lens — per application attempt, N in the denominator (not just the allotted subset).
    # Bootstrap resamples `used` at fixed size len(used), so N stays constant across resamples,
    # matching the point estimate's denominator exactly (an IPO simply contributes 0 to the sum
    # when p_allot is None on a given resample draw, never shrinking N).
    per_attempt_net = _per_attempt_mean(used, lambda r: r.net_return)
    per_attempt_gross = _per_attempt_mean(used, lambda r: r.gross_return)
    per_attempt_net_ci = bootstrap_ci(
        used, lambda rs: _per_attempt_mean(rs, lambda r: r.net_return)
    )

    sens_weights = [r.p_allot_alt for r in used if r.p_allot_alt is not None]
    sens_sum_p = sum(sens_weights)
    sens_rate = (
        sum(r.p_allot_alt * r.label for r in used if r.p_allot_alt is not None) / sens_sum_p
        if sens_sum_p > 0
        else 0.0
    )
    sens_net = (
        sum(r.p_allot_alt * r.net_return for r in used if r.p_allot_alt is not None) / sens_sum_p
        if sens_sum_p > 0
        else 0.0
    )

    return StrategyPanel(
        name=name,
        n_selected=n_selected,
        n_excluded=n_excluded,
        n_used=n_used,
        equal_weighted_rate=eq_rate,
        equal_weighted_ci=(eq_lo, eq_hi),
        sum_p_allot=sum_p,
        mean_p_allot=mean_p,
        ess=kish_ess(weights),
        n_half_weight=n_for_half_weight(weights),
        weighted_rate=w_rate,
        weighted_rate_ci=rate_ci,
        weighted_net_per_lot=w_net,
        weighted_net_per_lot_ci=net_ci,
        weighted_gross_per_lot=w_gross,
        per_attempt_net=per_attempt_net,
        per_attempt_net_ci=per_attempt_net_ci,
        per_attempt_gross=per_attempt_gross,
        n_losers=len(losers),
        avg_loss_net_weighted=weighted_loss_net,
        avg_loss_gross_weighted=weighted_loss_gross,
        sens_sum_p_allot=sens_sum_p,
        sens_weighted_rate=sens_rate,
        sens_weighted_net_per_lot=sens_net,
    )


# --- paired disagreement (model APPLY vs top-N-by-QIB) ------------------------------------------


@dataclass(frozen=True)
class DisagreementSide:
    """One side of a model-vs-QIB disagreement: its unique picks' gettability + realized return."""

    label: str
    n: int
    wins: int
    losses: int
    sum_p_allot: float
    mean_p_allot: float
    weighted_rate: float
    weighted_net_per_lot: float


def paired_disagreement(
    all_rows: list[AllotmentRow], bench_rows: list[BenchRow], methods: dict[str, list[BenchRow]]
) -> tuple[DisagreementSide, DisagreementSide]:
    """Where model APPLY and top-N-by-QIB disagree: gettability + realized return, each side.

    Reuses ``mcnemar`` (unmodified) for the win/loss counts (extends the existing §4.2 paired
    analysis), adds the allotment-weighted gettability/return view on top.
    """
    model_ids = {r.ipo_id for r in methods["model_apply"]}
    qib_ids = {r.ipo_id for r in methods["top_n_qib"]}
    by_id = {r.ipo_id: r for r in all_rows}

    disagreement = mcnemar(methods["model_apply"], methods["top_n_qib"], bench_rows)

    def _side(label: str, ids: set[str], wins: int, losses: int) -> DisagreementSide:
        rows = [by_id[i] for i in ids]
        used = [r for r in rows if r.p_allot is not None]
        weights = [r.p_allot for r in used if r.p_allot is not None]
        sum_p = sum(weights)
        return DisagreementSide(
            label=label,
            n=len(rows),
            wins=wins,
            losses=losses,
            sum_p_allot=sum_p,
            mean_p_allot=(sum_p / len(used) if used else 0.0),
            weighted_rate=_weighted_positive_rate(used),
            weighted_net_per_lot=_weighted_mean(used, lambda r: r.net_return),
        )

    model_only_ids = model_ids - qib_ids
    qib_only_ids = qib_ids - model_ids
    model_only = _side(
        "Model-only picks",
        model_only_ids,
        disagreement["only_a_picks_winners"],
        disagreement["only_a_picks_losers"],
    )
    qib_only = _side(
        "QIB-rule-only picks",
        qib_only_ids,
        disagreement["only_b_picks_winners"],
        disagreement["only_b_picks_losers"],
    )
    return model_only, qib_only


# --- print helpers -------------------------------------------------------------------------------


def _pct(x: float) -> str:
    return f"{x:.1%}"


def _ci(ci: tuple[float, float]) -> str:
    return f"[{ci[0]:.1%},{ci[1]:.1%}]"


def print_panel(p: StrategyPanel) -> None:
    """Console-print one strategy's full panel: anchor, gettability, weighted view, sensitivity."""
    print(f"\n--- {p.name} ---")
    print(f"  N selected={p.n_selected}  excluded(no retail_sub)={p.n_excluded}  N used={p.n_used}")
    print(
        f"  Equal-weighted positive rate (anchor): "
        f"{_pct(p.equal_weighted_rate)} {_ci(p.equal_weighted_ci)}"
    )
    print(f"  Gettability: sum(p_allot)={p.sum_p_allot:.2f}  mean p_allot={p.mean_p_allot:.3f}")
    print(
        f"  Effective N (Kish ESS): {p.ess:.1f} of {p.n_used}   "
        f"IPOs carrying 50% of weight: {p.n_half_weight}"
    )
    print(
        f"  [QUALITY] Allotment-weighted realized positive rate: "
        f"{_pct(p.weighted_rate)} {_ci(p.weighted_rate_ci)}  (ESS={p.ess:.1f})"
    )
    print(
        f"  [QUALITY] Allotment-weighted mean NET return/lot:   "
        f"{_pct(p.weighted_net_per_lot)} {_ci(p.weighted_net_per_lot_ci)}  (ESS={p.ess:.1f})"
    )
    print(f"  Allotment-weighted mean GROSS return/lot: {_pct(p.weighted_gross_per_lot)}")
    print(
        f"  [MONEY] Realized net return / application attempt:   "
        f"{_pct(p.per_attempt_net)} {_ci(p.per_attempt_net_ci)}  (ESS={p.ess:.1f})"
    )
    print(f"  Realized gross return / application attempt: {_pct(p.per_attempt_gross)}")
    loss_net = _pct(p.avg_loss_net_weighted) if p.avg_loss_net_weighted is not None else "n/a"
    loss_gross = _pct(p.avg_loss_gross_weighted) if p.avg_loss_gross_weighted is not None else "n/a"
    print(
        f"  Losers: {p.n_losers}  weighted avg net loss={loss_net}  "
        f"weighted avg gross loss={loss_gross}"
    )
    print(
        f"  [sensitivity k=1.7] sum(p_allot)={p.sens_sum_p_allot:.2f}  "
        f"weighted rate={_pct(p.sens_weighted_rate)}  "
        f"weighted net/lot={_pct(p.sens_weighted_net_per_lot)}"
    )


def print_disagreement(side: DisagreementSide) -> None:
    """Console-print one side of the model-vs-QIB-rule paired disagreement."""
    print(f"\n  {side.label}: N={side.n} ({side.wins}W/{side.losses}L equal-weighted)")
    print(f"    gettability sum(p_allot)={side.sum_p_allot:.2f} mean={side.mean_p_allot:.3f}")
    print(f"    allotment-weighted realized positive rate: {_pct(side.weighted_rate)}")
    print(f"    allotment-weighted mean net return/lot:    {_pct(side.weighted_net_per_lot)}")


def write_audit_csv(
    rows: list[AllotmentRow], methods: dict[str, list[BenchRow]], path: Path
) -> None:
    """Every OOS row, every computed field, every strategy's selection flag — full audit trail."""
    membership = {name: {r.ipo_id for r in sel} for name, sel in methods.items()}
    with path.open("w", encoding="utf-8", newline="") as handle:
        cols = [
            "ipo_id",
            "listing_date",
            "label",
            "net_return",
            "gross_return",
            "qib",
            "model_prob",
            "retail_sub",
            "p_allot_k1",
            "p_allot_k1.7",
            *[f"in_{name}" for name in _STRATEGIES],
        ]
        handle.write(",".join(cols) + "\n")
        for r in sorted(rows, key=lambda x: x.listing_date):
            flags = [str(int(r.ipo_id in membership[name])) for name in _STRATEGIES]
            fields = [
                r.ipo_id,
                r.listing_date.isoformat(),
                str(r.label),
                f"{r.net_return:.6f}",
                f"{r.gross_return:.6f}",
                f"{r.qib:.4f}",
                f"{r.model_prob:.6f}",
                (f"{r.retail_sub:.4f}" if r.retail_sub is not None else ""),
                (f"{r.p_allot:.6f}" if r.p_allot is not None else ""),
                (f"{r.p_allot_alt:.6f}" if r.p_allot_alt is not None else ""),
                *flags,
            ]
            handle.write(",".join(fields) + "\n")


def main() -> None:
    """Run the sanity anchor, the strategy panel, the disagreement view; write the audit CSV."""
    config = load_config(env=None)
    cal = config.calibration
    scorer = WeightedScorer(config.feature_weights, config.features)
    cutoff = config.verdict_thresholds.apply

    bench_rows = load_oos_rows(
        _CSV,
        scorer=scorer,
        features_config=config.features,
        sell_costs=config.sell_costs,
        nominal_application_value=cal.nominal_application_value,
        method=cal.method,
        initial=cal.walk_forward_initial,
        step=cal.walk_forward_step,
    )
    records_by_id = {r.ipo_id: r for r in load_records_from_csv(_CSV)}
    all_allotment_rows = build_allotment_rows(bench_rows, records_by_id)
    by_id = {r.ipo_id: r for r in all_allotment_rows}

    methods = select_methods(bench_rows, apply_cutoff=cutoff)

    print("=" * 96)
    print("SANITY ANCHOR - equal-weighted, unmodified harness (must match the live-code baseline)")
    print("=" * 96)
    print(
        f"walk_forward_initial={cal.walk_forward_initial} step={cal.walk_forward_step} "
        f"method={cal.method} apply_cutoff={cutoff}  Total OOS rows: {len(bench_rows)}"
    )

    print()
    print("=" * 96)
    print("ALLOTMENT-WEIGHTED PANEL (4 strategies)")
    print("=" * 96)
    panels: dict[str, StrategyPanel] = {}
    for name in _STRATEGIES:
        sel = methods[name]
        sel_allotment_rows = [by_id[r.ipo_id] for r in sel]
        panel = compute_panel(name, sel_allotment_rows)
        panels[name] = panel
        print_panel(panel)

    print()
    print("=" * 96)
    print("PAIRED DISAGREEMENT - model APPLY vs top-N-by-QIB")
    print("=" * 96)
    model_only, qib_only = paired_disagreement(all_allotment_rows, bench_rows, methods)
    print_disagreement(model_only)
    print_disagreement(qib_only)

    audit_path = _REPO_ROOT / "research" / "allotment_weighted_audit.csv"
    write_audit_csv(all_allotment_rows, methods, audit_path)
    print(
        f"\nFull per-IPO audit table written: {audit_path.relative_to(_REPO_ROOT)} "
        f"({len(all_allotment_rows)} rows)"
    )


if __name__ == "__main__":
    main()
