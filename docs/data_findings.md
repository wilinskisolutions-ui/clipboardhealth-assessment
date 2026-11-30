# Data findings (exploration, before building)

Sources: website (34 communities in the paginated directory + 1 linked only from the homepage notice = 35, matching the homepage's "35 communities"), and the CRM sandbox (121 accounts, 67 contacts).

Website "About" page: Bellhaven acquired **Harborview Care Group (2025)** and **select Cedar Trail communities (2026)**. That explains most parent mismatches.

## Website location -> CRM classification

| # | Website location | CRM account(s) | Class | Proposed action |
|---|---|---|---|---|
| 1-12 | Maplewood, New Carlisle, Wooster, Akron, Saline, Goshen, Meadville, Defiance, Toledo, Marion, Kalamazoo, Altoona | one account each, under Bellhaven, address matches | Confident match | none |
| 13 | Bellhaven Rehabilitation & Nursing of Grove City | "Bellhaven Rehab and Nursing of Grove City" | Match, name variant | sync name |
| 14 | Bellhaven at Sycamore Ridge | "Bellhaven of Sycamore Ridge" | Match, name variant | sync name |
| 15 | The Arbors at Bellhaven - Dayton | "Arbors at Bellhaven Dayton" | Match, name variant | sync name |
| 16 | Bellhaven Healthcare Centre of Ashland | "Bellhaven Health Care Center of Ashland" | Match, name variant | sync name |
| 17 | Bellhaven of Chagrin Falls | "Riverbend Manor Care Center" (Bellhaven, same address) | Outdated name | rename |
| 18 | Bellhaven Willow Creek (Portage) | "Sunny Acres Retirement Home" (Bellhaven, same address) | Outdated name | rename |
| 19 | Bellhaven of Chesterton | "Chesterton Senior Commons" (Bellhaven, same address) | Outdated name | rename |
| 20 | Bellhaven of Portsmouth | zip 45626 vs website 45662 | Field fix | fix zip |
| 21 | Bellhaven of Ashtabula | billing_street "PO Box 517" vs website "3156 W Prospect Rd" | Field difference | reviewer decision (billing address may legitimately be a PO box) |
| 22 | Bellhaven of Owosso | 2 Bellhaven accounts, same address | Duplicate | keep 001EGU7BMJ942ZTRE6 (phone + administrator contact match website); other -> duplicate_of + Inactive |
| 23 | Bellhaven of Port Clinton | Bellhaven copy + Harborview copy | Duplicate (post-acquisition) | Harborview copy -> duplicate_of Bellhaven copy, Inactive |
| 24 | Bellhaven Shores of Erie | Bellhaven copy + Harborview copy | Duplicate | same as above |
| 25 | Bellhaven Gardens of Monroe | Bellhaven + Cedar Trail + Harborview copies | Duplicate x3 | keep Bellhaven copy, other two -> duplicate_of, Inactive |
| 26 | Bellhaven of Kettering | 3 copies: no parent / Cedar Trail / Harborview, none named Bellhaven, all $0, no contacts | Duplicate x3 + wrong parent + outdated name | pick survivor, rename + re-parent it; other two -> duplicate_of, Inactive |
| 27 | Bellhaven Crossings of Lima | under Harborview, revenue 47k, AR 0 | Wrong parent | re-parent directly (AR = 0) |
| 28 | Bellhaven of Zanesville | "Cedar Trail of Zanesville" under Cedar Trail, $0 | Wrong parent + outdated name | re-parent + rename |
| 29 | Bellhaven Meadows of Findlay (homepage only) | no parent, revenue 22k, AR 0 | Wrong parent (new acquisition) | re-parent directly (AR = 0) |
| 30 | Bellhaven of Tiffin | under Cedar Trail, revenue 84k, **AR 12.4k** | Wrong parent, **CHOW** | leave old as-is, create new under Bellhaven, set chow_current_account on old |
| 31 | Bellhaven of Marietta | under Cedar Trail, revenue 51.25k, **AR 3.8k** | Wrong parent, **CHOW** | same as Tiffin |
| 32 | Bellhaven of Batavia | none | New | create |
| 33 | Bellhaven of Carlisle (PA) | none. Trap: "Bellhaven of New Carlisle" (OH) is a different facility | New | create |
| 34 | Amberly Manor (Hudson, OH) | none. Trap: "Amberly Manor" in Colorado Springs, CO under Juniper Point is a different facility | New | create; leave CO account alone |
| 35 | Bellhaven at Union Square (118 Union Square Dr, New Albany) | "Union Square Senior Living" under Juniper Point, 240 Market St, New Albany, $0 | Ambiguous: same city + name token, different street | reviewer decision |

## CRM accounts under Bellhaven that are NOT on the website

| Account | Revenue / AR | Evidence | Proposed action |
|---|---|---|---|
| Bellhaven of Sandusky (001SXSF4ELF0Z2LGDM) | 130k / **5.2k** | "Millstone Care of Sandusky" (0017JP8Z1UQ763BVK3) exists under Millstone at the same address | **CHOW**: leave old as-is, set chow_current_account -> existing Millstone account (no need to create one) |
| Bellhaven Care Center of Alliance | 0 / 0 | no successor found | flag (status / note) |
| Bellhaven of Coldwater | 0 / 0 | no successor found | flag (status / note) |

## Matching signals

- Strong: normalized street address + zip (handles Rd/Road, W/West, Pk/Pike, NW/Northwest).
- Medium: website phone == CRM phone; website administrator == a CRM contact name.
- Weak: fuzzy name. Must be gated by city/state, or Carlisle/New Carlisle and Amberly Manor CO/OH would get merged by mistake.
- Phones in the CRM are mostly noise (random area codes), so they work only as a tie-breaker.

## Care-type mapping

Website "Short-Term Rehabilitation & Nursing" -> CRM "Skilled Nursing"; "Memory Support" -> "Memory Care". No primary care-type conflicts found.

## Decisions (agreed before building)

1. **Off-website accounts with no successor** (Alliance, Coldwater): status -> Needs Review + note. Keep parent; absence from the website is not proof of a sale.
2. **Union Square**: treat as a different facility. Create a new Bellhaven account; leave the Juniper Point account untouched.
3. **Ashtabula**: keep the PO Box billing address; add a note with the website's physical address.
4. **Minor name variants**: propose name syncs to the website name; the reviewer can reject individually.
5. **Duplicate survivor rule** (deterministic): prefer the account already under Bellhaven, then more contacts, then a phone matching the website, then exact street match, then lowest account_id. Losers get duplicate_of_account = survivor and status Inactive.
6. **CHOW rule**: re-parenting needs lifetime_revenue > 0 AND outstanding_ar > 0 to trigger CHOW. If a successor account already exists (Sandusky -> Millstone), point chow_current_account at it instead of creating another.
