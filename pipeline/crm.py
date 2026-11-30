"""Minimal client for the CRM sandbox API."""
import json
import urllib.error
import urllib.parse
import urllib.request

from .config import API_URL, crm_token


def _request(method, path, params=None, body=None):
    url = API_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {crm_token()}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {e.read().decode()[:500]}") from None


def _get_all(path, params=None):
    rows, page = [], 1
    while True:
        res = _request("GET", path, {**(params or {}), "page": page, "page_size": 100})
        rows += res["data"]
        if not res["data"] or len(rows) >= res["total"]:
            return rows
        page += 1


def list_accounts():
    return _get_all("/accounts")


def list_contacts():
    return _get_all("/contacts")


def get_account(account_id):
    return _request("GET", f"/accounts/{account_id}")


def update_account(account_id, fields):
    return _request("PATCH", f"/accounts/{account_id}", body=fields)


def create_account(fields):
    return _request("POST", "/accounts", body=fields)


def update_contact(contact_id, fields):
    return _request("PATCH", f"/contacts/{contact_id}", body=fields)
