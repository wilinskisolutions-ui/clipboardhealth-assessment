"""Match website locations to CRM accounts and turn the differences into proposals.

Nothing here writes to the CRM. Output is a list of proposals, each with:
  key       stable id; a re-run produces the same key for the same proposed change,
            which is how already-decided items are skipped (see store.py)
  kind      update | reparent | chow | create | duplicate | missing | note
  category  confident_match | needs_fix | chow | new_location | duplicate | missing_from_website
  account_id / slug, title, changes, before, evidence

Matching rules, strongest first:
  1. Same city + state AND same normalized street  -> match
  2. Same city + state AND account already under Bellhaven AND name similarity >= 0.85
     -> match (covers a CRM billing address that differs, e.g. a PO box)
  Name similarity alone never matches an account outside Bellhaven. That avoids
  false merges like "Bellhaven of Carlisle, PA" vs "Bellhaven of New Carlisle, OH",
  or "Amberly Manor" in Hudson, OH vs "Amberly Manor" in Colorado Springs, CO.
"""
from datetime import date

from .config import BELLHAVEN_PARENT_NAME, NOTE_PREFIX
from .normalize import (crm_care_types, is_po_box, name_similarity, norm_city,
                        norm_name, norm_phone, norm_street)

NAME_ONLY_MATCH_THRESHOLD = 0.85
NAME_VARIANT_THRESHOLD = 0.75  # above: cosmetic variant; below: outdated/different name


GENERIC_NAME_WORDS = {"bellhaven", "of", "at", "and", "the", "senior", "living", "care", "center", "centre",
                      "health", "healthcare", "nursing", "rehab", "rehabilitation", "assisted", "new"}


def distinctive_words(name):
    return set(norm_name(name).split()) - GENERIC_NAME_WORDS


def is_parent_account(acct):
    return acct["name"].endswith("(Parent Account)")


def needs_chow(acct):
    """SOP: revenue history AND outstanding AR > 0 -> preserve old account, don't re-parent."""
    return (acct.get("lifetime_revenue") or 0) > 0 and (acct.get("outstanding_ar") or 0) > 0


def money(acct):
    return f"lifetime_revenue=${acct.get('lifetime_revenue') or 0:,}, outstanding_ar=${acct.get('outstanding_ar') or 0:,}"


def note_line(text):
    return f"{NOTE_PREFIX} {date.today().isoformat()}: {text}"


def change_key(kind, target, changes):
    """Stable key. Notes are excluded because they contain today's date."""
    sig = ",".join(f"{k}={v}" for k, v in sorted(changes.items()) if k != "note_append")
    return f"{kind}:{target}:{sig}"


def same_place(acct, loc):
    return norm_city(acct["billing_city"]) == norm_city(loc["city"]) and acct["billing_state"] == loc["state"]


class Matcher:
    def __init__(self, locations, accounts, contacts):
        self.locations = locations
        self.parents = {a["account_id"]: a for a in accounts if is_parent_account(a)}
        bellhaven = [a for a in self.parents.values() if a["name"] == BELLHAVEN_PARENT_NAME]
        if len(bellhaven) != 1:
            raise RuntimeError(f"Expected exactly one '{BELLHAVEN_PARENT_NAME}', found {len(bellhaven)}")
        self.bh_id = bellhaven[0]["account_id"]
        self.facilities = [a for a in accounts if not is_parent_account(a)]
        # Accounts already superseded (duplicate or CHOW'd) are out of the matching pool.
        # This is also what keeps re-runs from re-matching the old side of an approved CHOW.
        self.live = [a for a in self.facilities if not a["duplicate_of_account"] and not a["chow_current_account"]]
        self.contacts_by_account = {}
        for c in contacts:
            self.contacts_by_account.setdefault(c["account_id"], []).append(c)
        self.proposals = []
        self.location_results = []

    def parent_name(self, parent_id):
        return self.parents[parent_id]["name"] if parent_id in self.parents else "(no parent)"

    def describe(self, acct):
        return (f"{acct['name']} [{acct['account_id']}] · {acct['billing_street']}, {acct['billing_city']}, "
                f"{acct['billing_state']} {acct['billing_zip']} · parent: {self.parent_name(acct['parent_id'])} · "
                f"status: {acct['status']}")

    # ---------- candidate search ----------

    def candidates(self, loc):
        found = []
        for acct in self.live:
            if not same_place(acct, loc):
                continue
            sim = name_similarity(acct["name"], loc["name"])
            if norm_street(acct["billing_street"]) == norm_street(loc["street"]):
                found.append((acct, f"Address match: '{acct['billing_street']}' = website '{loc['street']}' ({loc['city']}, {loc['state']})"))
            elif acct["parent_id"] == self.bh_id and sim >= NAME_ONLY_MATCH_THRESHOLD:
                found.append((acct, f"Name match under Bellhaven parent ({sim:.0%} similar) in {loc['city']}, {loc['state']}; street differs"))
        return found

    def support_evidence(self, acct, loc):
        ev = []
        if norm_phone(acct["phone"]) and norm_phone(acct["phone"]) == norm_phone(loc["phone"]):
            ev.append(f"Phone matches website: {loc['phone']}")
        admin = norm_name(loc["administrator"])
        for c in self.contacts_by_account.get(acct["account_id"], []):
            if admin and norm_name(c["name"]) == admin:
                ev.append(f"CRM contact '{c['name']}' ({c['title']}) is the website's listed Administrator")
        if acct["billing_zip"] == loc["zip"]:
            ev.append(f"Zip matches: {loc['zip']}")
        return ev

    def pick_survivor(self, accts, loc):
        """Deterministic: under Bellhaven > has billing history > more contacts > phone match > exact street > lowest id."""
        def rank(a):
            return (
                a["parent_id"] != self.bh_id,
                not (a.get("lifetime_revenue") or 0) > 0,
                -len(self.contacts_by_account.get(a["account_id"], [])),
                norm_phone(a["phone"]) != norm_phone(loc["phone"]),
                a["billing_street"].strip().lower() != loc["street"].strip().lower(),
                a["account_id"],
            )
        ordered = sorted(accts, key=rank)
        return ordered[0], ordered[1:]

    def near_misses(self, loc):
        """Accounts that share a distinctive name word or the same city, shown so the reviewer
        can see what was considered and why it was NOT matched (e.g. Carlisle vs New Carlisle)."""
        loc_words = distinctive_words(loc["name"])
        out = []
        for acct in self.facilities:
            shared = loc_words & distinctive_words(acct["name"])
            if shared or same_place(acct, loc):
                out.append((len(shared), name_similarity(acct["name"], loc["name"]), acct))
        out.sort(key=lambda x: (-x[0], -x[1]))
        return [f"Considered but not matched (different address or city): {self.describe(a)}" for _, _, a in out[:3]]

    # ---------- proposal builders ----------

    def add(self, **p):
        p.setdefault("before", {})
        p.setdefault("changes", {})
        self.proposals.append(p)

    def new_account_fields(self, loc, extra_note):
        care = crm_care_types(loc["care_offerings"])
        return {
            "name": loc["name"],
            "parent_id": self.bh_id,
            "billing_street": loc["street"],
            "billing_city": loc["city"],
            "billing_state": loc["state"],
            "billing_zip": loc["zip"],
            "care_type": care[0] if care else "",
            "phone": loc["phone"],
            "status": "Active",
            "note": note_line(f"{extra_note} Source: {loc['url']}"),
        }

    def propose_create(self, loc):
        fields = self.new_account_fields(loc, "Created from Bellhaven website listing.")
        self.add(key=f"create:{loc['slug']}", kind="create", category="new_location", slug=loc["slug"],
                 account_id=None, title=f"Create account: {loc['name']} ({loc['city']}, {loc['state']})",
                 changes=fields,
                 evidence=[f"Website listing: {loc['url']}",
                           f"No CRM account at {loc['street']}, {loc['city']}, {loc['state']} {loc['zip']}"]
                          + self.near_misses(loc))

    def propose_duplicate(self, loser, survivor, loc, why):
        changes = {"duplicate_of_account": survivor["account_id"], "status": "Inactive",
                   "note_append": note_line(f"Duplicate of {survivor['account_id']} ({loc['name']}). Same facility per website listing.")}
        n_contacts = len(self.contacts_by_account.get(loser["account_id"], []))
        ev = [why, f"Survivor: {self.describe(survivor)}", f"Duplicate: {self.describe(loser)}",
              f"Duplicate has {n_contacts} contact(s); {money(loser)}"]
        if (loser.get("lifetime_revenue") or 0) > 0:
            ev.append("WARNING: duplicate has billing history — confirm with billing before inactivating")
        self.add(key=change_key("duplicate", loser["account_id"], changes), kind="duplicate", category="duplicate",
                 slug=loc["slug"], account_id=loser["account_id"],
                 title=f"Mark duplicate: {loser['name']} → keep {survivor['name']}",
                 changes=changes, before={k: loser[k] for k in ("duplicate_of_account", "status")}, evidence=ev,
                 contacts_to_move=[c["contact_id"] for c in self.contacts_by_account.get(loser["account_id"], [])])

    def propose_fixes(self, loc, acct, base_evidence):
        changes, ev = {}, list(base_evidence)
        proposals_before = len(self.proposals)
        if acct["name"] != loc["name"]:
            sim = name_similarity(acct["name"], loc["name"])
            label = "Name variant" if sim >= NAME_VARIANT_THRESHOLD else "Outdated name"
            changes["name"] = loc["name"]
            ev.append(f"{label}: CRM '{acct['name']}' vs website '{loc['name']}' ({sim:.0%} similar)")
        street_differs = norm_street(acct["billing_street"]) != norm_street(loc["street"])
        if street_differs and not is_po_box(acct["billing_street"]):
            changes["billing_street"] = loc["street"]
            ev.append(f"Street differs: CRM '{acct['billing_street']}' vs website '{loc['street']}'")
        if acct["billing_zip"] != loc["zip"]:
            changes["billing_zip"] = loc["zip"]
            ev.append(f"Zip differs: CRM {acct['billing_zip']} vs website {loc['zip']}")
        care = crm_care_types(loc["care_offerings"])
        if care and acct["care_type"] not in care:
            changes["care_type"] = care[0]
            ev.append(f"Care type: CRM '{acct['care_type']}' not in website offerings {loc['care_offerings']}")
        if acct["status"] != "Active":
            changes["status"] = "Active"
            ev.append(f"Status is '{acct['status']}' but facility is listed on the website")

        wrong_parent = acct["parent_id"] != self.bh_id
        if wrong_parent:
            ev.append(f"Parent is '{self.parent_name(acct['parent_id'])}', website lists it as a Bellhaven community")
            ev.append(f"Billing: {money(acct)}")

        if wrong_parent and needs_chow(acct):
            new_fields = self.new_account_fields(loc, f"CHOW successor of {acct['account_id']} ({acct['name']}, previously under {self.parent_name(acct['parent_id'])}).")
            self.add(key=f"chow:{acct['account_id']}:{loc['slug']}", kind="chow", category="chow", slug=loc["slug"],
                     account_id=acct["account_id"],
                     title=f"CHOW: {acct['name']} → new account under Bellhaven",
                     changes={"create": new_fields, "old_account": {"chow_current_account": "<new account id>"}},
                     before={"chow_current_account": acct["chow_current_account"], "parent": self.parent_name(acct["parent_id"])},
                     evidence=ev + ["SOP: revenue history AND outstanding AR > 0 → leave old account untouched, "
                                    "create new account under Bellhaven, set chow_current_account on old account"])
            return "chow"
        if wrong_parent:
            changes["parent_id"] = self.bh_id
            changes["note_append"] = note_line(f"Re-parented from {self.parent_name(acct['parent_id'])} to Bellhaven per website listing.")
            ev.append("SOP: no outstanding AR or no revenue history → re-parent existing account directly")
            self.add(key=change_key("reparent", acct["account_id"], changes), kind="reparent", category="needs_fix",
                     slug=loc["slug"], account_id=acct["account_id"],
                     title=f"Re-parent to Bellhaven: {acct['name']}" + (f" → '{loc['name']}'" if "name" in changes else ""),
                     changes=changes, before={k: acct.get(k) for k in changes if k != "note_append"}
                     | {"parent": self.parent_name(acct["parent_id"])}, evidence=ev)
            return "needs_fix"
        if street_differs and is_po_box(acct["billing_street"]):
            note = note_line(f"Website physical address: {loc['street']}, {loc['city']}, {loc['state']} {loc['zip']} (billing address kept as PO box).")
            if loc["street"] not in (acct["note"] or ""):
                self.add(key=f"note:{acct['account_id']}:street={loc['street']}", kind="note", category="needs_fix",
                         slug=loc["slug"], account_id=acct["account_id"],
                         title=f"Add physical-address note: {acct['name']}",
                         changes={"note_append": note}, before={"note": acct["note"]},
                         evidence=ev + [f"CRM billing_street is a PO box ('{acct['billing_street']}'); website shows '{loc['street']}'. "
                                        "Billing address can legitimately be a PO box, so it is kept."])
        if changes:
            self.add(key=change_key("update", acct["account_id"], changes), kind="update", category="needs_fix",
                     slug=loc["slug"], account_id=acct["account_id"], title=f"Update fields: {acct['name']}",
                     changes=changes, before={k: acct.get(k) for k in changes}, evidence=ev)
            return "needs_fix"
        return "needs_fix" if len(self.proposals) > proposals_before else "confident_match"

    def propose_missing(self, acct):
        """Account under Bellhaven that is not on the website."""
        successor = next((a for a in self.live if a["account_id"] != acct["account_id"]
                          and a["parent_id"] not in (self.bh_id, "") and a["billing_state"] == acct["billing_state"]
                          and norm_city(a["billing_city"]) == norm_city(acct["billing_city"])
                          and norm_street(a["billing_street"]) == norm_street(acct["billing_street"])), None)
        ev = [f"Not found among {len(self.locations)} communities on the Bellhaven website",
              f"CRM: {self.describe(acct)}", f"Billing: {money(acct)}"]
        if successor:
            ev.append(f"Same address now under another operator: {self.describe(successor)}")
            if needs_chow(acct):
                changes = {"chow_current_account": successor["account_id"]}
                self.add(key=change_key("chow_link", acct["account_id"], changes), kind="update", category="chow",
                         slug=None, account_id=acct["account_id"],
                         title=f"CHOW (sold): {acct['name']} → existing {successor['name']}",
                         changes=changes, before={"chow_current_account": acct["chow_current_account"]},
                         evidence=ev + ["SOP: revenue history AND outstanding AR > 0 → leave old account as-is; "
                                        "successor account already exists, so link to it instead of creating another"])
                return
            changes = {"duplicate_of_account": successor["account_id"], "status": "Inactive",
                       "note_append": note_line(f"Sold; facility now tracked as {successor['account_id']}.")}
            self.add(key=change_key("duplicate", acct["account_id"], changes), kind="duplicate", category="missing_from_website",
                     slug=None, account_id=acct["account_id"], title=f"Sold, superseded: {acct['name']} → {successor['name']}",
                     changes=changes, before={k: acct[k] for k in ("duplicate_of_account", "status")},
                     evidence=ev + ["No outstanding AR → no need to preserve; the successor account is the live record"],
                     contacts_to_move=[])
            return
        if acct["status"] == "Needs Review":
            return  # already flagged on an earlier run
        changes = {"status": "Needs Review",
                   "note_append": note_line("No longer listed on the Bellhaven website and no successor account found. "
                                            "Parent kept until ownership is confirmed.")}
        self.add(key=change_key("missing", acct["account_id"], changes), kind="missing", category="missing_from_website",
                 slug=None, account_id=acct["account_id"], title=f"Not on website: {acct['name']} → Needs Review",
                 changes=changes, before={"status": acct["status"]}, evidence=ev + ["No account at the same address under another operator"])

    # ---------- main ----------

    def run(self):
        matched = set()
        for loc in self.locations:
            cands = self.candidates(loc)
            if not cands:
                self.propose_create(loc)
                self.location_results.append({"slug": loc["slug"], "name": loc["name"], "result": "new_location", "accounts": []})
                continue
            accts = [a for a, _ in cands]
            matched |= {a["account_id"] for a in accts}
            survivor, losers = self.pick_survivor(accts, loc)
            why = dict((a["account_id"], reason) for a, reason in cands)
            for loser in losers:
                self.propose_duplicate(loser, survivor, loc, why[loser["account_id"]])
            base_ev = [f"Website: {loc['name']} · {loc['street']}, {loc['city']}, {loc['state']} {loc['zip']} · "
                       f"{', '.join(loc['care_offerings'])} · {loc['url']}",
                       why[survivor["account_id"]]] + self.support_evidence(survivor, loc)
            result = self.propose_fixes(loc, survivor, base_ev)
            if losers:
                result += "+duplicates"
            self.location_results.append({"slug": loc["slug"], "name": loc["name"], "result": result,
                                          "accounts": [survivor["account_id"]] + [l["account_id"] for l in losers]})
        for acct in self.live:
            if acct["parent_id"] == self.bh_id and acct["account_id"] not in matched:
                self.propose_missing(acct)
        return self.proposals


def build_proposals(locations, accounts, contacts):
    m = Matcher(locations, accounts, contacts)
    proposals = m.run()
    return proposals, m.location_results
