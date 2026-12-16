#!/usr/bin/env python3
"""
Apify Store Exact Niche Gap Finder.

Distinguishes EXACT title/description competitors from Apify's fuzzy search
fallback so we can pinpoint high-demand B2B data sources with 0-3 direct
Pay-Per-Event competitors.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

# Specific B2B scraper targets where sister tools prove paid demand
TARGETS = [
    ("cslb", ["cslb", "california contractor"], "California CSLB Contractor License Lookup (800k+ contractors)"),
    ("tdlr", ["tdlr", "texas license", "texas contractor"], "Texas TDLR Licensed Contractors & Trades Database"),
    ("dbpr", ["dbpr", "florida license", "florida contractor"], "Florida DBPR Contractor & Real Estate Licensees"),
    ("accela", ["accela", "building permit"], "Accela Citizen Access Municipal Building Permits (100s of US cities)"),
    ("opengov", ["opengov", "permit", "procurement"], "OpenGov Municipal Permits & Procurement Portals"),
    ("sam.gov", ["sam.gov", "federal contract"], "SAM.gov Federal Contract Opportunities & Awards"),
    ("fmcsa", ["fmcsa", "dot carrier", "motor carrier"], "FMCSA SAFER Motor Carrier & Trucking Fleet Enrichment"),
    ("skool", ["skool"], "Skool Communities & Creator Lead Discovery"),
    ("beehiiv", ["beehiiv", "newsletter"], "Beehiiv / Substack B2B Newsletter & Sponsor Discovery"),
    ("clutch", ["clutch.co", "clutch"], "Clutch.co B2B Agency Directory & Verified Reviews"),
    ("capterra", ["capterra"], "Capterra SaaS Reviews (1-2 star churn lead gen)"),
    ("shopify app store", ["shopify app"], "Shopify App Store Merchant & Competitor Review Intelligence"),
]


def query_apify_store(keyword: str, limit: int = 30) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote(keyword)
    url = f"https://api.apify.com/v2/store?search={encoded}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "omnibrain-apify-gap-scanner/1.1"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload.get("data", {}).get("items", [])


def analyze_targets() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for query, match_terms, desc in TARGETS:
        try:
            items = query_apify_store(query)
        except Exception as exc:
            print(f"[warn] Failed '{query}': {exc}")
            continue

        exact_count = 0
        exact_ppe = 0
        exact_30d_users = 0
        direct_examples: list[str] = []

        for it in items:
            title = (it.get("title") or "").lower()
            name = (it.get("name") or "").lower()
            summary = (it.get("description") or "").lower()
            haystack = f"{title} {name} {summary}"
            if not any(term in haystack for term in match_terms):
                continue

            exact_count += 1
            stats = it.get("stats") or {}
            u30 = int(stats.get("totalUsers30Days") or 0)
            exact_30d_users += u30
            model = (it.get("currentPricingInfo") or {}).get("pricingModel", "FREE")
            if model == "PAY_PER_EVENT":
                exact_ppe += 1
            if len(direct_examples) < 2:
                direct_examples.append(f"{it.get('title')} ({u30} u/30d, {model})")

        rows.append(
            {
                "query": query,
                "desc": desc,
                "exact_count": exact_count,
                "exact_ppe": exact_ppe,
                "exact_30d_users": exact_30d_users,
                "examples": direct_examples,
            }
        )

    rows.sort(key=lambda r: (r["exact_ppe"], -r["exact_30d_users"]))
    return rows


def main() -> None:
    rows = analyze_targets()
    print("\n=== APIFY STORE EXACT B2B NICHE GAP REPORT ===\n")
    print(f"{'NICHE':<18} | {'EXACT':>5} | {'PPE':>4} | {'30D USERS':>9} | DIRECT COMPETITORS & DEMAND SIGNAL")
    print("-" * 112)
    for r in rows:
        ex_str = "; ".join(r["examples"]) if r["examples"] else "0 DIRECT ACTORS (Wide-open gap!)"
        print(
            f"{r['query']:<18} | {r['exact_count']:>5} | {r['exact_ppe']:>4} | "
            f"{r['exact_30d_users']:>9} | {ex_str[:66]}"
        )


if __name__ == "__main__":
    main()
