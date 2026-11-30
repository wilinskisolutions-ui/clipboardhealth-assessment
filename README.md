# Bellhaven ownership sync

Keeps the CRM's facility → parent-company links correct for Bellhaven Senior Living:
scrapes the Bellhaven website, matches each community to a CRM account, proposes fixes
with evidence, and writes only what a reviewer approves.

Python 3.9+ standard library only. No dependencies, no LLM calls in the pipeline.

## Run it

```bash
export CRM_TOKEN=bh_...            # your CRM sandbox token (never committed)
python3 -m pipeline.run            # scrape + match + queue proposals (read-only against the CRM)
python3 -m pipeline.review         # review app at http://localhost:8000
python3 -m pipeline.propose        # optional: dry run, prints every proposal with evidence
python3 -m unittest -v             # offline tests (snapshot data + fake CRM, no network)
```

Daily schedule: [`deploy/crontab`](deploy/crontab).

### Demo mode (no CRM writes)

Replays the full review flow against the CRM **as it was before any fixes** (`tests/fixtures`), with live website data.
Approvals are written to a local file (`out/demo_crm.json`), never to the CRM API. The review app shows a DEMO MODE banner.

```bash
export BELLHAVEN_DEMO=1            # PowerShell: $env:BELLHAVEN_DEMO = "1"
python3 -m pipeline.demo_crm --reset
python3 -m pipeline.run
python3 -m pipeline.review
```
Turn it off by unsetting `BELLHAVEN_DEMO` (PowerShell: `Remove-Item Env:BELLHAVEN_DEMO`).

## How it works

```
website ──scraper──┐
                   ├─ matcher ── proposals ── store (SQLite) ── review app ── Approve ── apply ── CRM API
CRM API (read) ────┘                                                      └─ Reject (recorded, never re-proposed)
```

| File | Role |
|---|---|
| `pipeline/scraper.py` | Paginated directory **plus** homepage/about links (Findlay is only announced on the homepage) |
| `pipeline/matcher.py` | Matching, classification, CHOW rule, duplicate survivor choice. Read-only. |
| `pipeline/store.py` | Proposal + decision history; what makes re-runs safe |
| `pipeline/apply.py` | The **only** code that writes to the CRM; runs on Approve |
| `pipeline/review.py` | Local review UI |
| `docs/data_findings.md` | What exploration turned up, and decisions agreed before building |

### Matching

1. **Same city + state AND same normalized street** (Road=Rd, Northwest=NW, Pk=Pike…) → match.
2. **Same city + state AND already under Bellhaven AND name ≥ 85% similar** → match
   (handles a billing address that legitimately differs, e.g. a PO box).
3. Name similarity alone **never** matches an account outside Bellhaven. This avoids false merges:
   Bellhaven of Carlisle, PA ≠ Bellhaven of New Carlisle, OH; Amberly Manor (Hudson, OH) ≠ Amberly Manor (Colorado Springs, CO);
   Bellhaven at Union Square (118 Union Square Dr) ≠ Union Square Senior Living (240 Market St, Juniper Point).
   These look-alikes are shown on the proposal as "considered but not matched" so the reviewer sees why.

Phone and administrator-name matches are shown as supporting evidence and used as tie-breakers only
(CRM phone numbers are mostly unreliable).

### Classifications → CRM actions

| Finding | Action |
|---|---|
| Confident match | nothing |
| Name variant / outdated name, zip, care type | PATCH the field(s) |
| Wrong parent, **no** revenue history or **no** outstanding AR | Re-parent the existing account |
| Wrong parent, revenue history **and** outstanding AR > 0 (CHOW SOP) | Leave old account untouched, create new account under Bellhaven, set `chow_current_account` on the old one |
| Several accounts for one facility | Keep one survivor; others get `duplicate_of_account` + `Inactive` + note; their contacts move to the survivor |
| On website, not in CRM | Create account under Bellhaven |
| Under Bellhaven, not on website, successor account exists at same address | CHOW SOP applies: AR + revenue → link `chow_current_account` to the existing successor (no new account) |
| Under Bellhaven, not on website, no successor | `Needs Review` + note; parent kept (absence from the website isn't proof of a sale) |

**Duplicate survivor rule** (deterministic): already under Bellhaven › has billing history › more contacts ›
phone matches website › exact street › lowest account id.

### Re-run safety

- Every proposal has a stable key built from the account and the proposed values (notes excluded, since they carry a date).
- The store skips keys already approved/applied/rejected; pending ones are refreshed, not duplicated.
  Pending proposals that a run no longer produces (someone fixed it by hand) are marked `stale`.
- Once applied, the CRM matches the website, so the matcher stops generating that change at all.
  Accounts marked as duplicates or CHOW'd drop out of the matching pool.
- Before writing, `apply` re-reads the account and refuses if the fields changed since the proposal was made.
- Partial failures (e.g. CHOW account created, link failed) record what succeeded so a retry doesn't create a second account.
- If the scrape returns almost nothing (site down / layout change), the run aborts instead of flagging every account as missing.

Tested: approving everything and re-running yields 0 new proposals; a rejected proposal is regenerated but skipped.

## Writeup

> Draft. Rewrite in your own words before submitting.

**Matching approach.** See above. The key design choice was address first, name second, and only trust a name-only
match for accounts already linked to Bellhaven. The data has deliberate look-alikes (Carlisle/New Carlisle,
two Amberly Manors, two Union Squares) that a fuzzy-name matcher would merge.

**Judgment calls.**
- Alliance and Coldwater: off the website with no successor → Needs Review rather than Inactive or un-parented.
- Ashtabula: CRM billing street is a PO box; kept it and added the physical address as a note.
- Sandusky: sold to Millstone with AR outstanding → CHOW link to the existing Millstone account instead of creating a third record.
- Kettering: three copies, none under Bellhaven, all $0 → survivor by the deterministic rule, re-parented and renamed.

**How I used AI tools.** _(fill in honestly)_

**What I'd build next.**
- Hosted review app with reviewer login and an audit log of who approved what.
- Run on more operators, with the parent-company list and website parsers as config.
- Alert when the scrape count drops or a run produces an unusual number of proposals.
- Phone/contact sync from the website (skipped here: CRM phones look unreliable, higher risk of noise).
