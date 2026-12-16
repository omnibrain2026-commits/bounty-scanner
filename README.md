# Bounty Sniper & Apify Gap Scanner

Zero-dependency CLI utilities for discovering:
1. **Unassigned GitHub Cash Bounties** (`scan_bounties.py`) — ranks fresh open issues by USD payout, age, and low comment competition.
2. **Underserved B2B Apify Store Verticals** (`scan_apify_gaps.py`) — audits live Apify Store supply, 30-day active buyer demand, and Pay-Per-Event competition across high-value B2B registries.

## Usage

```bash
python3 scan_bounties.py --min-usd 150 --max-comments 10 --days 45
python3 scan_apify_gaps.py
```
