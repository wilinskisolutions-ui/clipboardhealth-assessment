# Bellhaven ownership sync

Keeps the CRM's facility → parent-company links correct for Bellhaven Senior Living:
scrapes the Bellhaven website, matches each community to a CRM account, proposes fixes
with evidence, and writes only what a reviewer approves.

Python 3.9+ standard library only. No dependencies, no LLM calls in the pipeline.

## Run it

```bash
export CRM_TOKEN=bh_...            # your CRM sandbox token (never committed). PowerShell: $env:CRM_TOKEN = "bh_..."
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
| `pipeline/review.py` | Local review UI: approve / reject with a note, undo a rejection, search applied changes |
| `pipeline/demo_crm.py` | Demo mode: local copy of the pre-fix CRM, no API writes |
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
"Undo" moves a rejected or stale proposal back to pending (local decision only; it never touches the CRM).

## Writeup

**Result.** The first run found 29 problems across the 35 website locations; 12 locations already matched cleanly.
I reviewed and approved all 29, and a re-run against the CRM now returns 35 confident matches and 0 proposals.

| Change | Count |
|---|---|
| Name fixes (3 outdated names, 4 spelling variants) | 7 |
| Duplicates marked Inactive + `duplicate_of_account` | 7 (Owosso 1, Port Clinton 1, Erie 1, Monroe 2, Kettering 2) |
| Re-parented to Bellhaven (no outstanding AR) | 4 (Lima, Zanesville, Findlay, Kettering) |
| CHOW (revenue + outstanding AR) | 3 (Tiffin and Marietta: new account + link; Sandusky: link to existing Millstone account) |
| New accounts | 4 (Batavia, Carlisle, Amberly Manor in Hudson OH, Union Square) |
| Not on website, no successor → Needs Review | 2 (Alliance, Coldwater) |
| Zip fix / address note | 2 (Portsmouth, Ashtabula) |

**Matching approach.** Address first, name second. A location matches a CRM account when city, state and the
normalized street agree. Name similarity is only a fallback, and only for accounts already under Bellhaven.
The data has deliberate look-alikes (Carlisle vs New Carlisle, two Amberly Manors, two Union Squares) that a
fuzzy-name matcher would merge; each proposal lists the look-alikes it considered and why they were not matched.

**CHOW / billing SOP.** Re-parenting checks billing first. Revenue history AND outstanding AR > 0 → the old account
stays exactly as it is for billing, a new account is created under Bellhaven, and `chow_current_account` on the old
account points to it. Otherwise the existing account is re-parented directly (e.g. Lima: $47k revenue, $0 AR).

**Judgment calls.**
- Alliance and Coldwater: gone from the website, no successor found → Needs Review, parent kept. Absence from the website isn't proof of a sale.
- Union Square: same name token and city as a Juniper Point account but a different street → treated as a different facility.
- Ashtabula: CRM billing street is a PO box, which can be correct for billing → kept, physical address added as a note.
- Sandusky: sold to Millstone with AR outstanding → linked to the existing Millstone account instead of creating a third record.
- Kettering: three copies, none under Bellhaven, all $0 → survivor picked by the deterministic rule, then renamed and re-parented.

**Demo videos.** Both CRM fixes shown in video 1 (Wooster name, Saline zip) were test errors I introduced after the
real queue was already approved, so there was something to approve on camera. Video 2 was recorded in demo mode
(original data replayed locally, no CRM writes); a reject never writes to the CRM, it's only recorded so it isn't proposed again.

**How I used AI tools.** I used Claude Code to explore the data, build the pipeline, review app and tests, and verify the final CRM state, and Cursor to add the Undo and search features. I made the judgment calls myself, such as setting Alliance and Coldwater to Needs Review and keeping Ashtabula's PO box address, and I reviewed every proposal before approving it.

**What I'd build next.**
- Hosted review app with reviewer login and an audit log of who approved what.
- Run on more operators, with the parent-company list and website parsers as config.
- Alert when the scrape count drops or a run produces an unusual number of proposals.
- Phone/contact sync from the website (skipped here: CRM phones look unreliable, higher risk of noise).
