#!/usr/bin/env python3
"""
Apify Store Niche Gap Finder.

Queries Apify's public Store API across high-value B2B data verticals to find
underserved niches with real business demand and low Pay-Per-Event competition.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

VERTICALS = [
    ("building permits", "Municipal & county construction permit filings for home-service lead gen"),
    ("contractor license", "State contractor licensing boards (CSLB, DBPR, TDLR) for B2B outreach"),
    ("fmcsa", "DOT / FMCSA trucking & freight carrier authority / fleet data"),
    ("npi registry", "US Healthcare provider & clinic NPI lookup + enrichment"),
    ("procurement", "Government RFPs, municipal bids, and SAM.gov contract awards"),
    ("ucc filing", "Secretary of State LLC / UCC filings for SMB financing & B2B sales"),
    ("health inspection", "Restaurant & hospitality inspection filings for B2B vendor outreach"),
    ("commercial real estate", "CRE listings, auctions, and property tax / parcel data"),
    ("shopify leads", "E-commerce store tech-stack, contact & SKU enrichment"),
    ("chrome web store", "Extension & SaaS marketplace intelligence / review monitors"),
]


def query_apify_store(keyword: str, limit: int = 25) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote(keyword)
    url = f"https://api.apify.com/v2/store?search={encoded}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "omnibrain-apify-gap-scanner/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload.get("data", {}).get("items", [])


def analyze_verticals() -> list[dict[str, Any]]:
    report: list[dict[str, Any]] = []
    for kw, rationale in VERTICALS:
        try:
            items = query_apify_store(kw)
        except Exception as exc:
            print(f"[warn] Failed querying '{kw}': {exc}")
            continue

        total_actors = len(items)
        ppe_actors = 0
        active_30d_users = 0
        top_actor_examples: list[str] = []

        for it in items:
            stats = it.get("stats") or {}
            u30 = int(stats.get("totalUsers30Days") or 0)
            active_30d_users += u30
            pricing = it.get("currentPricingInfo") or {}
            model = pricing.get("pricingModel", "FREE")
            if model == "PAY_PER_EVENT":
                ppe_actors += 1
            if len(top_actor_examples) < 3:
                title = it.get("title") or it.get("name") or "unknown"
                top_actor_examples.append(f"{title} ({u30} 30d users, {model})")

        # High opportunity = low supply of modern PPE actors (< 6) or strong 30d user proof without saturation
        saturation_penalty = 1 + (ppe_actors * 1.8) + (total_actors * 0.35)
        demand_signal = 25 + min(active_30d_users, 800)
        opportunity_score = round(demand_signal / saturation_penalty, 2)

        report.append(
            {
                "keyword": kw,
                "rationale": rationale,
                "matching_actors": total_actors,
                "ppe_competitors": ppe_actors,
                "users_30d_sum": active_30d_users,
                "opportunity_score": opportunity_score,
                "top_examples": top_actor_examples,
            }
        )

    report.sort(key=lambda r: (r["ppe_competitors"], -r["users_30d_sum"]))
    return report


def main() -> None:
    rows = analyze_verticals()
    print("\n=== APIFY STORE B2B NICHE GAP REPORT ===\n")
    print(f"{'KEYWORD':<23} | {'ACTORS':>6} | {'PPE COMP':>8} | {'30D USERS':>9} | TOP EXISTING ACTORS")
    print("-" * 110)
    for r in rows:
        top_str = "; ".join(r["top_examples"][:2]) if r["top_examples"] else "NONE (Wide open!)"
        print(
            f"{r['keyword']:<23} | {r['matching_actors']:>6} | {r['ppe_competitors']:>8} | "
            f"{r['users_30d_sum']:>9} | {top_str[:58]}"
        )


if __name__ == "__main__":
    main()
