"""CLI entrypoint for GitHub Actions and local execution (`python -m vtu68.runner`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from vtu68.config import Config
from vtu68.monitor import ScanResult, run_scan
from vtu68.security import configure_logging, redact_text
from vtu68.storage import load_state, save_dashboard_json, save_state
from vtu68.telegram import TelegramClient


def _write_step_summary(result: ScanResult, *, config: Config) -> None:
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    lines = [
        "### VTU68 Monitor Run",
        "",
        f"- **Status:** `{result.status}`",
        f"- **Baseline:** `{result.is_baseline}` | **Dry run:** `{result.dry_run}`",
        f"- **Fetched:** `{result.total_fetched}` ({result.api_requests} API calls, rate limit left: `{result.rate_limit_remaining}`)",
        f"- **Matching IT/Software:** `{result.matching_count}` (`{result.open_matching_count}` open, `{result.under_scrutiny_matching_count}` under scrutiny)",
        f"- **Detected:** `{result.new_found}` new, `{result.transitioned_found}` Free+Remote transitions, `{result.reopened_found}` reopened, `{result.updated_found}` updated",
        f"- **Telegram:** `{result.notifications_sent}` sent, `{result.notifications_failed}` failed, `{result.notifications_pending}` pending retry",
        f"- **Duration:** `{result.duration_ms} ms`",
    ]
    if result.error_message:
        lines.append(f"- **Error:** `{redact_text(result.error_message, config.secrets_to_redact())}`")
    try:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError:
        pass


async def _send_test_notification(config: Config) -> int:
    if not config.telegram_configured:
        print("ERROR: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set to send a test notification.", file=sys.stderr)
        return 1
    client = TelegramClient(config.telegram_bot_token, chat_id=config.telegram_chat_id)
    res = await client.send_message(
        chat_id=config.telegram_chat_id,
        text=(
            "✅ <b>VTU68 — Telegram Test Successful</b>\n\n"
            "Your GitHub Actions secrets are configured correctly and notifications can reach this chat."
        ),
    )
    if res.ok:
        print("Test notification sent successfully.")
        return 0
    print(f"ERROR: {redact_text(res.error or 'Unknown error', config.secrets_to_redact())}", file=sys.stderr)
    return 1


async def _main_async(args: argparse.Namespace) -> int:
    config = Config.from_env(load_dotenv=True)
    configure_logging(config.log_level, config.secrets_to_redact())

    if args.send_test:
        return await _send_test_notification(config)

    state_path = Path(args.state_file)
    dashboard_path = Path(args.dashboard_file) if args.dashboard_file else None
    state = load_state(state_path)

    if not config.telegram_configured and not args.dry_run:
        print(
            "::warning::TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set. "
            "State will be saved, but alerts stay queued until secrets are configured."
        )

    result = await run_scan(
        state,
        config,
        trigger=args.trigger,
        dry_run=args.dry_run,
    )

    if not args.dry_run:
        save_state(state_path, state)
        if dashboard_path is not None:
            save_dashboard_json(
                dashboard_path,
                state,
                portal_url=config.vtu_portal_url,
                timezone_name=config.timezone,
            )

    _write_step_summary(result, config=config)

    print(
        json.dumps(
            {
                "status": result.status,
                "is_baseline": result.is_baseline,
                "dry_run": result.dry_run,
                "total_fetched": result.total_fetched,
                "new_found": result.new_found,
                "transitioned_found": result.transitioned_found,
                "reopened_found": result.reopened_found,
                "updated_found": result.updated_found,
                "matching_count": result.matching_count,
                "open_matching_count": result.open_matching_count,
                "under_scrutiny_matching_count": result.under_scrutiny_matching_count,
                "notifications_sent": result.notifications_sent,
                "notifications_failed": result.notifications_failed,
                "notifications_pending": result.notifications_pending,
                "api_requests": result.api_requests,
                "rate_limit_remaining": result.rate_limit_remaining,
                "duration_ms": result.duration_ms,
                "error_message": result.error_message,
            },
            indent=2,
        )
    )

    if result.status == "error":
        safe_msg = redact_text(result.error_message or "Scan failed", config.secrets_to_redact())
        print(f"::error::VTU68 scan failed: {safe_msg}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="VTU68 serverless internship monitor")
    p.add_argument("--state-file", default="state/state.json", help="Path to persistent JSON state file")
    p.add_argument("--dashboard-file", default="state/dashboard.json", help="Path to sanitized public dashboard JSON")
    p.add_argument("--trigger", default=os.getenv("GITHUB_EVENT_NAME") or "manual", help="Scan trigger label")
    p.add_argument("--dry-run", action="store_true", help="Fetch and score without sending alerts or writing state")
    p.add_argument("--send-test", action="store_true", help="Send a test Telegram notification and exit")
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
