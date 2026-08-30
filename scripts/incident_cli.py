#!/usr/bin/env python3
"""
incident_cli.py — AI ServiceOps Incident Analyzer CLI
======================================================
Triggers a full AI-powered incident analysis by calling the
/incident/analyze API endpoint and renders the result as a
clean, readable terminal report.

Usage:
    python scripts/incident_cli.py [--host HOST] [--watch]

Examples:
    # analyze once (local stack)
    python scripts/incident_cli.py

    # analyze against EC2
    python scripts/incident_cli.py --host http://13.123.45.67:8000

    # watch mode — re-runs every 30s
    python scripts/incident_cli.py --watch --interval 30
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

# ── ANSI colour palette ────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"

RED    = "\033[91m"
YELLOW = "\033[93m"
GREEN  = "\033[92m"
CYAN   = "\033[96m"
BLUE   = "\033[94m"
MAGENTA= "\033[95m"
WHITE  = "\033[97m"

BG_RED    = "\033[41m"
BG_YELLOW = "\033[43m"
BG_GREEN  = "\033[42m"
BG_BLUE   = "\033[44m"

# ── Severity → colour mapping ──────────────────────────────────────────────────
SEVERITY_STYLE = {
    "critical": (BG_RED    + BOLD, "  CRITICAL  "),
    "high":     (RED  + BOLD,      "    HIGH    "),
    "medium":   (YELLOW + BOLD,    "   MEDIUM   "),
    "low":      (GREEN + BOLD,     "    LOW     "),
    "unknown":  (DIM + WHITE,      "  UNKNOWN   "),
}

WIDTH = 64


def _hr(char: str = "─", color: str = DIM) -> str:
    return f"{color}{char * WIDTH}{RESET}"


def _header(title: str, color: str = CYAN) -> str:
    bar = "─" * WIDTH
    return f"\n{color}{BOLD}{bar}\n  {title.upper()}\n{bar}{RESET}"


def _badge(severity: str) -> str:
    style, label = SEVERITY_STYLE.get(severity.lower(), SEVERITY_STYLE["unknown"])
    return f"{style}{label}{RESET}"


def _bullet(items: list[str], color: str = WHITE, prefix: str = "  •") -> str:
    if not items:
        return f"  {DIM}(none){RESET}"
    return "\n".join(f"{CYAN}{prefix}{RESET} {color}{item}{RESET}" for item in items)


def _section(title: str, body: str, title_color: str = YELLOW) -> str:
    return f"\n{BOLD}{title_color}{title}{RESET}\n{body}"


def render(analysis: dict) -> str:
    """Convert an IncidentAnalysis dict into a formatted terminal report."""
    severity  = analysis.get("severity", "unknown")
    summary   = analysis.get("summary", "N/A")
    cause     = analysis.get("probable_cause", "N/A")
    evidence  = analysis.get("evidence", [])
    actions   = analysis.get("recommendations", [])
    inc_id    = analysis.get("id", "N/A")
    ts_raw    = analysis.get("timestamp", "")

    # Format timestamp
    try:
        dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        ts = dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        ts = ts_raw or "N/A"

    lines: list[str] = []

    # ── Banner ────────────────────────────────────────────────────────────────
    lines.append(f"\n{BLUE}{BOLD}{'═' * WIDTH}{RESET}")
    lines.append(f"{BLUE}{BOLD}  AI SERVICEOPS — INCIDENT REPORT{RESET}")
    lines.append(f"{BLUE}{BOLD}{'═' * WIDTH}{RESET}")
    lines.append(f"  {DIM}ID        {RESET} {CYAN}{inc_id}{RESET}")
    lines.append(f"  {DIM}Analyzed  {RESET} {WHITE}{ts}{RESET}")
    lines.append(_hr())

    # ── Severity badge ────────────────────────────────────────────────────────
    lines.append("")
    lines.append(f"  Severity   {_badge(severity)}")
    lines.append("")

    # ── Summary ───────────────────────────────────────────────────────────────
    lines.append(_hr("─"))
    lines.append(_section("  SUMMARY", f"  {WHITE}{summary}{RESET}"))

    # ── Root Cause ────────────────────────────────────────────────────────────
    lines.append(_hr("─"))
    lines.append(_section("  ROOT CAUSE", f"  {WHITE}{cause}{RESET}", RED))

    # ── Evidence ──────────────────────────────────────────────────────────────
    if evidence:
        lines.append(_hr("─"))
        lines.append(f"\n{BOLD}{MAGENTA}  EVIDENCE{RESET}")
        lines.append(_bullet(evidence, color=DIM + WHITE))

    # ── Recommendations ───────────────────────────────────────────────────────
    lines.append(_hr("─"))
    lines.append(f"\n{BOLD}{GREEN}  RECOMMENDED ACTIONS{RESET}")
    numbered = [f"[{i+1}] {a}" for i, a in enumerate(actions)]
    lines.append(_bullet(numbered, color=WHITE))

    # ── Footer ────────────────────────────────────────────────────────────────
    lines.append(f"\n{BLUE}{BOLD}{'═' * WIDTH}{RESET}\n")

    return "\n".join(lines)


def call_api(host: str) -> dict:
    """
    POST to /incident/analyze with minimal context.
    The endpoint gathers live metrics via MCP itself.
    """
    url = f"{host.rstrip('/')}/incident/analyze"
    payload = json.dumps({
        "metrics":         {},
        "logs":            [],
        "deployment_info": {"trigger": "cli"},
        "service_status":  {"source": "incident_cli.py"},
    }).encode()

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        print(f"{RED}HTTP {e.code}: {body}{RESET}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"{RED}Cannot reach {url}: {e.reason}{RESET}", file=sys.stderr)
        print(f"{YELLOW}Is the stack running? Try: docker compose up -d{RESET}", file=sys.stderr)
        sys.exit(1)


def spinner(msg: str = "Analyzing incident") -> None:
    """Simple progress indicator."""
    frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    for frame in frames * 3:
        print(f"\r{CYAN}{frame}{RESET} {msg}...", end="", flush=True)
        time.sleep(0.08)
    print("\r" + " " * 40 + "\r", end="", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="AI ServiceOps Incident Analyzer CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--host", default=os.getenv("SERVICE_URL", "http://localhost:8000"),
        help="Base URL of the ai-service (default: http://localhost:8000)",
    )
    parser.add_argument(
        "--watch", action="store_true",
        help="Continuously re-analyze at --interval seconds",
    )
    parser.add_argument(
        "--interval", type=int, default=30,
        help="Seconds between analyses in watch mode (default: 30)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Output raw JSON instead of formatted report",
    )
    args = parser.parse_args()

    # Enable ANSI on Windows
    if sys.platform == "win32":
        os.system("color")

    def run_once() -> None:
        print(f"{DIM}  Contacting {args.host} …{RESET}", flush=True)
        spinner()
        analysis = call_api(args.host)
        if args.json:
            print(json.dumps(analysis, indent=2))
        else:
            print(render(analysis))

    if args.watch:
        print(f"{CYAN}Watch mode{RESET} — refreshing every {args.interval}s. Ctrl+C to stop.\n")
        try:
            while True:
                run_once()
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print(f"\n{DIM}Watch stopped.{RESET}")
    else:
        run_once()


if __name__ == "__main__":
    main()
