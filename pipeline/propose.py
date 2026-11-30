"""Dry run: scrape + match, print proposals, write out/proposals.json. Never writes to the CRM.

    CRM_TOKEN=... python -m pipeline.propose
"""
import json
import os
import sys
from collections import Counter

from .config import crm_client
from .matcher import build_proposals
from .scraper import scrape_locations


def generate():
    locations = scrape_locations()
    client = crm_client()
    accounts = client.list_accounts()
    contacts = client.list_contacts()
    # Safety: if the website scrape breaks (layout change, outage), every Bellhaven
    # account would look "missing". Refuse to propose anything in that case.
    if len(locations) < 10:
        raise SystemExit(f"Only {len(locations)} locations scraped; refusing to generate proposals.")
    proposals, results = build_proposals(locations, accounts, contacts)
    return locations, proposals, results


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    locations, proposals, results = generate()
    os.makedirs("out", exist_ok=True)
    with open("out/proposals.json", "w", encoding="utf-8") as f:
        json.dump({"locations": locations, "location_results": results, "proposals": proposals}, f, indent=1)

    print(f"{len(locations)} website locations")
    for r, n in sorted(Counter(r["result"] for r in results).items()):
        print(f"  {r:32} {n}")
    print(f"\n{len(proposals)} proposals")
    for p in proposals:
        print(f"\n[{p['category']}/{p['kind']}] {p['title']}")
        print(f"   key: {p['key']}")
        print(f"   changes: {json.dumps(p['changes'])[:300]}")
        for e in p["evidence"]:
            print(f"   - {e}")


if __name__ == "__main__":
    main()
