"""Demo mode: a local stand-in for the CRM API, seeded with the CRM as it was BEFORE any fixes.

Turn on with BELLHAVEN_DEMO=1. Same functions as pipeline.crm, but every read and
write goes to out/demo_crm.json on this machine. Nothing is sent to the real CRM.
Reset with:  python -m pipeline.demo_crm --reset
"""
import copy
import json
import os
import sys
import uuid

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "fixtures")
STATE = os.path.join("out", "demo_crm.json")


def _load():
    if not os.path.exists(STATE):
        reset()
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def _save(state):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)


def reset():
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(os.path.join(FIXTURES, "accounts.json"), encoding="utf-8") as f:
        accounts = json.load(f)
    with open(os.path.join(FIXTURES, "contacts.json"), encoding="utf-8") as f:
        contacts = json.load(f)
    _save({"accounts": accounts, "contacts": contacts})


def list_accounts():
    return copy.deepcopy(_load()["accounts"])


def list_contacts():
    return copy.deepcopy(_load()["contacts"])


def get_account(account_id):
    return next(a for a in _load()["accounts"] if a["account_id"] == account_id)


def update_account(account_id, fields):
    state = _load()
    acct = next(a for a in state["accounts"] if a["account_id"] == account_id)
    acct.update(fields)
    _save(state)
    return acct


def create_account(fields):
    state = _load()
    acct = {"account_id": "001DEMO" + uuid.uuid4().hex[:11].upper(), "duplicate_of_account": "",
            "chow_current_account": "", "lifetime_revenue": 0, "outstanding_ar": 0, "note": "",
            "phone": "", "created_by_candidate": True, **fields}
    state["accounts"].append(acct)
    _save(state)
    return acct


def update_contact(contact_id, fields):
    state = _load()
    contact = next(c for c in state["contacts"] if c["contact_id"] == contact_id)
    contact.update(fields)
    _save(state)
    return contact


if __name__ == "__main__":
    if "--reset" in sys.argv:
        reset()
        for path in ("out/demo.db",):
            if os.path.exists(path):
                os.remove(path)
        print("Demo CRM and demo review queue reset to the original (pre-fix) data.")
