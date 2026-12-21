# VTU68 — Automated VTU Internship Monitor (GitHub Actions)

Zero-server, 100% free internship monitor for the official VTU portal ([vtu.internyet.in/internships](https://vtu.internyet.in/internships)), powered by **GitHub Actions**, **persistent JSON storage**, **Telegram Bot API**, and an optional **GitHub Pages** static dashboard.

No VPS, no backend server, no external database, and no paid LLM APIs required.

---

## How It Works

```
GitHub Actions (cron: */5 * * * * + manual workflow_dispatch)
        │
        ├── 1. Loads persistent JSON state from dedicated orphan `state` branch
        ├── 2. Fetches public VTU REST API (https://vtuapi.internyet.in/api/v2/internships)
        ├── 3. Filters: Free · Remote · Non-expired · MCA-compatible · Software/IT relevant
        ├── 4. Scores deterministically (0–100) using weighted roles & technical skills
        ├── 5. Detects: New listings · Free+Remote transitions · Reopened (scrutiny cleared) · Updates
        ├── 6. Sends Telegram alerts (exact format + verified inline buttons, durable retries)
        └── 7. Atomically updates `state.json` & sanitized `dashboard.json` on `state` branch
                                                                    │
GitHub Pages (`dashboard/`) ── reads live `state/dashboard.json` ───┘
```

### Why a dedicated orphan `state` branch?
- **No external database** required.
- **No 7-day expiry** (unlike GitHub Actions Cache) and **no 90-day expiry / 500 MB cap** (unlike Artifacts).
- **Single amended commit (`--force-with-lease`)** keeps repository history clean on `main` and repo size tiny indefinitely.
- **Concurrency protection** (`concurrency: { group: vtu68-monitor, cancel-in-progress: false }`) prevents overlapping runs from clobbering state.
- **Public-safe:** Only public VTU listing data, scan counts, and redacted error summaries are stored. Credentials and chat IDs are never written to JSON.

---

## Setup Guide (3 Minutes)

### 1. Create a Telegram Bot & Find Your Chat ID
1. Message **@BotFather** on Telegram → send `/newbot` → copy the bot token (`TELEGRAM_BOT_TOKEN`).
2. Search for your new bot in Telegram and send `/start`.
3. Open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser (do **not** share or commit this URL) and copy the numeric `chat.id` (`TELEGRAM_CHAT_ID`).

### 2. Add GitHub Actions Secrets
In your repository: **Settings → Secrets and variables → Actions → New repository secret**:

| Secret Name | Value |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | Your numeric Telegram chat ID |

*(Never commit `.env`, tokens, or chat IDs to the repository.)*

### 3. Optional Repository Variables
Under **Settings → Secrets and variables → Actions → Variables** (all optional):

| Variable | Default | Description |
| --- | --- | --- |
| `TIMEZONE` | `Asia/Kolkata` | Display & deadline timezone |
| `MIN_MATCH_SCORE` | `0` | Only notify listings scoring ≥ this threshold (0–100) |
| `INCLUDE_STIPEND_FREE` | `false` | Also monitor zero-fee `Stipend` remote listings |
| `NOTIFY_UNDER_SCRUTINY` | `false` | Alert even while a company is under university scrutiny |
| `NOTIFY_ON_MEANINGFUL_UPDATE` | `false` | Alert on stipend/duration/deadline/skill changes |
| `NOTIFY_ON_ERROR` | `true` | Send throttled Telegram alert on scan failures (6h cooldown) |
| `EXCLUDED_KEYWORDS` | `""` | Comma-separated title keywords to exclude |
| `EXTRA_PREFERRED_KEYWORDS` | `""` | Comma-separated bonus keywords to boost score |

### 4. Run Your First Baseline Scan
1. Go to **Actions → VTU68 Monitor → Run workflow**.
2. First run saves all existing listings into `state.json` and sends **one** concise baseline summary instead of flooding Telegram.
3. Optional: run with `send_test_notification: true` to verify Telegram credentials, or `dry_run: true` to preview without sending alerts.

### 5. Enable the Optional Static Dashboard (GitHub Pages)
1. Go to **Settings → Pages → Build and deployment → Source → GitHub Actions**.
2. Run **Actions → Deploy Static Dashboard (GitHub Pages)**.
3. Your dashboard reads live public data directly from `state/dashboard.json` (no extra Pages rebuild needed every 5 minutes!).

---

## Portal Findings & Known Limitations

- **Official public JSON API:** `https://vtuapi.internyet.in/api/v2/internships` (`robots.txt` permits access: `Disallow:`). No Playwright/browser automation needed.
- **Rate limit compliance:** API sends `X-RateLimit-Limit: 300`; each scan uses polite inter-request delays, exponential backoff, explicit pagination filter params (because `meta.links.next` drops query params), and honors HTTP `429 Retry-After`.
- **University scrutiny (`is_under_scrutiny`):** On the live API, `company.status.value == 4` means **`Re-submitted`** (not `Closed`). Companies under scrutiny are tracked accurately as `Restricted (Under Scrutiny)` and trigger a **`REOPENED`** alert when scrutiny clears.
- **Application limits unverified:** The public API does not expose current applicant counts or hidden max applicant quotas, so open listings are honestly labeled **`Unverified`**. No test applications are ever submitted.
- **GitHub Actions cron caveats (honest expectations):**
  - `*/5 * * * *` is GitHub's minimum cron interval and is **completely free / unmetered** on public repositories using standard `ubuntu-latest` runners.
  - However, GitHub schedules are **best-effort**: runs may be delayed several minutes (or occasionally skipped) during high platform load, especially near the top of the hour.
  - Public-repo scheduled workflows are **automatically disabled after 60 days without commits on `main`**. Re-enable with one click under the **Actions** tab (or push a routine commit to `main`).
- **No live Telegram bot commands:** Because no continuously running server exists in the GitHub Actions architecture, Telegram alerts are outbound-only. Use GitHub Actions **Run workflow** for manual scans.

---

## Local Testing

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -v

# Dry-run live scan without touching state or Telegram:
python -m vtu68.runner --dry-run
```

## License

MIT
