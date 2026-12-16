#!/usr/bin/env python3
"""
Bounty Sniper — Live Verified GitHub Cash Bounty Scanner.

Finds open cash bounties across verified paying engineering orgs and high-star
repositories on GitHub, extracts USD reward amounts, filters out Web3/mirror spam
and assigned issues, and ranks top snipeable targets.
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
    # e.g. "$500", "$1,500", "💎 $250", "[$250]"
    re.compile(r"\$\s*([1-9]\d{1,4}(?:,\d{3})*)(?:\.\d{2})?\b"),
    # e.g. "500 USD", "1000 USD"
    re.compile(r"\b([1-9]\d{1,4}(?:,\d{3})*)\s*USD\b", re.IGNORECASE),
    # e.g. "💎 250", "💰 500"
    re.compile(r"[💎💰]\s*([1-9]\d{1,4}(?:,\d{3})*)\b"),
]

SPAM_PATTERNS = (
    "airdrop",
    "memecoin",
    "solana",
    "sepolia",
    "usdc",
    "usdt",
    "web3",
    "bounty-plaza",
    "bounty-board",
    "bounty-bot",
    "telegram bot giveaway",
    "casino",
)

# Known reputable engineering organizations that pay real USD bounties on GitHub
VERIFIED_ORGS_BATCH_1 = (
    "org:antiwork org:projectdiscovery org:tscircuit org:mediar-ai "
    "org:comet-ml org:mendableai org:oramasearch org:golemcloud"
)
VERIFIED_ORGS_BATCH_2 = (
    "org:calcom org:twentyhq org:triggerdotdev org:coollabsio "
    "org:activepieces org:openbb-finance org:juspay org:Expensify"
)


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
        "User-Agent": "omnibrain-bounty-sniper/1.1",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_repo_stars(repo_full_name: str, token: str | None, cache: dict[str, int]) -> int:
    if repo_full_name in cache:
        return cache[repo_full_name]
    try:
        data = gh_get(f"https://api.github.com/repos/{repo_full_name}", token)
        stars = int(data.get("stargazers_count", 0))
    except Exception:
        stars = -1  # unknown if rate-limited
    cache[repo_full_name] = stars
    return stars


def extract_usd_amount(issue: dict[str, Any]) -> int:
    """Extract the most likely USD bounty amount from labels, title, and body."""
    candidates: list[int] = []

    for lbl in issue.get("labels", []):
        name = lbl.get("name", "")
        for pat in USD_PATTERNS:
            for m in pat.findall(name):
                val = int(m.replace(",", ""))
                if 25 <= val <= 25000:
                    candidates.append(val)

    if candidates:
        return max(candidates)

    title = issue.get("title", "")
    for pat in USD_PATTERNS:
        for m in pat.findall(title):
            val = int(m.replace(",", ""))
            if 25 <= val <= 25000:
                candidates.append(val)

    if candidates:
        return max(candidates)

    body = (issue.get("body") or "")[:3000]
    if any(k in body.lower() for k in ("bounty", "algora", "reward", "/attempt", "opire", "polar")):
        for pat in USD_PATTERNS:
            for m in pat.findall(body):
                val = int(m.replace(",", ""))
                if 25 <= val <= 25000:
                    candidates.append(val)

    return max(candidates) if candidates else 0


def score_issue(usd: int, comments: int, age_days: float, verified_org: bool) -> float:
    competition_penalty = 1.0 + (comments * 0.4)
    age_penalty = 1.0 + (max(age_days, 0.0) / 14.0)
    org_boost = 1.35 if verified_org else 1.0
    return round(((usd * org_boost) / competition_penalty) / (age_penalty ** 0.5), 2)


def scan_bounties(min_usd: int = 100, max_comments: int = 15, max_age_days: int = 60) -> list[dict[str, Any]]:
    token = get_github_token()
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max_age_days)).strftime("%Y-%m-%d")

    queries = [
        (True, f"is:issue is:open no:assignee {VERIFIED_ORGS_BATCH_1} (bounty OR \"$\" OR \"💎\") created:>={cutoff}"),
        (True, f"is:issue is:open no:assignee {VERIFIED_ORGS_BATCH_2} (bounty OR \"$\" OR \"💎\") created:>={cutoff}"),
        (False, f'is:issue is:open no:assignee "algora.io" "/attempt" -USDC -Sepolia -bounty-board created:>={cutoff}'),
    ]

    seen_urls: set[str] = set()
    star_cache: dict[str, int] = {}
    results: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.timezone.utc)

    for is_verified_batch, q in queries:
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

            repo_api = item.get("repository_url", "")
            repo_name = "/".join(repo_api.split("/")[-2:]) if repo_api else "unknown"
            title = item.get("title", "").strip()
            body_preview = (item.get("body") or "")[:800].lower()
            combined_text = f"{repo_name} {title} {body_preview}".lower()

            if any(bad in combined_text for bad in SPAM_PATTERNS):
                continue

            if item.get("assignees"):
                continue

            comments = int(item.get("comments", 0))
            if comments > max_comments:
                continue

            usd = extract_usd_amount(item)
            if usd < min_usd:
                continue

            # For unverified general results, require >= 50 stars when checkable
            if not is_verified_batch:
                stars = get_repo_stars(repo_name, token, star_cache)
                if 0 <= stars < 50:
                    continue

            created_str = item.get("created_at", "")
            created_dt = dt.datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            age_days = round((now - created_dt).total_seconds() / 86400.0, 1)
            labels = [l.get("name", "") for l in item.get("labels", [])]

            results.append(
                {
                    "repo": repo_name,
                    "verified_org": is_verified_batch,
                    "number": item.get("number"),
                    "title": title,
                    "usd": usd,
                    "comments": comments,
                    "age_days": age_days,
                    "labels": labels,
                    "score": score_issue(usd, comments, age_days, is_verified_batch),
                    "url": html_url,
                }
            )

    results.sort(key=lambda x: (x["score"], x["usd"]), reverse=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan live verified GitHub cash bounties.")
    parser.add_argument("--min-usd", type=int, default=100, help="Minimum USD bounty (default: 100)")
    parser.add_argument("--max-comments", type=int, default=12, help="Max comments filter (default: 12)")
    parser.add_argument("--days", type=int, default=60, help="Lookback window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=15, help="Top results to display (default: 15)")
    parser.add_argument("--json-out", type=str, default="", help="Optional path to save JSON output")
    args = parser.parse_args()

    items = scan_bounties(min_usd=args.min_usd, max_comments=args.max_comments, max_age_days=args.days)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2)

    if not items:
        print("No matching verified bounties found. Try lowering --min-usd or increasing --days.")
        return

    print(f"\nFound {len(items)} verified unassigned cash bounties (showing top {min(args.limit, len(items))}):\n")
    print(f"{'USD':>7} | {'AGE':>6} | {'CMTS':>4} | {'REPO':<30} | TITLE & LINK")
    print("-" * 108)
    for row in items[: args.limit]:
        usd_str = f"${row['usd']:,}"
        age_str = f"{row['age_days']}d"
        repo_short = row["repo"][:30]
        title_short = row["title"][:62]
        print(f"{usd_str:>7} | {age_str:>6} | {row['comments']:>4} | {repo_short:<30} | {title_short}")
        print(f"{'':>7}   {'':>6}   {'':>4}   {'':<30}   -> {row['url']}")


if __name__ == "__main__":
    main()
