"""SQLite store for proposals and reviewer decisions.

This is what makes daily re-runs safe:
  - every proposal has a stable key (see matcher.change_key)
  - a key that was already approved/applied/rejected is never re-proposed
  - a pending key is refreshed (latest evidence), not duplicated
  - a pending key that today's run no longer produces is marked 'stale'
    (e.g. someone already fixed it in the CRM by hand)
Second layer of safety: once a change is applied, the CRM itself matches the
website, so the matcher no longer generates that proposal at all.
"""
import json
import os
import sqlite3
from datetime import datetime, timezone

from .config import DEMO

DB_PATH = os.environ.get("BELLHAVEN_DB", os.path.join("out", "demo.db" if DEMO else "bellhaven.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    key          TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    category     TEXT NOT NULL,
    account_id   TEXT,
    slug         TEXT,
    title        TEXT NOT NULL,
    payload      TEXT NOT NULL,          -- full proposal JSON (changes, before, evidence)
    status       TEXT NOT NULL,          -- pending | approved | applied | failed | rejected | stale
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    decided_at   TEXT,
    comment      TEXT,
    result       TEXT,                   -- JSON: what was written (e.g. new account id)
    error        TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ran_at       TEXT NOT NULL,
    summary      TEXT NOT NULL
);
"""

DECIDED = ("approved", "applied", "rejected")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def connect(path=None):
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def sync_proposals(db, proposals, location_results):
    """Insert new proposals, refresh pending ones, skip decided ones. Returns a summary dict."""
    ts = now()
    seen, counts = set(), {"new": 0, "refreshed": 0, "skipped_decided": 0, "stale": 0}
    for p in proposals:
        seen.add(p["key"])
        row = db.execute("SELECT status FROM proposals WHERE key = ?", (p["key"],)).fetchone()
        if row is None:
            db.execute(
                "INSERT INTO proposals (key, kind, category, account_id, slug, title, payload, status, first_seen, last_seen)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                (p["key"], p["kind"], p["category"], p.get("account_id"), p.get("slug"), p["title"], json.dumps(p), ts, ts))
            counts["new"] += 1
        elif row["status"] in DECIDED:
            counts["skipped_decided"] += 1
        else:  # pending / failed / stale -> refresh with today's evidence
            db.execute("UPDATE proposals SET payload = ?, title = ?, last_seen = ?,"
                       " status = CASE WHEN status = 'stale' THEN 'pending' ELSE status END WHERE key = ?",
                       (json.dumps(p), p["title"], ts, p["key"]))
            counts["refreshed"] += 1
    for row in db.execute("SELECT key FROM proposals WHERE status = 'pending'").fetchall():
        if row["key"] not in seen:
            db.execute("UPDATE proposals SET status = 'stale', last_seen = ? WHERE key = ?", (ts, row["key"]))
            counts["stale"] += 1
    summary = {"proposals_generated": len(proposals), **counts, "locations": location_results}
    db.execute("INSERT INTO runs (ran_at, summary) VALUES (?, ?)", (ts, json.dumps(summary)))
    db.commit()
    return summary


def get(db, key):
    return db.execute("SELECT * FROM proposals WHERE key = ?", (key,)).fetchone()


def all_proposals(db):
    order = "CASE status WHEN 'pending' THEN 0 WHEN 'failed' THEN 1 WHEN 'applied' THEN 2 WHEN 'rejected' THEN 3 ELSE 4 END"
    return db.execute(f"SELECT * FROM proposals ORDER BY {order}, category, title").fetchall()


def last_run(db):
    return db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()


def set_status(db, key, status, comment=None, result=None, error=None):
    db.execute("UPDATE proposals SET status = ?, decided_at = ?, comment = COALESCE(?, comment),"
               " result = COALESCE(?, result), error = ? WHERE key = ?",
               (status, now(), comment, json.dumps(result) if result is not None else None, error, key))
    db.commit()


def reopen(db, key):
    """Put a rejected or stale proposal back to pending. Does not touch the CRM."""
    cur = db.execute(
        "UPDATE proposals SET status = 'pending', decided_at = NULL, error = NULL "
        "WHERE key = ? AND status IN ('rejected', 'stale')",
        (key,))
    db.commit()
    return cur.rowcount == 1
