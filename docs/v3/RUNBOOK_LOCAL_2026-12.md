# Runbook — steps that must run on the operator's own machine (prepared 2026-12-17)

Cloud sandbox cannot reach NSE/Yahoo, the VM, or build the Windows `.exe`. Run **in this order**, from
the repo root with the project venv. Details/background: `operations/README.md` §1–§3, §VM deploy.
`<VM_IP>` / `<vm-user>` are your private values.

## 0. Get the code
```
git checkout main && git pull        # after PR #1 is merged
python -m pytest -q                  # expect all green
```

## 1. Health baseline
```
python scripts/run_heartbeat.py --data-dir <installed app engine-data dir>
```
Expect WARN for stale vix/nifty/holiday calendar (fixed below). Must NOT print `[MISSING]` for
`models/*`. Note any `[OVERDUE]` / `[LAPSED]` lines — `[LAPSED]` = likely-withdrawn issues (info).

## 2. Refresh data (needs NSE + Yahoo access)
```
python scripts/run_backfill.py       # extends data/backfill/mainboard_ipos.csv (official NSE)
python scripts/fetch_vix.py          # appends data/backfill/vix.csv
```
Check: `mainboard_ipos.csv` row count grew from 386; last `listing_date` ≈ now. InvIT/REIT rows
should be excluded from the calibration set — confirm no trust symbols were added
(`grep -i -E "invit|reit|trust" data/backfill/mainboard_ipos.csv` on new rows). `nifty.csv` has no
fetch script: refresh it by hand if you want the (weight-0) cold flag current.

## 3. Drift check, then recalibrate
```
python scripts/run_accuracy_monitor.py          # note OK / DRIFT ALERT / INCONCLUSIVE
python scripts/run_recalibration_check.py       # MUST print: REPRODUCES — max delta 0.0 (before adding data too)
python scripts/run_calibrate.py                 # writes models/calibrator.json + docs/CALIBRATION.md
python scripts/run_reliability_export.py        # writes models/reliability.json
git diff models/ docs/CALIBRATION.md
```
Accept only if: gate **PASSED**, `sample_size` > 358, AUC ≥ 0.55, ECE ≤ 0.10, params not wild.
If gate NOT PASSED: do not commit — the app withholds probabilities by design. Then:
```
git add models/ docs/CALIBRATION.md && git commit -m "recalibrate: <date>, N=<n>"
```

## 4. NSE 2027 holiday calendar (December task)
Get the official **Capital Market trading-holiday circular for 2027** from nseindia.com (or
nsearchives.nseindia.com circulars). Append the 2027 weekday holidays to `NSE_TRADING_HOLIDAYS`
in `src/ipo/core/constants.py` and update the "Covers" comment; weekends are handled separately.
Check: `python scripts/run_heartbeat.py` no longer prints `[STALE] holiday calendar`;
`python -c "from datetime import date; from ipo.core.calendar import is_trading_day as t; print(t(date(2027,1,26)))"` → `False`.

## 5. Rebuild the desktop app
```
python packaging/build_app.py
```
Verify the bundled calibrator matches source (command in `operations/README.md` §3) → must say
`MATCH` (sample_size = the new N, not 358). Install the produced
`src/ipo/apps/desktop/release/IPO-Advisor-Setup-<version>.exe`.
Live checks in the installed app: Live banner after 17:00 IST says "bidding closed"; Detail shows a
"Bidding … (closes 5:00 PM IST)" line; Upcoming shows anchor dates; History "awaiting" shows no
stuck rows (or shows "never listed — likely withdrawn" for lapsed ones); Settings → broker costs shows
`Exchange + GST + SEBI` = 0.0036.

## 6. Deploy to the VM (merge to main is NOT a deploy)
Changed VM-relevant files since the last deploy — scp only these (never the whole tree):
`src/ipo/data/ingest/live.py`, `src/ipo/data/sources/nse.py`, `src/ipo/service/lifecycle.py`,
`src/ipo/service/engine.py`, `src/ipo/service/views.py`, `src/ipo/model/verdict.py`,
`src/ipo/model/reason.py`, `src/ipo/core/constants.py` (after step 4), `models/calibrator.json`,
`models/reliability.json`, `scripts/run_heartbeat.py`.
```
# back up first (on the VM): cp -a /opt/ipo/src/ipo /opt/ipo/src/ipo.bak-$(date +%F); cp /opt/ipo/data/ipo_records.parquet{,.bak-$(date +%F)}
scp <files> <vm-user>@<VM_IP>:/opt/ipo/<same relative path>
sudo systemctl restart ipo-vm-api          # serves /records, /board
sudo systemctl start ipo-ingest.service    # oneshot: triggers a cycle now (no restart needed for it)
```
Check on the VM: `journalctl -u ipo-ingest -n 80` shows `listings_resolved` /
`listing_inferred_from_bhavcopy` for formerly stuck rows and no tracebacks; then
`python scripts/run_heartbeat.py --data-dir /opt/ipo/data` → `[OK] Listing resolution`. Rows past the
old 10-day window (e.g. ALPINETEX-style) should now fill in by themselves.

## 7. Standing calendar reminders
Oracle console login ≤30 days · Upstox token rotate late June 2027 (expires 2027-07-01) · recalibrate
quarterly · NSE holidays each December · T+3 stability yearly.
