"""Daily entry point: scrape + match + record proposals for review. Never writes to the CRM.

    CRM_TOKEN=... python -m pipeline.run
"""
import json

from . import store
from .propose import generate


def run(db=None):
    db = db or store.connect()
    locations, proposals, results = generate()
    summary = store.sync_proposals(db, proposals, results)
    return summary


def main():
    s = run()
    print(json.dumps({k: v for k, v in s.items() if k != "locations"}, indent=1))


if __name__ == "__main__":
    main()
