"""Live NSE ingestion — turn the running app's static store into a live one (Phase 7 follow-up).

Fetches the exchange's **current/active** IPOs + per-category subscription and upserts them as
``IPORecord``s the engine scores as-of close. This is the runtime ``refresh`` the scheduler was
designed for (``build_service(refresh=...)``) but which shipped unset — the app served frozen demo
data. Only decision-time facts NSE serves officially are used: symbol/dates/price band + QIB/NII/
retail (+ sNII/bNII/overall). Anchor quality, valuation and OFS have no official live feed, so they
stay ``None`` — the engine still scores (``qib_sub`` is the only critical feature), just with less
context, and abstains until the book closes.

Robustness: a per-issue subscription-fetch failure preserves the last-known book (or abstains
honestly when it can't be trusted), always logged — never a silent all-None that would change a
verdict; a per-issue validation failure is skipped; a failure of the whole fetch returns 0 and is
logged — a live-data hiccup must never crash the sidecar (it degrades to the last store).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import date, datetime

from pydantic import ValidationError

from ipo.core.calendar import next_trading_day, now_ist, previous_trading_day
from ipo.core.constants import SEGMENT_MAINBOARD
from ipo.core.interfaces import Repository
from ipo.core.logging import get_logger
from ipo.core.types import IPORecord, Segment
from ipo.data.ingest.state import IngestStateStore
from ipo.data.sources.base import SourceError
from ipo.data.sources.nse import NseClient, NseCurrentIssue, NseSubscription, is_trust_issue_name
from ipo.series.recorder import SeriesSink

_log = get_logger("ipo.data.ingest.live")


def _degrade_subscription(
    prior: IPORecord | None, close_date: date, now: datetime
) -> tuple[NseSubscription, datetime, str, bool]:
    """Decide what a *failed* per-IPO subscription fetch yields (v3 correctness fix).

    The old behavior silently substituted an all-None subscription: once the book is closed that
    made ``qib_sub`` None -> ``INSUFFICIENT_SIGNAL``, indistinguishable from an absent book,
    and ``upsert_many`` then CLOBBERED the last-known good value with None. Instead:

    * **Preserve** the prior subscription — carrying its ``captured_at`` so that timestamp keeps
      marking the last *successful* pull and the staleness clock stays honest — when we hold a real
      prior book (``prior.qib_sub`` is not None) AND either the book is still open (the value isn't
      scored yet, so keep it alive to survive to the close) OR the prior value was captured on/after
      the close date. Subscriptions build to the close-day peak, so a value from the close day
      or later is a conservative floor (it can only *understate* demand) or the final figure — a
      trustworthy proxy for the closing book.
    * **Abstain** (all-None -> INSUFFICIENT_SIGNAL) when there is no prior book, or the only prior
      value predates the close date. A pre-close-day figure can miss the close-day demand surge (QIB
      front-loads late), so scoring a confident verdict on it is the exact failure mode this guard
      exists to prevent — better to abstain honestly (the caller logs it) than to score stale data.

    Returns ``(subscription, captured_at, outcome, preserved)``; ``outcome`` is a slug for the
    structured log (and the future V3-16 console).
    """
    none_sub = NseSubscription(qib=None, nii=None, retail=None, total=None)
    if prior is None or prior.qib_sub is None:
        return none_sub, now, "abstained_no_prior_book", False
    book_open = now.date() < close_date
    # captured_at is stamped from now_ist() (IST-aware), so .date() is the IST calendar date — the
    # same basis as close_date (an NSE IST date).
    fresh_for_close = prior.captured_at.date() >= close_date
    if book_open or fresh_for_close:
        preserved_sub = NseSubscription(
            qib=prior.qib_sub,
            nii=prior.nii_sub,
            retail=prior.retail_sub,
            total=prior.overall_sub,
            nii_small=prior.nii_small_sub,
            nii_big=prior.nii_big_sub,
        )
        outcome = "preserved_awaiting_close" if book_open else "scored_on_preserved"
        return preserved_sub, prior.captured_at, outcome, True
    return none_sub, now, "abstained_stale_prior", False


def build_live_records(
    client: NseClient,
    *,
    clock: Callable[[], datetime] = now_ist,
    existing: Mapping[str, IPORecord] | None = None,
    sink: SeriesSink | None = None,
) -> list[IPORecord]:
    """Fetch current + forthcoming mainboard issues + subscription and build ``IPORecord``s.

    Merges NSE's ``ipo-current-issue`` (active / just-closed) with ``all-upcoming-issues``
    (forthcoming) so an IPO reaches the Upcoming calendar as soon as NSE lists it with a price band
    — not only once it opens. For a symbol in both feeds the current-issue entry wins (fresher,
    subscription-eligible). Raises ``SourceError`` only if the current-issues fetch itself fails; a
    forthcoming-feed failure degrades to current-only; a per-issue validation failure is skipped.

    A per-issue *subscription* fetch failure no longer silently zeroes the book: given ``existing``
    (the current store keyed by ``ipo_id``), the last-known subscription is preserved when it's a
    trustworthy proxy for the closing book, else the issue abstains honestly — always logged (see
    ``_degrade_subscription``). ``existing`` defaults to empty (no preserve, all-None on failure) so
    the happy path and direct callers are unaffected. SME issues are excluded.

    ``sink`` (v3-DP DP-1) is the forward series recorder, and defaults to ``None`` so this function
    behaves exactly as before for every caller that does not pass one. Only the VM's
    ``run_live_ingest.py`` passes a real sink — deliberately NOT ``refresh_from_nse`` itself, which
    is also the DESKTOP's local-fallback leaf, so an unconditional hook would turn every shipped
    ``.exe`` into a recorder during a VM outage and break "one writer, one home".
    """
    issues = client.current_issues()
    try:
        upcoming = client.upcoming_issues()
    except SourceError as exc:
        upcoming = []  # forthcoming feed is best-effort; current issues still ingest
        _log.warning("live_upcoming_feed_degraded", extra={"error": str(exc)})

    # Dedupe by symbol; the current-issue entry (iterated last) wins over the forthcoming one.
    merged: dict[str, NseCurrentIssue] = {}
    for issue in (*upcoming, *issues):
        merged[issue.symbol.upper()] = issue

    prior_by_id = existing or {}
    records: list[IPORecord] = []
    for issue in merged.values():
        if issue.segment != SEGMENT_MAINBOARD:
            continue  # SME excluded (Locked decision)
        if is_trust_issue_name(issue.company):
            continue  # InvIT/REIT excluded from live scoring (backlog 1) — not an ICDR equity book
        if issue.price_band_high is None or issue.open_date is None or issue.close_date is None:
            continue  # not enough to build a valid record yet
        now = clock()
        try:
            snapshot = client.subscription_snapshot(issue.symbol, force=True)
            sub = snapshot.subscription
            if sub.trust_categories:
                _log.info("live_trust_issue_excluded", extra={"symbol": issue.symbol})
                continue  # InvIT/REIT book (Institutional/Other investors) — see backlog 1
            captured = now
            if sink is not None:
                # v3-DP DP-1. THIS BRANCH ONLY — the `except` below synthesises a replay of the
                # PRIOR record stamped with the prior captured_at, and banking that would write a
                # fabricated sample indistinguishable from a real one. A failed fetch banks
                # nothing: an honest gap. `observe` never raises, and is wrapped regardless so a
                # recorder fault can never cost us a scoring record.
                try:
                    sink.observe(
                        ipo_id=issue.symbol.lower(),
                        symbol=issue.symbol,
                        captured_at=captured,
                        raw_content=snapshot.raw_content,
                        open_date=issue.open_date,
                        close_date=issue.close_date,
                        today=now.date(),
                    )
                except Exception as exc:  # noqa: BLE001 - recorder must never break ingest
                    _log.warning(
                        "series_observe_failed",
                        extra={"symbol": issue.symbol, "error": str(exc)},
                    )
        except SourceError as exc:
            # A transient sub-fetch failure must not silently zero (and clobber) the book. Preserve
            # last-known when it's a trustworthy proxy, else abstain honestly — but never silently.
            sub, captured, outcome, preserved = _degrade_subscription(
                prior_by_id.get(issue.symbol.lower()), issue.close_date, now
            )
            _log.warning(
                "live_subscription_fetch_failed",
                extra={
                    "symbol": issue.symbol,
                    "error": str(exc),
                    "preserved": preserved,
                    "outcome": outcome,
                },
            )
        try:
            records.append(
                IPORecord(
                    ipo_id=issue.symbol.lower(),
                    name=issue.company or issue.symbol,
                    segment=Segment(issue.segment),
                    price_band_low=issue.price_band_low or issue.price_band_high,
                    price_band_high=issue.price_band_high,
                    open_date=issue.open_date,
                    close_date=issue.close_date,
                    qib_sub=sub.qib,
                    nii_sub=sub.nii,
                    retail_sub=sub.retail,
                    nii_small_sub=sub.nii_small,
                    nii_big_sub=sub.nii_big,
                    overall_sub=sub.total,
                    captured_at=captured,
                )
            )
        except (ValidationError, ValueError) as exc:
            _log.warning("live_record_skipped", extra={"symbol": issue.symbol, "error": str(exc)})
    return records


# How long after listing we keep retrying the (throttle-prone) bhavcopy price backfill. The price is
# a label-only annotation, but a transient archive-host failure on the one cycle that stamps the
# listing must not lose it forever — so a just-listed issue whose price is still missing is re-tried
# for a bounded window, then left as-is (avoids re-fetching the master list for stale rows forever).
# Public because the listing-overdue detector (service.lifecycle) keys "stamped but never priced"
# off the SAME window — past it, resolution has given up, so the row is genuinely stranded.
PRICE_BACKFILL_DAYS = 10

# Retrying does not stop where the overdue flag starts. Past PRICE_BACKFILL_DAYS the row is flagged
# as a strand, but a row that is stamped-and-unpriced is still worth one bhavcopy attempt per cycle:
# the old hard stop is exactly what left ALPINETEX stuck on "waiting for result" forever, needing a
# manual repair after the series fix landed. Bounded (the archive keeps ~a year) so a symbol that
# never has a bhavcopy row (BSE-only) does not re-fetch indefinitely.
PRICE_RETRY_MAX_DAYS = 120

# A closed issue with NO listing date this many calendar days after its book closed has lapsed:
# listings follow close by T+3 (days, even with a slip), so a month of silence from NSE's
# feed AND its daily trading file means the issue was withdrawn / never completed, not "pending".
# Public: the lifecycle classifier keys the terminal "lapsed" state off the SAME number.
LISTING_LAPSE_DAYS = 30


def _norm_name(name: str) -> str:
    """Comparable company name: lowercase alphanumerics, corporate suffix dropped."""
    text = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    words = [w for w in text.split() if w not in {"limited", "ltd", "pvt", "private"}]
    return "".join(words)


# T+3 (SEBI): working days from book close to listing; inference only looks once that has passed.
_LISTING_T = 3
# Trading days past the expected listing day the bhavcopy probe will scan for a first row.
_INFER_WINDOW = 12


def _infer_listing_from_bhavcopy(
    client: NseClient, record: IPORecord, today: date, symbol: str | None = None
) -> tuple[date, tuple[float, float]] | None:
    """Find a closed issue's listing day from NSE's own daily trading file. Never raises.

    The first trading day on which the symbol has a bhavcopy row IS its listing day, and that row's
    open/close ARE the listing-day prices — the numbers ``listing_prices`` returns once the
    past-issues feed catches up. It is NSE-authoritative and needs no second source.

    Guard against a re-used ticker (a different, already-trading company with the same symbol): the
    trading day BEFORE the candidate must carry no row for the symbol, else it was trading already
    and the row proves nothing about THIS issue. If any file is unavailable we stop and return
    ``None`` rather than guess — the next cycle retries.
    """
    if (today - record.close_date).days > LISTING_LAPSE_DAYS:
        return None  # lapsed: stop probing daily files for an issue that never traded
    sym = (symbol or record.ipo_id).upper()
    expected = record.close_date
    for _ in range(_LISTING_T):
        expected = next_trading_day(expected)
    if today <= expected:
        return None  # not yet past T+3: the feed may simply not have caught up, nothing to infer
    day = expected
    for _ in range(_INFER_WINDOW):
        if day > today:
            return None
        try:
            prices = client.listing_prices(sym, day)
        except SourceError:
            return None  # file not published yet / archive host down — retry next cycle
        if prices is not None:
            try:
                before = client.listing_prices(sym, previous_trading_day(day))
            except SourceError:
                return None
            return None if before is not None else (day, prices)
        day = next_trading_day(day)
    return None


def resolve_listings(
    repo: Repository, client: NseClient, *, clock: Callable[[], datetime] = now_ist
) -> int:
    """Mark stored issues that have LISTED — completing the Live → History lifecycle. Never raises.

    A live-ingested issue leaves the ``ipo-current-issue`` feed once it lists, so without this it
    would sit in Live forever with ``listing_date = None``. Here we take stored issues whose book
    has closed but that we haven't fully resolved, look them up in the (re-fetched) past-issues, and
    if listed stamp ``listing_date`` (+ listing-day open/close from the bhavcopy) — which drops the
    issue out of Live and into History. A row whose date is stamped but whose price is still missing
    is retried for ``PRICE_RETRY_MAX_DAYS`` (flagged overdue after ``PRICE_BACKFILL_DAYS``) so a
    throttled bhavcopy fetch isn't lost. Returns how
    many rows were changed.
    """
    today = clock().date()

    def needs_resolution(r: IPORecord) -> bool:
        if r.close_date >= today:
            return False  # book still open — not a lifecycle candidate
        if r.listing_date is None:
            return True  # closed but unmarked → resolve
        # marked listed but price still missing → retry the bhavcopy for a bounded window
        return r.listing_open is None and (today - r.listing_date).days <= PRICE_RETRY_MAX_DAYS

    awaiting = [r for r in repo.list_all() if needs_resolution(r)]
    if not awaiting:
        return 0
    try:
        past_rows = client.past_issues(force=True)
        past = {p.symbol.upper(): p for p in past_rows}
        # A renamed ticker keeps its COMPANY: index by name so the new symbol can be found.
        past_by_name = {(_norm_name(p.company), p.close_date): p for p in past_rows if p.company}
    except SourceError as exc:
        _log.warning("listing_resolve_past_failed", extra={"error": str(exc)})
        return 0

    resolved = 0
    for record in awaiting:
        issue = past.get(record.ipo_id.upper())  # ipo_id is the NSE symbol, lower-cased
        if issue is None:
            # Symbol changed between the book and the listing: NSE now files the company under the
            # new ticker. Resolve through the company name; every price lookup below then uses the
            # ISSUE's symbol, so the daily-file lookup follows the rename.
            # Name AND book-close date must both agree, so a re-used company name can't cross-match.
            issue = past_by_name.get((_norm_name(record.name), record.close_date))
        if issue is not None and issue.listing_date is not None and issue.listing_date > today:
            continue  # NSE itself says it lists in the future
        if issue is None and record.listing_date is not None:
            # Date already stamped (earlier cycle) but the feed no longer lists it — price straight
            # from the bhavcopy of the day we hold.
            try:
                held = client.listing_prices(record.ipo_id.upper(), record.listing_date)
            except SourceError:
                continue
            if held is not None:
                repo.upsert(
                    record.model_copy(update={"listing_open": held[0], "listing_close": held[1]})
                )
                resolved += 1
            continue
        if issue is None or issue.listing_date is None:
            # NSE's past-issues feed has no (usable) listing date for this closed issue. That is the
            # lag/absent-row strand: trust units (InvIT/REIT), renamed symbols and feed delays all
            # land here and used to wait on the feed forever. Fall back to the trading record.
            inferred = _infer_listing_from_bhavcopy(
                client, record, today, issue.symbol if issue is not None else None
            )
            if inferred is None:
                continue  # genuinely not trading yet (or the evidence is unavailable this cycle)
            listing_day, inferred_prices = inferred
            try:
                repo.upsert(
                    record.model_copy(
                        update={
                            "listing_date": listing_day,
                            "listing_open": inferred_prices[0],
                            "listing_close": inferred_prices[1],
                        }
                    )
                )
                resolved += 1
                _log.info(
                    "listing_inferred_from_bhavcopy",
                    extra={"symbol": record.ipo_id, "listing_date": listing_day.isoformat()},
                )
            except (ValidationError, ValueError) as exc:
                _log.warning(
                    "listing_resolve_skipped", extra={"symbol": record.ipo_id, "error": str(exc)}
                )
            continue
        update: dict[str, object] = {}
        if record.listing_date is None:
            update["listing_date"] = issue.listing_date
        if record.listing_open is None:
            try:
                prices = client.listing_prices(issue.symbol, issue.listing_date)
            except SourceError as exc:
                prices = None
                # Stamped as listed but the price fetch failed — retried (PRICE_RETRY_MAX_DAYS),
                # and a persistent failure escalates to the OVERDUE_UNPRICED strand (finding-④). Log
                # each attempt so a flaky archive host isn't mistaken for "not listed yet".
                _log.warning(
                    "listing_price_backfill_failed",
                    extra={
                        "symbol": issue.symbol,
                        "listing_date": issue.listing_date.isoformat(),
                        "error": str(exc),
                    },
                )
            else:
                if prices is None:
                    # The bhavcopy was fetched and parsed fine, but carries NO row for this
                    # symbol. A different failure from "the file isn't published yet" (above),
                    # and until now a completely silent one: the symbol-vs-series fix means this
                    # can no longer be a series mismatch, so it is the honest "not traded on NSE
                    # that day" case (BSE-only listing, or a debt issue settling outside the
                    # cash-market file). Logged because an invisible dead-end is exactly what
                    # stranded rows in "awaiting listing" unnoticed.
                    _log.warning(
                        "listing_price_row_absent",
                        extra={
                            "symbol": issue.symbol,
                            "listing_date": issue.listing_date.isoformat(),
                        },
                    )
            if prices is not None:
                update["listing_open"], update["listing_close"] = prices
        if not update:
            continue  # nothing new (price still unavailable) — don't rewrite an identical row
        try:
            repo.upsert(record.model_copy(update=update))
            resolved += 1
        except (ValidationError, ValueError) as exc:
            _log.warning(
                "listing_resolve_skipped", extra={"symbol": issue.symbol, "error": str(exc)}
            )
    if resolved:
        _log.info("listings_resolved", extra={"count": resolved})
    return resolved


def refresh_from_nse(
    repo: Repository,
    client: NseClient,
    *,
    clock: Callable[[], datetime] = now_ist,
    state: IngestStateStore | None = None,
    sink: SeriesSink | None = None,
) -> int:
    """Pull live current mainboard IPOs, resolve any that have listed, and upsert. Never raises.

    A whole-fetch failure (NSE unreachable, cookie/handshake, source drift) is logged and yields 0 —
    the app keeps serving the last known store rather than going dark. Listing resolution moves
    just-listed issues out of Live and into History.

    ``state`` (v3 BUG 1 / Defect 2), when supplied, records the freshness truth: every attempt sets
    ``last_attempt``, but ``last_success`` advances **only** when the NSE current-issues pull
    genuinely succeeds. Reaching NSE — not the record count — is what "fresh" means (a successful
    pull that finds no active IPOs is still a successful pull). Degrade-don't-crash is preserved;
    the failure is now *recorded* (visible) instead of silently swallowed.

    ``sink`` (v3-DP DP-1) rides the SAME fetch: one NSE call, two writes — current state is
    overwritten as it always has been, and the identical reading is appended to the forward series.
    It is only populated here; the caller flushes it AFTER this returns, so a series write can
    never sit between the fetch and the scoring upsert.
    """
    attempt = clock()
    ok = True
    error: str | None = None
    # Snapshot the store so a failed per-issue subscription fetch can preserve last-known values
    # instead of clobbering them with None (see build_live_records / _degrade_subscription).
    existing = {r.ipo_id: r for r in repo.list_all()}
    try:
        records = build_live_records(client, clock=clock, existing=existing, sink=sink)
    except SourceError as exc:
        _log.warning("live_refresh_failed", extra={"error": str(exc)})
        records = []
        ok = False
        error = str(exc)
    if records:
        repo.upsert_many(records)
    resolve_listings(repo, client, clock=clock)  # complete the lifecycle; never raises
    if state is not None:
        if ok:
            state.record_success(attempt)
        else:
            state.record_failure(attempt, error or "unknown ingest failure")
    _log.info("live_refresh_done", extra={"records": len(records), "ok": ok})
    return len(records)
