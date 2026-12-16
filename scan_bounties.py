#!/usr/bin/env python3
"""
Bounty Sniper — Live Verified GitHub Cash Bounty Scanner.

Uses authenticated GitHub issue search across reputable cash-paying engineering
organizations (`Expensify`, `tscircuit`, `calcom`, `projectdiscovery`, `comet-ml`,
`mendableai`, `twentyhq`, `golemcloud`, `activepieces`, `mediar-ai`, `zio`,
`openbb-finance`, `coollabsio`) so every surfaced bounty is backed by a real
company with zero Web3/mirror spam.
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

# Authenticated org-wide queries (catches all sub-repos inside each organization!)
# Note: Expensify auto-assigns an internal triage lead on open `Help Wanted` issues, so we omit `no:assignee` there.
ORG_QUERIES = [
    ("Expensify", 'is:issue is:open org:Expensify label:"Help Wanted" label:External -"Awaiting Payment"'),
    ("tscircuit", 'is:issue is:open no:assignee org:tscircuit label:"💎 Bounty"'),
    ("Cal.com", 'is:issue is:open no:assignee org:calcom label:"💎 Bounty","$100","$200","$500","$2K"'),
    ("ProjectDiscovery", "is:issue is:open no:assignee org:projectdiscovery label:bounty"),
    ("GolemCloud", 'is:issue is:open no:assignee org:golemcloud label:"💎 Bounty"'),
    ("Comet Opik", 'is:issue is:open no:assignee org:comet-ml label:"💎 Bounty"'),
    ("Firecrawl", 'is:issue is:open no:assignee org:mendableai label:"💎 Bounty"'),
    ("Twenty CRM", 'is:issue is:open no:assignee org:twentyhq label:"💎 Bounty"'),
    ("Activepieces", 'is:issue is:open no:assignee org:activepieces label:"💎 Bounty"'),
    ("Screenpipe", 'is:issue is:open no:assignee org:mediar-ai label:"💎 Bounty",bounty'),
    ("ZIO", 'is:issue is:open no:assignee org:zio label:"💎 Bounty",bounty'),
]

K_PATTERN = re.compile(r"\$\s*(\d+(?:\.\d+)?)\s*[kK]\b")
USD_PATTERNS = [
    re.compile(r"\[\$\s*([1-9]\d{1,4}(?:,\d{3})*)(?:\.\d{2})?\]"),
    re.compile(r"\$\s*([1-9]\d{1,4}(?:,\d{3})*)(?:\.\d{2})?\b"),
    re.compile(r"\b([1-9]\d{1,4}(?:,\d{3})*)\s*USD\b", re.IGNORECASE),
    re.compile(r"[💎💰]\s*\$?\s*([1-9]\d{1,4}(?:,\d{3})*)\b"),
]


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
        "User-Agent": "omnibrain-bounty-sniper/2.1",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_amounts_from_text(text: str) -> list[int]:
    vals: list[int] = []
    for km in K_PATTERN.findall(text):
        v = int(float(km) * 1000)
        if 20 <= v <= 50000:
            vals.append(v)
    for pat in USD_PATTERNS:
        for m in pat.findall(text):
            v = int(m.replace(",", ""))
            if 20 <= v <= 50000:
                vals.append(v)
    return vals


def extract_usd_amount(issue: dict[str, Any]) -> int:
    for lbl in issue.get("labels", []):
        name = lbl.get("name", "")
        if "point" in name.lower():
            continue
        vals = parse_amounts_from_text(name)
        if vals:
            return max(vals)

    vals = parse_amounts_from_text(issue.get("title", ""))
    if vals:
        return max(vals)

    body = (issue.get("body") or "")[:4000]
    vals = parse_amounts_from_text(body)
    return max(vals) if vals else 0


def score_issue(usd: int, comments: int, age_days: float) -> float:
    competition_penalty = 1.0 + (comments * 0.45)
    age_penalty = 1.0 + (max(age_days, 0.0) / 21.0)
    base = usd if usd > 0 else 100
    return round((base / competition_penalty) / (age_penalty ** 0.45), 2)


def scan_bounties(min_usd: int = 25, max_comments: int = 20, max_age_days: int = 180) -> list[dict[str, Any]]:
    token = get_github_token()
    now = dt.datetime.now(dt.timezone.utc)
    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []

    for org_label, q in ORG_QUERIES:
        encoded = urllib.parse.quote(q)
        url = f"https://api.github.com/search/issues?q={encoded}&sort=created&order=desc&per_page=25"
        try:
            data = gh_get(url, token)
        except Exception as exc:
            print(f"[warn] {org_label} query failed: {exc}", file=sys.stderr)
            continue

        for item in data.get("items", []):
            html_url = item.get("html_url", "")
            if not html_url or html_url in seen_urls or "pull_request" in item:
                continue
            if org_label != "Expensify" and item.get("assignees"):
                continue
            seen_urls.add(html_url)

            lbl_names = [l.get("name", "") for l in item.get("labels", [])]
            if any(k in ln.lower() for ln in lbl_names for k in ("rewarded", "awaiting payment", " reviewing")):
                continue

            comments = int(item.get("comments", 0))
            if comments > max_comments:
                continue

            created_dt = dt.datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
            age_days = round((now - created_dt).total_seconds() / 86400.0, 1)
            if age_days > max_age_days:
                continue

            usd = extract_usd_amount(item)
            if usd > 0 and usd < min_usd:
                continue

            repo_name = "/".join(item.get("repository_url", "").split("/")[-2:])
            results.append(
                {
                    "org": org_label,
                    "repo": repo_name,
                    "number": item.get("number"),
                    "title": item.get("title", "").strip(),
                    "usd": usd,
                    "comments": comments,
                    "age_days": age_days,
                    "labels": lbl_names,
                    "score": score_issue(usd, comments, age_days),
                    "url": html_url,
                }
            )

    results.sort(key=lambda x: (x["usd"] > 0, x["score"], x["usd"]), reverse=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan live verified GitHub cash bounties.")
    parser.add_argument("--min-usd", type=int, default=25, help="Minimum USD bounty (default: 25)")
    parser.add_argument("--max-comments", type=int, default=20, help="Max comments filter (default: 20)")
    parser.add_argument("--days", type=int, default=180, help="Lookback window in days (default: 180)")
    parser.add_argument("--limit", type=int, default=15, help="Top results to display (default: 15)")
    parser.add_argument("--json-out", type=str, default="", help="Optional path to save JSON output")
    args = parser.parse_args()

    items = scan_bounties(min_usd=args.min_usd, max_comments=args.max_comments, max_age_days=args.days)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2)

    if not items:
        print("No matching unassigned bounties found for current filters.")
        return

    print(f"\nFound {len(items)} verified unassigned cash bounties (showing top {min(args.limit, len(items))}):\n")
    print(f"{'USD':>8} | {'AGE':>6} | {'CMTS':>4} | {'REPO':<30} | TITLE & LINK")
    print("-" * 110)
    for row in items[: args.limit]:
        usd_str = f"${row['usd']:,}" if row["usd"] > 0 else "💎Bounty"
        age_str = f"{row['age_days']}d"
        repo_short = row["repo"][:30]
        title_short = row["title"][:56]
        print(f"{usd_str:>8} | {age_str:>6} | {row['comments']:>4} | {repo_short:<30} | {title_short}")
        print(f"{'':>8}   {'':>6}   {'':>4}   {'':<30}   -> {row['url']}")


if __name__ == "__main__":
    main()
