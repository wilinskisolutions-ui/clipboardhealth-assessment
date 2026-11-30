"""Write an APPROVED proposal back to the CRM. The only module that writes.

Called by the review app when a reviewer clicks Approve, never by the daily run.
Before writing, it re-reads the account and checks the fields still hold the
values the proposal was based on. If someone changed the account in the
meantime, it refuses instead of overwriting their change.
"""
from .config import crm_client

DISPLAY_ONLY = {"parent", "note"}  # keys in `before` shown to the reviewer but not checked


class StaleProposal(Exception):
    pass


class PartialApply(Exception):
    """Some writes succeeded before a failure. `result` records them so a retry skips them."""
    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


def _check_fresh(client, proposal):
    current = client.get_account(proposal["account_id"])
    for field, expected in proposal.get("before", {}).items():
        if field in DISPLAY_ONLY:
            continue
        if (current.get(field) or "") != (expected or ""):
            raise StaleProposal(f"{field} is now '{current.get(field)}' (proposal expected '{expected}'). "
                                "Re-run the pipeline to get a fresh proposal.")
    return current


def _patch_with_note(client, account_id, changes, current):
    fields = {k: v for k, v in changes.items() if k != "note_append"}
    if "note_append" in changes:
        existing = (current.get("note") or "").strip()
        fields["note"] = (existing + "\n" if existing else "") + changes["note_append"]
    return client.update_account(account_id, fields)


def _created_id(client, response, fields):
    """Read the new id from the POST response; if its shape is unexpected, find the account we just made."""
    data = response.get("data", response) if isinstance(response, dict) else {}
    if isinstance(data, dict) and data.get("account_id"):
        return data["account_id"]
    found = [a for a in client.list_accounts() if a.get("created_by_candidate")
             and a["name"] == fields["name"] and a["billing_street"] == fields["billing_street"]]
    if len(found) == 1:
        return found[0]["account_id"]
    raise RuntimeError(f"Account was created but its id could not be determined (response: {response!r}). "
                       "Check the CRM before retrying.")


def apply_proposal(proposal, previous_result=None, client=None):
    """Returns a dict describing what was written. Raises on failure."""
    client = client or crm_client()
    kind = proposal["kind"]
    changes = proposal["changes"]

    if kind == "create":
        return {"created_account_id": _created_id(client, client.create_account(changes), changes)}

    if kind == "chow":
        # SOP: old account stays exactly as it is, except the pointer to its successor.
        _check_fresh(client, proposal)
        new_id = (previous_result or {}).get("created_account_id")  # retry after partial failure: don't create twice
        if not new_id:
            new_id = _created_id(client, client.create_account(changes["create"]), changes["create"])
        try:
            client.update_account(proposal["account_id"], {"chow_current_account": new_id})
        except Exception as e:
            raise PartialApply(f"Created {new_id} but could not link old account: {e}", {"created_account_id": new_id}) from e
        return {"created_account_id": new_id, "old_account_id": proposal["account_id"],
                "old_account": {"chow_current_account": new_id}}

    # update / reparent / duplicate / missing / note: PATCH one existing account
    result = {"updated_account_id": proposal["account_id"],
              "fields": {k: v for k, v in changes.items() if k != "note_append"}}
    if not (previous_result or {}).get("account_patched"):  # retry: account already done, only contacts left
        current = _check_fresh(client, proposal)
        _patch_with_note(client, proposal["account_id"], changes, current)
    result["account_patched"] = True

    if kind == "duplicate" and proposal.get("contacts_to_move"):
        survivor = changes["duplicate_of_account"]
        try:
            for contact_id in proposal["contacts_to_move"]:
                client.update_contact(contact_id, {"account_id": survivor})
        except Exception as e:
            raise PartialApply(f"Account updated, but moving contacts failed: {e}", result) from e
        result["contacts_moved_to_survivor"] = proposal["contacts_to_move"]
    return result
