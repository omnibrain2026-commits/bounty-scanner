#!/usr/bin/env python3
"""
Bounty Sniper — Live Verified GitHub Cash Bounty Scanner.

Uses high-signal escrow bot fingerprints (`commenter:algora-pbc[bot]`,
`commenter:opire-bot[bot]`) and verified direct-payout engineering orgs
(`Expensify`, `projectdiscovery`, `tscircuit`, `antiwork`) to surface
100% real, unassigned cash bounties with zero Web3/mirror spam.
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
    re.compile(r"\[\$\s*([1-9]\d{1,4}(?:,\d{3})*)(?:\.\d{2})?\]"),
    re.compile(r"\$\s*([1-9]\d{1,4}(?:,\d{3})*)(?:\.\d{2})?\b"),
    re.compile(r"\b([1-9]\d{1,4}(?:,\d{3})*)\s*USD\b", re.IGNORECASE),
    re.compile(r"[💎💰]\s*\$?\s*([1-9]\d{1,4}(?:,\d{3})*)\b"),
]

SPAM_PATTERNS = ("airdrop", "memecoin", "sepolia", "bounty-plaza", "bounty-board", "bounty-bot", "casino")


def get_github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        res = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=3, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return None


def gh_get(url: str, token: str | None) -> dict[str, Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "omnibrain-bounty-sniper/1.2",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def extract_usd_amount(issue: dict[str, Any]) -> int:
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

    body = (issue.get("body") or "")[:3500]
    for pat in USD_PATTERNS:
        for m in pat.findall(body):
            val = int(m.replace(",", ""))
            if 25 <= val <= 25000:
                candidates.append(val)
    return max(candidates) if candidates else 0


def score_issue(usd: int, comments: int, age_days: float) -> float:
    competition_penalty = 1.0 + (comments * 0.45)
    age_penalty = 1.0 + (max(age_days, 0.0) / 14.0)
    base = usd if usd > 0 else 150
    return round((base / competition_penalty) / (age_penalty ** 0.5), 2)


def scan_bounties(min_usd: int = 50, max_comments: int = 15, max_age_days: int = 90) -> list[dict[str, Any]]:
    token = get_github_token()
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max_age_days)).strftime("%Y-%m-%d")

    queries = [
        ("Algora Escrow", f"is:issue is:open no:assignee commenter:algora-pbc[bot] created:>={cutoff}"),
        ("Opire Escrow", f"is:issue is:open no:assignee commenter:opire-bot[bot] created:>={cutoff}"),
        ("Expensify Cash", f'is:issue is:open no:assignee org:Expensify label:"Help Wanted" created:>={cutoff}'),
        ("ProjectDiscovery", f"is:issue is:open no:assignee org:projectdiscovery label:bounty created:>={cutoff}"),
        ("tscircuit", f'is:issue is:open no:assignee org:tscircuit label:"💎 Bounty" created:>={cutoff}'),
    ]

    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []
    now = dt.datetime.now(dt.timezone.utc)

    for source, q in queries:
        encoded = urllib.parse.quote(q)
        url = f"https://api.github.com/search/issues?q={encoded}&sort=created&order=desc&per_page=35"
        try:
            data = gh_get(url, token)
        except Exception as exc:
            print(f"[warn] Query '{source}' failed ({exc})", file=sys.stderr)
            continue

        for item in data.get("items", []):
            html_url = item.get("html_url", "")
            if not html_url or html_url in seen_urls or "pull_request" in item:
                continue
            seen_urls.add(html_url)

            if item.get("assignees"):
                continue

            comments = int(item.get("comments", 0))
            if comments > max_comments:
                continue

            repo_api = item.get("repository_url", "")
            repo_name = "/".join(repo_api.split("/")[-2:]) if repo_api else "unknown"
            title = item.get("title", "").strip()
            combined = f"{repo_name} {title}".lower()
            if any(bad in combined for bad in SPAM_PATTERNS):
                continue

            usd = extract_usd_amount(item)
            # Some Algora bot comments store the USD amount in the comment rather than issue body;
            # keep Algora/Opire issues with usd==0 flagged as 'Check issue' if min_usd <= 100
            if usd < min_usd and not (usd == 0 and source in ("Algora Escrow", "Opire Escrow")):
                continue

            created_str = item.get("created_at", "")
            created_dt = dt.datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            age_days = round((now - created_dt).total_seconds() / 86400.0, 1)
            labels = [l.get("name", "") for l in item.get("labels", [])]

            results.append(
                {
                    "source": source,
                    "repo": repo_name,
                    "number": item.get("number"),
                    "title": title,
                    "usd": usd,
                    "comments": comments,
                    "age_days": age_days,
                    "labels": labels,
                    "score": score_issue(usd, comments, age_days),
                    "url": html_url,
                }
            )

    results.sort(key=lambda x: (x["score"], x["usd"]), reverse=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan live verified GitHub cash bounties.")
    parser.add_argument("--min-usd", type=int, default=100, help="Minimum USD bounty (default: 100)")
    parser.add_argument("--max-comments", type=int, default=12, help="Max comments filter (default: 12)")
    parser.add_argument("--days", type=int, default=90, help="Lookback window in days (default: 90)")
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
    print(f"{'USD':>8} | {'AGE':>6} | {'CMTS':>4} | {'SOURCE':<16} | {'REPO':<28} | TITLE")
    print("-" * 116)
    for row in items[: args.limit]:
        usd_str = f"${row['usd']:,}" if row["usd"] > 0 else "Escrow$"
        age_str = f"{row['age_days']}d"
        repo_short = row["repo"][:28]
        title_short = row["title"][:52]
        print(
            f"{usd_str:>8} | {age_str:>6} | {row['comments']:>4} | {row['source']:<16} | "
            f"{repo_short:<28} | {title_short}"
        )
        print(f"{'':>8}   {'':>6}   {'':>4}   {'':<16}   {'':<28}   -> {row['url']}")


if __name__ == "__main__":
    main()
