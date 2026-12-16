#!/usr/bin/env python3
"""
Apify Store Exact Title Gap Finder.

Checks strict Actor TITLE matches across B2B registries, SaaS ecosystems, and
MCP Agent tools, ranking opportunities by Demand-to-Competition Ratio
(30-day active buyers per direct Pay-Per-Event competitor).
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

TARGETS = [
    ("mcp server", ["mcp"], "MCP Server Actors for Claude/Cursor/Agents (Fastest-growing Apify category)"),
    ("shopify app store", ["shopify app"], "Shopify App Store Reviews & Merchant Churn Lead Gen"),
    ("whop", ["whop"], "Whop Communities, Clipping Campaigns & Creator Intelligence"),
    ("sec form d", ["form d", "sec filing", "edgar"], "SEC Form D Newly Funded Startups (Daily B2B Sales Trigger)"),
    ("hubspot marketplace", ["hubspot"], "HubSpot App Marketplace & Agency Partner Leads"),
    ("opengov", ["opengov"], "OpenGov Municipal Procurement Bids & Permits"),
    ("energov", ["energov", "tyler"], "Tyler EnerGov Municipal Building Permits (100s of US cities)"),
    ("accela", ["accela"], "Accela Citizen Access Municipal Building Permits"),
    ("sam.gov", ["sam.gov"], "SAM.gov Federal Contract Opportunities & Awards"),
    ("capterra", ["capterra"], "Capterra B2B Software Reviews (Competitor Churn Leads)"),
    ("fmcsa", ["fmcsa", "safer"], "FMCSA / DOT Trucking Carrier Fleet & Contact Enrichment"),
    ("dbpr", ["dbpr"], "Florida DBPR Licensed Contractors & Real Estate"),
    ("tdlr", ["tdlr"], "Texas TDLR Licensed Contractors & Trades Database"),
]


def query_apify_store(keyword: str, limit: int = 30) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote(keyword)
    url = f"https://api.apify.com/v2/store?search={encoded}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "omnibrain-apify-gap-scanner/2.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload.get("data", {}).get("items", [])


def analyze_targets() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for query, title_tokens, desc in TARGETS:
        try:
            items = query_apify_store(query)
        except Exception as exc:
            print(f"[warn] Failed '{query}': {exc}")
            continue

        title_matches = 0
        ppe_matches = 0
        users_30d = 0
        examples: list[str] = []

        for it in items:
            title_raw = it.get("title") or ""
            name_raw = it.get("name") or ""
            check = f"{title_raw} {name_raw}".lower()
            if not any(tok in check for tok in title_tokens):
                continue

            title_matches += 1
            stats = it.get("stats") or {}
            u30 = int(stats.get("totalUsers30Days") or 0)
            users_30d += u30
            model = (it.get("currentPricingInfo") or {}).get("pricingModel", "FREE")
            if model == "PAY_PER_EVENT":
                ppe_matches += 1
            if len(examples) < 2:
                examples.append(f"{title_raw} ({u30} u/30d)")

        buyers_per_ppe = round(users_30d / max(ppe_matches, 1), 1)
        rows.append(
            {
                "query": query,
                "desc": desc,
                "title_matches": title_matches,
                "ppe_matches": ppe_matches,
                "users_30d": users_30d,
                "buyers_per_ppe": buyers_per_ppe,
                "examples": examples,
            }
        )

    rows.sort(key=lambda r: (r["buyers_per_ppe"], -r["ppe_matches"]), reverse=True)
    return rows


def main() -> None:
    rows = analyze_targets()
    print("\n=== APIFY STORE B2B OPPORTUNITY RANKING (BY BUYERS PER COMPETITOR) ===\n")
    print(f"{'TARGET':<20} | {'PPE':>4} | {'30D USERS':>9} | {'USERS/ACTOR':>11} | TOP EXISTING ACTORS")
    print("-" * 114)
    for r in rows:
        ex_str = "; ".join(r["examples"]) if r["examples"] else "0 DIRECT ACTORS — WIDE OPEN!"
        print(
            f"{r['query']:<20} | {r['ppe_matches']:>4} | {r['users_30d']:>9} | "
            f"{r['buyers_per_ppe']:>11} | {ex_str[:62]}"
        )


if __name__ == "__main__":
    main()
