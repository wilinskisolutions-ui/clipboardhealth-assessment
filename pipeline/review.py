"""Local review app. Approve writes to the CRM; Reject records the decision. Nothing writes without a click.

    CRM_TOKEN=... python -m pipeline.review      # then open http://localhost:8000
"""
import html
import json
import traceback
import urllib.parse
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import store
from .apply import apply_proposal
from .config import BASE_URL, DEMO, crm_token
from .run import run as run_pipeline

PORT = 8000
CATEGORY_LABELS = {
    "needs_fix": "Needs fix", "chow": "CHOW", "new_location": "New location",
    "duplicate": "Duplicate", "missing_from_website": "Not on website", "confident_match": "Confident match",
}
DEMO_BANNER = ("<div class='demo'><b>DEMO MODE</b> · Using the CRM as it was before any fixes. "
               "Approve writes to a local copy on this computer only. Nothing is sent to the real CRM.</div>")
FILTERS = ["pending", "applied", "rejected", "failed", "stale", "all"]

CSS = """
:root { --ink:#1f2430; --muted:#667085; --line:#e4e7ec; --bg:#f6f7f9; --card:#fff; --accent:#2e5d50;
        --ok:#157347; --bad:#b42318; --warn:#b54708; --chip:#eef2f6; }
* { box-sizing:border-box; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--ink); font-size:14px; line-height:1.5; }
header { background:var(--accent); color:#fff; padding:14px 24px; display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }
header h1 { margin:0; font-size:18px; }
header form { margin:0; }
.wrap { max-width:1000px; margin:0 auto; padding:20px 16px 80px; }
.meta { color:var(--muted); margin-bottom:12px; }
.tabs a { display:inline-block; padding:6px 12px; margin:0 6px 8px 0; border-radius:999px; background:var(--chip); color:var(--ink); text-decoration:none; }
.tabs a.on { background:var(--ink); color:#fff; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px 18px; margin:14px 0; }
.card h2 { font-size:15px; margin:4px 0 8px; }
.badge { display:inline-block; font-size:11.5px; font-weight:600; padding:2px 9px; border-radius:999px; background:var(--chip); margin-right:6px; }
.b-chow { background:#fef0c7; color:#93370d; } .b-duplicate { background:#f4ebff; color:#53389e; }
.b-new_location { background:#d1fadf; color:#05603a; } .b-missing_from_website { background:#fee4e2; color:#912018; }
.b-needs_fix { background:#d1e9ff; color:#175cd3; }
.s-applied { color:var(--ok); font-weight:600; } .s-rejected { color:var(--bad); font-weight:600; }
.s-failed { color:var(--warn); font-weight:600; } .s-pending { color:var(--muted); font-weight:600; } .s-stale { color:var(--muted); }
table { border-collapse:collapse; width:100%; margin:8px 0; font-size:13px; }
th, td { text-align:left; padding:5px 8px; border-bottom:1px solid var(--line); vertical-align:top; word-break:break-word; }
th { color:var(--muted); font-weight:600; width:22%; }
td.old { color:var(--bad); text-decoration:line-through; } td.new { color:var(--ok); font-weight:600; }
ul.ev { margin:6px 0; padding-left:18px; color:#344054; } ul.ev li { margin-bottom:3px; }
.actions { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:10px; }
.actions input[type=text] { flex:1; min-width:180px; padding:7px 9px; border:1px solid var(--line); border-radius:6px; }
button { border:0; border-radius:6px; padding:8px 16px; font-weight:600; cursor:pointer; color:#fff; }
.approve { background:var(--ok); } .reject { background:var(--bad); } .run { background:#fff; color:var(--accent); }
.undo { background:#fff; color:var(--ink); border:1px solid var(--line); }
.search { display:flex; gap:8px; align-items:center; margin:2px 0 8px; }
.search input { flex:1; min-width:180px; padding:8px 10px; border:1px solid var(--line); border-radius:6px; font-size:14px; }
.search button { background:var(--ink); }
.small { font-size:12px; color:var(--muted); } a { color:#175cd3; }
.demo { background:#fef0c7; border:1px solid #f79009; color:#7a2e0e; border-radius:8px; padding:10px 14px; margin-bottom:12px; }
.err { background:#fffaeb; border-left:3px solid var(--warn); padding:8px 10px; margin-top:8px; }
"""


def esc(v):
    return html.escape("" if v is None else str(v))


def matches_query(row, query):
    """Case-insensitive substring match across the proposal text shown to the reviewer."""
    query = (query or "").strip().lower()
    if not query:
        return True
    parts = [row["title"], row["account_id"] or "", row["kind"], row["category"], row["comment"] or "", row["payload"]]
    if row["result"]:
        parts.append(row["result"])
    return query in " ".join(parts).lower()


def crm_link(account_id):
    if not account_id:
        return ""
    if DEMO:  # demo writes go to a local copy; the real CRM browser would show different data
        return f"{esc(account_id)} (demo copy)"
    return f'<a href="{BASE_URL}/crm/{crm_token()}/accounts/{esc(account_id)}" target="_blank">{esc(account_id)} ↗</a>'


def change_rows(p):
    """(field, current, proposed) rows for the before/after table."""
    kind, changes, before = p["kind"], p["changes"], p.get("before", {})
    if kind == "create":
        return [(k, "", v) for k, v in changes.items()]
    if kind == "chow":
        rows = [(f"NEW account · {k}", "", v) for k, v in changes["create"].items()]
        rows.append(("OLD account · chow_current_account", before.get("chow_current_account", ""), "id of the new account"))
        rows.append(("OLD account · everything else", "", "unchanged (kept for billing)"))
        return rows
    rows = []
    for k, v in changes.items():
        if k == "note_append":
            rows.append(("note (append)", "", v))
        elif k == "parent_id":
            rows.append(("parent", before.get("parent", ""), f"Bellhaven Senior Living ({v})"))
        else:
            rows.append((k, before.get(k, ""), v))
    return rows


def render_card(row):
    p = json.loads(row["payload"])
    status = row["status"]
    cat = p["category"]
    rows = "".join(f"<tr><th>{esc(f)}</th><td class='old'>{esc(o)}</td><td class='new'>{esc(n)}</td></tr>"
                   for f, o, n in change_rows(p))
    evidence = "".join(f"<li>{esc(e)}</li>" for e in p["evidence"])
    if p.get("contacts_to_move"):
        evidence += f"<li>On approve, {len(p['contacts_to_move'])} contact(s) move to the surviving account</li>"
    out = [f"<div class='card' id='{esc(row['key'])}'>",
           f"<span class='badge b-{esc(cat)}'>{esc(CATEGORY_LABELS.get(cat, cat))}</span>"
           f"<span class='s-{esc(status)}'>{esc(status.upper())}</span>",
           f"<h2>{esc(p['title'])}</h2>",
           f"<div class='small'>Account: {crm_link(p.get('account_id')) or 'new'} · first seen {esc(row['first_seen'])}</div>",
           f"<table><tr><th>Field</th><th>Current</th><th>Proposed</th></tr>{rows}</table>",
           f"<div class='small'><b>Evidence</b></div><ul class='ev'>{evidence}</ul>"]
    if row["result"]:
        res = json.loads(row["result"])
        links = " · ".join(f"{k}: {crm_link(v)}" for k, v in res.items() if k.endswith("account_id"))
        out.append(f"<div class='small'>Written to CRM {esc(row['decided_at'])} · {links}</div>")
    if row["comment"]:
        out.append(f"<div class='small'>Reviewer note: {esc(row['comment'])}</div>")
    if row["error"]:
        out.append(f"<div class='err'><b>Last attempt failed:</b> {esc(row['error'])}</div>")
    if status in ("pending", "failed"):
        out.append(f"""<form method="post" action="/decide" class="actions">
            <input type="hidden" name="key" value="{esc(row['key'])}">
            <input type="text" name="comment" placeholder="Optional note (why)">
            <button class="approve" name="action" value="approve">Approve &amp; write to CRM</button>
            <button class="reject" name="action" value="reject">Reject</button></form>""")
    if status in ("rejected", "stale"):
        out.append(f"""<form method="post" action="/decide" class="actions">
            <input type="hidden" name="key" value="{esc(row['key'])}">
            <button class="undo" name="action" value="undo">Undo to pending</button></form>""")
    out.append("</div>")
    return "".join(out)


def render_page(db, flt, flash="", query=""):
    rows = store.all_proposals(db)
    counts = Counter(r["status"] for r in rows)
    shown = [r for r in rows if flt == "all" or r["status"] == flt]
    query = (query or "").strip()
    if flt == "applied" and query:
        shown = [r for r in shown if matches_query(r, query)]
    run = store.last_run(db)
    run_info = "never"
    if run:
        s = json.loads(run["summary"])
        run_info = (f"{esc(run['ran_at'])} · {len(s['locations'])} website locations · "
                    f"{s['new']} new, {s['refreshed']} still pending, {s['skipped_decided']} already decided (skipped), {s['stale']} stale")
    tabs = "".join(f"<a class='{'on' if f == flt else ''}' href='/?f={f}'>{f.title()} ({len(rows) if f == 'all' else counts.get(f, 0)})</a>"
                   for f in FILTERS)
    search = ""
    if flt == "applied":
        applied_count = counts.get("applied", 0)
        hint = f"<div class='small'>Showing {len(shown)} of {applied_count}. <a href='/?f=applied'>Clear</a></div>" if query else ""
        search = f"""<form class="search" method="get" action="/">
            <input type="hidden" name="f" value="applied">
            <input type="search" name="q" value="{esc(query)}" placeholder="Search applied by name, city, or account" autofocus>
            <button type="submit">Search</button></form>{hint}"""
    if shown:
        cards = "".join(render_card(r) for r in shown)
    elif flt == "applied" and query:
        cards = f"<p class='meta'>No applied proposals match {esc(query)!r}.</p>"
    else:
        cards = "<p class='meta'>Nothing here.</p>"
    flash_html = f"<div class='err'>{esc(flash)}</div>" if flash else ""
    crm_browser = ("Demo data: original CRM snapshot, stored locally" if DEMO else
                   f'<a href="{BASE_URL}/crm/{crm_token()}/accounts" target="_blank">Open CRM browser ↗</a>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Bellhaven Review</title><style>{CSS}</style></head>
<body><header><h1>Bellhaven ownership review</h1>
<form method="post" action="/run"><button class="run">Run pipeline now</button></form></header>
<div class="wrap">{DEMO_BANNER if DEMO else ""}<div class="meta">Last run: {run_info} · {crm_browser}</div>
{flash_html}<div class="tabs">{tabs}</div>{search}{cards}</div></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location):
        self._send(303, "", headers={"Location": location})

    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        flt = q.get("f", ["pending"])[0]
        if flt not in FILTERS:
            flt = "pending"
        with store.connect() as db:
            self._send(200, render_page(db, flt, q.get("msg", [""])[0], q.get("q", [""])[0]))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode()).items()}
        path = urllib.parse.urlparse(self.path).path
        if path == "/run":
            try:
                run_pipeline()
                return self._redirect("/?f=pending")
            except BaseException as e:  # SystemExit from the scrape safety check included
                return self._redirect("/?f=pending&msg=" + urllib.parse.quote(f"Pipeline run failed: {e}"))
        if path == "/decide":
            return self._decide(form)
        self._send(404, "not found")

    def _decide(self, form):
        key, action, comment = form.get("key"), form.get("action"), form.get("comment") or None
        with store.connect() as db:
            row = store.get(db, key)
            if row is None:
                return self._redirect("/?f=all&msg=" + urllib.parse.quote("Already decided or unknown proposal"))
            if action == "undo":
                if store.reopen(db, key):
                    return self._redirect("/?f=pending")
                return self._redirect("/?f=all&msg=" + urllib.parse.quote("Only rejected or stale proposals can be undone"))
            if row["status"] not in ("pending", "failed"):
                return self._redirect("/?f=all&msg=" + urllib.parse.quote("Already decided or unknown proposal"))
            if action == "reject":
                store.set_status(db, key, "rejected", comment=comment)
                return self._redirect("/?f=pending")
            if action == "approve":
                store.set_status(db, key, "approved", comment=comment)
                previous = json.loads(row["result"]) if row["result"] else None
                try:
                    result = apply_proposal(json.loads(row["payload"]), previous_result=previous)
                    store.set_status(db, key, "applied", result=result)
                except Exception as e:
                    traceback.print_exc()
                    store.set_status(db, key, "failed", error=str(e), result=getattr(e, "result", None))
                return self._redirect(f"/?f=pending#{urllib.parse.quote(key)}")
        self._send(400, "bad action")


def main():
    crm_token()  # fail fast if not configured
    print(("DEMO MODE (local copy, nothing sent to the CRM). " if DEMO else "") + f"Review app on http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
