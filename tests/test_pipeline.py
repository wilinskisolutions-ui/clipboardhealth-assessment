"""Offline tests against a snapshot of the untouched CRM + website. No network, no real CRM writes.

    python -m unittest -v
"""
import copy
import json
import os
import tempfile
import unittest

from pipeline import store
from pipeline.apply import StaleProposal, apply_proposal
from pipeline.matcher import build_proposals
from pipeline.review import matches_query

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


class FakeCRM:
    """In-memory stand-in for pipeline.crm."""

    def __init__(self, accounts, contacts):
        self.accounts = {a["account_id"]: copy.deepcopy(a) for a in accounts}
        self.contacts = {c["contact_id"]: copy.deepcopy(c) for c in contacts}
        self.created = 0

    def get_account(self, account_id):
        return copy.deepcopy(self.accounts[account_id])

    def update_account(self, account_id, fields):
        self.accounts[account_id].update(fields)
        return self.accounts[account_id]

    def create_account(self, fields):
        self.created += 1
        acct = {"account_id": f"001NEW{self.created:012d}", "duplicate_of_account": "", "chow_current_account": "",
                "lifetime_revenue": 0, "outstanding_ar": 0, "note": "", "phone": "", **fields}
        self.accounts[acct["account_id"]] = acct
        return acct

    def update_contact(self, contact_id, fields):
        self.contacts[contact_id].update(fields)
        return self.contacts[contact_id]

    def list_accounts(self):
        return list(copy.deepcopy(self.accounts).values())

    def list_contacts(self):
        return list(copy.deepcopy(self.contacts).values())


class MatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proposals, cls.results = build_proposals(load("locations.json"), load("accounts.json"), load("contacts.json"))
        cls.by_title = {p["title"]: p for p in cls.proposals}

    def find(self, kind, text):
        hits = [p for p in self.proposals if p["kind"] == kind and text in p["title"]]
        self.assertEqual(len(hits), 1, f"expected one {kind} proposal mentioning {text!r}, got {[p['title'] for p in hits]}")
        return hits[0]

    def test_every_location_classified(self):
        self.assertEqual(len(self.results), 35)  # 34 in directory + Findlay from the homepage

    def test_lookalikes_are_new_accounts_not_matches(self):
        for name in ("Bellhaven of Carlisle", "Amberly Manor", "Bellhaven at Union Square", "Bellhaven of Batavia"):
            self.find("create", name)

    def test_chow_when_revenue_and_ar(self):
        for name in ("Tiffin", "Marietta"):
            p = self.find("chow", name)
            self.assertEqual(p["changes"]["create"]["parent_id"], "0015QAPLGS3FVYEEEM")

    def test_direct_reparent_when_no_ar(self):
        for name in ("Lima", "Findlay", "Zanesville", "Kettering"):
            self.assertEqual(self.find("reparent", name)["changes"]["parent_id"], "0015QAPLGS3FVYEEEM")

    def test_sold_facility_links_to_existing_successor(self):
        p = self.find("update", "Sandusky")
        self.assertEqual(p["changes"], {"chow_current_account": "0017JP8Z1UQ763BVK3"})

    def test_duplicate_survivor_is_deterministic(self):
        p = self.find("duplicate", "Owosso")
        self.assertEqual(p["account_id"], "001QU150PM4Z15UA71")
        self.assertEqual(p["changes"]["duplicate_of_account"], "001EGU7BMJ942ZTRE6")


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = store.connect(os.path.join(self.tmp.name, "t.db"))
        self.crm = FakeCRM(load("accounts.json"), load("contacts.json"))
        self.locations = load("locations.json")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_pipeline(self):
        proposals, results = build_proposals(self.locations, self.crm.list_accounts(), self.crm.list_contacts())
        return store.sync_proposals(self.db, proposals, results)

    def test_reopen_puts_rejected_and_stale_back_to_pending(self):
        self.run_pipeline()
        rows = store.all_proposals(self.db)
        rejected, stale = rows[0]["key"], rows[1]["key"]
        store.set_status(self.db, rejected, "rejected", comment="no")
        self.db.execute("UPDATE proposals SET status = 'stale' WHERE key = ?", (stale,))
        self.db.commit()

        self.assertTrue(store.reopen(self.db, rejected))
        self.assertTrue(store.reopen(self.db, stale))
        self.assertEqual(store.get(self.db, rejected)["status"], "pending")
        self.assertIsNone(store.get(self.db, rejected)["decided_at"])
        self.assertEqual(store.get(self.db, stale)["status"], "pending")

        store.set_status(self.db, rejected, "applied")
        self.assertFalse(store.reopen(self.db, rejected))
        self.assertEqual(store.get(self.db, rejected)["status"], "applied")

    def test_rerun_does_not_repropose_decided_items(self):
        first = self.run_pipeline()
        self.assertEqual(first["new"], 29)
        rows = store.all_proposals(self.db)
        rejected = rows[0]["key"]
        for row in rows:
            if row["key"] == rejected:
                store.set_status(self.db, row["key"], "rejected")
            else:
                result = apply_proposal(json.loads(row["payload"]), client=self.crm)
                store.set_status(self.db, row["key"], "applied", result=result)

        second = self.run_pipeline()
        self.assertEqual(second["new"], 0)
        self.assertEqual(second["skipped_decided"], 1)  # the rejected one is generated again but skipped
        self.assertEqual(store.get(self.db, rejected)["status"], "rejected")

    def test_chow_leaves_old_account_untouched(self):
        self.run_pipeline()
        row = next(r for r in store.all_proposals(self.db) if r["kind"] == "chow" and "Tiffin" in r["title"])
        old_before = self.crm.get_account("001U6RW32TY0WSXZZB")
        result = apply_proposal(json.loads(row["payload"]), client=self.crm)
        old_after = self.crm.get_account("001U6RW32TY0WSXZZB")
        new = self.crm.get_account(result["created_account_id"])
        self.assertEqual(old_after["chow_current_account"], new["account_id"])
        old_after["chow_current_account"] = ""
        self.assertEqual(old_after, old_before)  # nothing else changed, parent still Cedar Trail
        self.assertEqual(new["parent_id"], "0015QAPLGS3FVYEEEM")

    def test_stale_proposal_refuses_to_overwrite(self):
        self.run_pipeline()
        row = next(r for r in store.all_proposals(self.db) if r["kind"] == "reparent" and "Lima" in r["title"])
        self.crm.update_account("001LGFPBJY4N9MB6KL", {"parent_id": "001YRHHXQ5HJ0TCL2U"})  # someone else edited it
        with self.assertRaises(StaleProposal):
            apply_proposal(json.loads(row["payload"]), client=self.crm)

    def test_duplicate_moves_contacts_to_survivor(self):
        self.run_pipeline()
        row = next(r for r in store.all_proposals(self.db) if r["kind"] == "duplicate" and "Owosso" in r["title"])
        apply_proposal(json.loads(row["payload"]), client=self.crm)
        moved = [c for c in self.crm.contacts.values() if c["name"] == "Tricia Lindqvist"][0]
        self.assertEqual(moved["account_id"], "001EGU7BMJ942ZTRE6")
        self.assertEqual(self.crm.get_account("001QU150PM4Z15UA71")["status"], "Inactive")


class SearchTests(unittest.TestCase):
    def row(self, **extra):
        base = {
            "title": "CHOW: Bellhaven of Marietta",
            "account_id": "001A34WFSUYHCRBLFT",
            "kind": "chow", "category": "chow", "comment": None,
            "payload": json.dumps({"evidence": ["805 Colegate Dr, Marietta, OH"]}),
            "result": None,
        }
        base.update(extra)
        return base

    def test_blank_query_matches_everything(self):
        self.assertTrue(matches_query(self.row(), "  "))

    def test_matches_title_account_and_payload(self):
        row = self.row()
        self.assertTrue(matches_query(row, "marietta"))
        self.assertTrue(matches_query(row, "001A34"))
        self.assertTrue(matches_query(row, "colegate"))

    def test_miss_stays_hidden(self):
        self.assertFalse(matches_query(self.row(), "sandusky"))


if __name__ == "__main__":
    unittest.main()
