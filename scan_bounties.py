#!/usr/bin/env python3
"""
Bounty Sniper — Live Verified GitHub Cash Bounty Scanner.

Queries known cash-paying engineering repositories directly via `/repos/.../issues`
(works even before `gh auth login`, unaffected by unauthenticated `/search/issues`
throttling) AND supplements with authenticated global search when `gh` is logged in.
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

# Direct verified repos & their active bounty labels
DIRECT_REPO_TARGETS = [
    ("golemcloud/golem", "💎 Bounty"),
    ("comet-ml/opik", "💎 Bounty"),
    ("mendableai/firecrawl", "💎 Bounty"),
    ("twentyhq/twenty", "💎 Bounty"),
    ("activepieces/activepieces", "💎 Bounty"),
    ("calcom/cal.com", "$500"),
    ("calcom/cal.com", "$200"),
    ("calcom/cal.com", "$100"),
    ("calcom/cal.com", "$2K"),
    ("projectdiscovery/nuclei", "bounty"),
    ("projectdiscovery/subfinder", "bounty"),
    ("mediar-ai/screenpipe", "💎 Bounty"),
    ("oramasearch/orama", "💎 Bounty"),
    ("CapSoftware/Cap", "💎 Bounty"),
]

# Matches "$1.5K", "$2K", "$500", "$1,500", "💎 $250"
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


def gh_get(url: str, token: str | None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "omnibrain-bounty-sniper/2.0",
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
        if 50 <= v <= 50000:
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
        # Skip non-cash point labels like "💎 100 points"
        if "point" in name.lower():
            continue
        vals = parse_amounts_from_text(name)
        if vals:
            return max(vals)

    vals = parse_amounts_from_text(issue.get("title", ""))
    if vals:
        return max(vals)

    body = (issue.get("body") or "")[:3500]
    vals = parse_amounts_from_text(body)
    return max(vals) if vals else 0


def score_issue(usd: int, comments: int, age_days: float) -> float:
    competition_penalty = 1.0 + (comments * 0.45)
    age_penalty = 1.0 + (max(age_days, 0.0) / 21.0)
    base = usd if usd > 0 else 125
    return round((base / competition_penalty) / (age_penalty ** 0.45), 2)


def scan_bounties(min_usd: int = 50, max_comments: int = 20, max_age_days: int = 180) -> list[dict[str, Any]]:
    token = get_github_token()
    now = dt.datetime.now(dt.timezone.utc)
    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []

    for repo_name, label in DIRECT_REPO_TARGETS:
        enc_label = urllib.parse.quote(label)
        url = f"https://api.github.com/repos/{repo_name}/issues?state=open&labels={enc_label}&sort=created&direction=desc&per_page=25"
        try:
            items = gh_get(url, token)
        except Exception:
            continue

        if not isinstance(items, list):
            continue

        for item in items:
            html_url = item.get("html_url", "")
            if not html_url or html_url in seen_urls or "pull_request" in item:
                continue
            seen_urls.add(html_url)

            # Skip already assigned or already rewarded issues
            if item.get("assignees"):
                continue
            lbl_names = [l.get("name", "") for l in item.get("labels", [])]
            if any("rewarded" in ln.lower() for ln in lbl_names):
                continue

            comments = int(item.get("comments", 0))
            if comments > max_comments:
                continue

            created_dt = dt.datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
            age_days = round((now - created_dt).total_seconds() / 86400.0, 1)
            if age_days > max_age_days:
                continue

            usd = extract_usd_amount(item)
            # Keep `💎 Bounty` issues even if USD is specified in bot comment rather than label
            if usd > 0 and usd < min_usd:
                continue

            results.append(
                {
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

    # Also run global search if authenticated with `gh auth login`
    if token:
        cutoff = (now - dt.timedelta(days=min(max_age_days, 90))).strftime("%Y-%m-%d")
        q = urllib.parse.quote(f'is:issue is:open no:assignee label:"💎 Bounty" created:>={cutoff}')
        try:
            data = gh_get(f"https://api.github.com/search/issues?q={q}&sort=created&order=desc&per_page=40", token)
            for item in data.get("items", []):
                html_url = item.get("html_url", "")
                if not html_url or html_url in seen_urls or "pull_request" in item or item.get("assignees"):
                    continue
                seen_urls.add(html_url)
                comments = int(item.get("comments", 0))
                if comments > max_comments:
                    continue
                repo_name = "/".join(item.get("repository_url", "").split("/")[-2:])
                lbl_names = [l.get("name", "") for l in item.get("labels", [])]
                if any("point" in ln.lower() or "rewarded" in ln.lower() for ln in lbl_names):
                    continue
                created_dt = dt.datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
                age_days = round((now - created_dt).total_seconds() / 86400.0, 1)
                usd = extract_usd_amount(item)
                if usd > 0 and usd < min_usd:
                    continue
                results.append(
                    {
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
        except Exception:
            pass

    results.sort(key=lambda x: (x["usd"] > 0, x["score"], x["usd"]), reverse=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan live verified GitHub cash bounties.")
    parser.add_argument("--min-usd", type=int, default=50, help="Minimum USD bounty (default: 50)")
    parser.add_argument("--max-comments", type=int, default=20, help="Max comments filter (default: 20)")
    parser.add_argument("--days", type=int, default=365, help="Lookback window in days (default: 365)")
    parser.add_argument("--limit", type=int, default=15, help="Top results to display (default: 15)")
    parser.add_argument("--json-out", type=str, default="", help="Optional path to save JSON output")
    args = parser.parse_args()

    token = get_github_token()
    if not token:
        print("[note] Running unauthenticated direct-repo scan. Run `gh auth login` to unlock global GitHub search.")

    items = scan_bounties(min_usd=args.min_usd, max_comments=args.max_comments, max_age_days=args.days)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2)

    if not items:
        print("No matching unassigned bounties found for current filters.")
        return

    print(f"\nFound {len(items)} verified unassigned cash bounties (showing top {min(args.limit, len(items))}):\n")
    print(f"{'USD':>8} | {'AGE':>6} | {'CMTS':>4} | {'REPO':<28} | TITLE & LINK")
    print("-" * 108)
    for row in items[: args.limit]:
        usd_str = f"${row['usd']:,}" if row["usd"] > 0 else "💎Bounty"
        age_str = f"{row['age_days']}d"
        repo_short = row["repo"][:28]
        title_short = row["title"][:56]
        print(f"{usd_str:>8} | {age_str:>6} | {row['comments']:>4} | {repo_short:<28} | {title_short}")
        print(f"{'':>8}   {'':>6}   {'':>4}   {'':<28}   -> {row['url']}")


if __name__ == "__main__":
    main()
