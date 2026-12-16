#!/usr/bin/env python3
"""
Bounty Sniper — Live GitHub Cash Bounty Scanner.

Finds fresh, open cash bounties on GitHub, extracts USD reward amounts,
filters out assigned or overcrowded issues, and ranks top snipeable targets.
Zero external dependencies (uses Python stdlib + optional `gh auth token`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from typing import Any

USD_PATTERNS = [
    # e.g. "$500", "$1,500", "💎 $250", "$250 USD"
    re.compile(r"\$\s*([1-9]\d{1,4}(?:,\d{3})*)(?:\.\d{2})?\b"),
    # e.g. "500 USD", "1000 USD"
    re.compile(r"\b([1-9]\d{1,4}(?:,\d{3})*)\s*USD\b", re.IGNORECASE),
]

SPAM_KEYWORDS = {"airdrop", "memecoin", "solana wallet", "telegram bot giveaway", "casino"}


def get_github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        res = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return None


def gh_get(url: str, token: str | None) -> dict[str, Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "omnibrain-bounty-sniper/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def extract_usd_amount(issue: dict[str, Any]) -> int:
    """Extract the most likely USD bounty amount from labels, title, and body."""
    candidates: list[int] = []

    # 1. Check labels first (most reliable signal)
    for lbl in issue.get("labels", []):
        name = lbl.get("name", "")
        for pat in USD_PATTERNS:
            for m in pat.findall(name):
                val = int(m.replace(",", ""))
                if 20 <= val <= 25000:
                    candidates.append(val)

    if candidates:
        return max(candidates)

    # 2. Check title
    title = issue.get("title", "")
    for pat in USD_PATTERNS:
        for m in pat.findall(title):
            val = int(m.replace(",", ""))
            if 20 <= val <= 25000:
                candidates.append(val)

    if candidates:
        return max(candidates)

    # 3. Check first 2500 chars of body near bounty/reward/algora keywords
    body = (issue.get("body") or "")[:2500]
    if any(k in body.lower() for k in ("bounty", "algora", "reward", "/attempt", "opire", "polar")):
        for pat in USD_PATTERNS:
            for m in pat.findall(body):
                val = int(m.replace(",", ""))
                if 20 <= val <= 25000:
                    candidates.append(val)

    return max(candidates) if candidates else 0


def score_issue(usd: int, comments: int, age_days: float, assigned: bool) -> float:
    """Rank higher USD, newer issues, and lower comment competition."""
    if assigned:
        return -1.0
    competition_penalty = 1.0 + (comments * 0.35)
    age_penalty = 1.0 + (max(age_days, 0.0) / 14.0)
    base = usd if usd > 0 else 120
    return round((base / competition_penalty) / (age_penalty ** 0.5), 2)


def scan_bounties(min_usd: int = 100, max_comments: int = 15, max_age_days: int = 45) -> list[dict[str, Any]]:
    token = get_github_token()
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max_age_days)).strftime("%Y-%m-%d")

    queries = [
        f'is:issue is:open no:assignee label:bounty,"💎 Bounty","💰 bounty",Bounty created:>={cutoff}',
        f'is:issue is:open no:assignee ("algora.io" OR "/attempt") "$" in:body,title created:>={cutoff}',
    ]

    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.timezone.utc)

    for q in queries:
        encoded = urllib.parse.quote(q)
        url = f"https://api.github.com/search/issues?q={encoded}&sort=created&order=desc&per_page=50"
        try:
            data = gh_get(url, token)
        except Exception as exc:
            print(f"[warn] Query failed ({exc})", file=sys.stderr)
            continue

        for item in data.get("items", []):
            html_url = item.get("html_url", "")
            if not html_url or html_url in seen_urls or "pull_request" in item:
                continue
            seen_urls.add(html_url)

            title = item.get("title", "").strip()
            body_preview = (item.get("body") or "")[:500].lower()
            if any(bad in title.lower() or bad in body_preview for bad in SPAM_KEYWORDS):
                continue

            assigned = bool(item.get("assignees"))
            comments = int(item.get("comments", 0))
            if assigned or comments > max_comments:
                continue

            usd = extract_usd_amount(item)
            if usd < min_usd:
                continue

            created_str = item.get("created_at", "")
            created_dt = dt.datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            age_days = round((now - created_dt).total_seconds() / 86400.0, 1)

            repo_api = item.get("repository_url", "")
            repo_name = "/".join(repo_api.split("/")[-2:]) if repo_api else "unknown"
            labels = [l.get("name", "") for l in item.get("labels", [])]

            snipe_score = score_issue(usd, comments, age_days, assigned)
            results.append(
                {
                    "repo": repo_name,
                    "number": item.get("number"),
                    "title": title,
                    "usd": usd,
                    "comments": comments,
                    "age_days": age_days,
                    "labels": labels,
                    "score": snipe_score,
                    "url": html_url,
                }
            )

    results.sort(key=lambda x: (x["score"], x["usd"]), reverse=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan live open GitHub cash bounties.")
    parser.add_argument("--min-usd", type=int, default=100, help="Minimum USD bounty (default: 100)")
    parser.add_argument("--max-comments", type=int, default=12, help="Max comments filter (default: 12)")
    parser.add_argument("--days", type=int, default=45, help="Lookback window in days (default: 45)")
    parser.add_argument("--limit", type=int, default=20, help="Top results to display (default: 20)")
    parser.add_argument("--json-out", type=str, default="", help="Optional path to save JSON output")
    args = parser.parse_args()

    items = scan_bounties(min_usd=args.min_usd, max_comments=args.max_comments, max_age_days=args.days)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2)

    if not items:
        print("No matching bounties found for current filters. Try lowering --min-usd or increasing --days.")
        return

    print(f"\nFound {len(items)} unassigned cash bounties (showing top {min(args.limit, len(items))}):\n")
    print(f"{'USD':>7} | {'AGE':>6} | {'CMTS':>4} | {'REPO':<30} | TITLE & LINK")
    print("-" * 105)
    for row in items[: args.limit]:
        usd_str = f"${row['usd']:,}"
        age_str = f"{row['age_days']}d"
        repo_short = row["repo"][:30]
        title_short = row["title"][:62]
        print(f"{usd_str:>7} | {age_str:>6} | {row['comments']:>4} | {repo_short:<30} | {title_short}")
        print(f"{'':>7}   {'':>6}   {'':>4}   {'':<30}   -> {row['url']}")


if __name__ == "__main__":
    main()
