# IPO Advisor

A Windows app that collects live data on Indian mainboard IPOs and turns it into a clear view: **apply**, **marginal** or **skip**, with the reasons behind it.

[Website](https://www.ipoadv.in/) · [Microsoft Store](https://apps.microsoft.com/detail/9p7n3mlvkkl3)

![IPO Advisor website, with a sample of the app's signals screen](docs/images/website.png)

*The app screen shown on the website uses sample data.*

## What it does

- Collects subscription, price and listing data for open, upcoming and past IPOs.
- Scores each issue and shows a probability only when the model has passed its reliability check.
- Explains each result with the actual values that drove it.
- Sends desktop and Telegram alerts.
- Keeps a history of past calls, so they can be compared with what happened.

It is advisory only. It never places orders.

## How it is built

| Part | Technology | Where |
| --- | --- | --- |
| Data collection and storage | Python, Requests, Beautiful Soup, Parquet | `src/ipo/data/` |
| Features, scoring and calibration | Python, NumPy | `src/ipo/features/`, `src/ipo/model/`, `src/ipo/calibration/` |
| Read-only API and scheduler | FastAPI | `src/ipo/service/` |
| Dashboard | React, TypeScript, Vite | `src/ipo/apps/pwa/` |
| Windows app | Electron, with the Python engine bundled by PyInstaller | `src/ipo/apps/desktop/`, `packaging/` |
| Always-on data service | FastAPI on a Linux server | `src/ipo/vm/`, `operations/` |
| Website | HTML, CSS, JavaScript | `website/` |

## Quality checks

Every push runs linting, formatting, type checks and tests for the Python code, plus type checks and tests for the TypeScript code. See [the CI workflow](.github/workflows/ci.yml).

The model was calibrated on 358 past IPOs. Features that did not improve results on unseen data were left out, and the evidence for each decision is in the [project log](docs/PROJECT_LOG.md).

## Run it locally

You need Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

For the dashboard, you need Node 24:

```bash
cd src/ipo/apps/pwa
npm ci
npm run dev
```

## More documentation

- [Project log](docs/PROJECT_LOG.md): what was tested, what was rejected and why
- [Operations manual](operations/README.md): health checks, recalibration and releases
- [Build handoff](docs/BUILD_HANDOFF.md): the original phase-by-phase build guide

This project was built with Claude Code, working from written specifications with a pass-or-fail check at the end of each phase.

---

*For research and information only, not financial advice. A calibrated probability is an estimate, not a promise.*
