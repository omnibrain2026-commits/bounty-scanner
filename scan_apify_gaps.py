#!/usr/bin/env python3
"""
Apify Store Exact Title Gap Finder.

Checks strict Actor TITLE matches (not Apify's padded fallback results) across
high-value B2B registries and SaaS platforms to find verticals with < 5 direct
competitors and proven B2B buyer appetite.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

# (search_query, strict_title_tokens, target_description)
TARGETS = [
    ("brokercheck", ["brokercheck", "finra"], "FINRA BrokerCheck / SEC RIA Wealth Advisor Leads"),
    ("sec form d", ["form d", "sec filing", "edgar"], "SEC Form D Newly Funded Startups (Daily B2B Sales Trigger)"),
    ("fda 510k", ["fda", "510k", "510(k)", "warning letter"], "FDA 510(k) Clearances & Warning Letters (Medtech/Compliance Leads)"),
    ("energov", ["energov", "tyler"], "Tyler EnerGov Municipal Building Permits (Used by 100s of US cities)"),
    ("opengov", ["opengov"], "OpenGov Municipal Procurement Bids & Permits"),
    ("accela", ["accela"], "Accela Citizen Access Municipal Building Permits"),
    ("liquor license", ["liquor", "abc license", "tabc"], "State Liquor / Hospitality License Filings (POS & Vendor Leads)"),
    ("tdlr", ["tdlr"], "Texas TDLR Licensed Contractors & Trades Database"),
    ("dbpr", ["dbpr"], "Florida DBPR Licensed Contractors & Real Estate"),
    ("cslb", ["cslb"], "California CSLB Contractor License Registry"),
    ("fmcsa", ["fmcsa", "safer"], "FMCSA / DOT Trucking Carrier Fleet & Contact Enrichment"),
    ("sam.gov", ["sam.gov"], "SAM.gov Federal Contract Opportunities & Awards"),
    ("shopify app store", ["shopify app"], "Shopify App Store Reviews & Merchant Churn Leads"),
    ("capterra", ["capterra"], "Capterra B2B Software Reviews (Competitor Churn Leads)"),
]


def query_apify_store(keyword: str, limit: int = 30) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote(keyword)
    url = f"https://api.apify.com/v2/store?search={encoded}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "omnibrain-apify-gap-scanner/1.2"})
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

        rows.append(
            {
                "query": query,
                "desc": desc,
                "title_matches": title_matches,
                "ppe_matches": ppe_matches,
                "users_30d": users_30d,
                "examples": examples,
            }
        )

    rows.sort(key=lambda r: (r["ppe_matches"], -r["users_30d"]))
    return rows


def main() -> None:
    rows = analyze_targets()
    print("\n=== APIFY STORE STRICT TITLE-MATCH GAP REPORT ===\n")
    print(f"{'TARGET':<18} | {'ACTORS':>6} | {'PPE':>4} | {'30D USERS':>9} | EXISTING TITLE COMPETITORS")
    print("-" * 112)
    for r in rows:
        ex_str = "; ".join(r["examples"]) if r["examples"] else "0 DIRECT ACTORS — WIDE OPEN!"
        print(
            f"{r['query']:<18} | {r['title_matches']:>6} | {r['ppe_matches']:>4} | "
            f"{r['users_30d']:>9} | {ex_str[:66]}"
        )


if __name__ == "__main__":
    main()
