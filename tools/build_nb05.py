"""Builds notebooks/05_business_queries.ipynb. Usage: python build_nb05.py <output.ipynb>"""
import json
import sys
from textwrap import dedent

cells = []


def md(text):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": dedent(text).strip()})


def code(text, explain=None):
    cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                  "source": dedent(text).strip()})
    if explain:
        md("#### 🔍 How this code works\n" + dedent(explain).strip())


# ======================================================================= intro
md(r'''
# 05 · Business queries (Task 3)

**Input:** the knowledge graph loaded by notebook 04.
**Output:** four Cypher queries (`queries/*.cypher`), their sample outputs (`eval/task3/*.csv`), run times, and a submission-ready report (`docs/task3_queries.md`).

| Query | Question | The trap it must avoid |
|---|---|---|
| **3a** | For buyer X, find alternative suppliers of HS code Y, excluding origin country Z | "Origin" is where the goods were **produced**, not where the shipper sits. A UK trader shipping Chinese tyres is Chinese origin. |
| **3b** | Buyers that import category A but have never interacted with any seller on the platform | Banks and "TO ORDER" are not buyers; "never interacted" must check **both directions** and all registrations of the buyer. |
| **3c** | Sellers sending more than 60% of their export value to a single buyer | The denominator must be the seller's **whole** export value, including shipments to banks; one buyer with two registrations must count once. |
| **3d** | The five companies most similar to company X by trade pattern | Similar **role** (seller vs buyer), not just "touches the same HS code"; X's own duplicate registrations must not come back as "similar". |

Every query takes **parameters** (`$buyer_id`, `$hs_code`…) instead of values pasted into the text, so the same query serves the POC later.

| Section | What |
|---|---|
| 1 | Setup: connection, a timing helper |
| 2 | Choosing good sample parameters |
| 3–6 | Queries 3a, 3b, 3c, 3d: query, explanation, output, check, assumptions |
| 7 | Why the queries are fast: reading a query plan |
| 8 | Save the queries, outputs and the report |
''')

# ======================================================================= 1 setup
md(r'''
## 1 · Setup
''')

code(r'''
import json
import statistics
import sys
import time
from pathlib import Path

import pandas as pd
from IPython.display import Markdown, display

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(ROOT))
from kg.db import DATABASE, get_driver, run

QUERIES, OUT, DOCS = ROOT / "queries", ROOT / "eval" / "task3", ROOT / "docs"
QUERIES.mkdir(exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 220)
pd.set_option("display.max_colwidth", 45)

print(run("MATCH (n) RETURN count(n) AS nodes")[0], run("MATCH ()-[r]->() RETURN count(r) AS relationships")[0])
''', explain=r'''
- `sys.path.insert(0, str(ROOT))` lets the notebook import our own `kg` package (`kg/db.py`) from the repo root, the same helper the POC will use.
- The first query is a smoke test: if Neo4j isn't running, this cell fails with a clear connection error instead of a confusing error later.
''')

code(r'''
RESULTS = {}   # name -> everything the report needs
CHECKS = {}    # numbers from the checks, saved for the write-ups


def timed(query, repeats=5, **params):
    """Run a query once (cold) and `repeats` more times (warm). Return (DataFrame, timing dict)."""
    driver = get_driver()
    driver.execute_query("CALL db.clearQueryCaches()", database_=DATABASE)   # make the first run really cold
    records, summary, _ = driver.execute_query(query, params, database_=DATABASE)
    first_server_ms = summary.result_available_after + summary.result_consumed_after
    wall = []
    for _ in range(repeats):
        start = time.perf_counter()
        driver.execute_query(query, params, database_=DATABASE)
        wall.append((time.perf_counter() - start) * 1000)
    timing = {"first_run_server_ms": first_server_ms, "median_warm_ms": round(statistics.median(wall), 1),
              "rows": len(records)}
    return pd.DataFrame([r.data() for r in records]), timing


def record(name, title, query, params, df, timing, assumptions, extra=()):
    RESULTS[name] = dict(title=title, query=query.strip(), params=params, df=df, timing=timing, assumptions=assumptions,
                         extra=list(extra))
    display(Markdown("**Assumptions**\n\n" + "\n".join(f"- {a}" for a in assumptions)))
    print("timing:", timing)
''', explain=r'''
- **Two kinds of time.** `execute_query` returns `(records, summary, keys)`. The `summary` carries the **server's** own timing: `result_available_after` (planning + finding the first row) and `result_consumed_after` (streaming the rest), both in ms. That's the database's work only.
- The **first run** of a new query is slower: Neo4j has to *plan* it (choose indexes and join order). The plan is then cached, keyed by the query **text**. `CALL db.clearQueryCaches()` empties that cache first, so the first run is honestly cold even when the notebook is re-run. That's one more reason to use `$parameters`: with values pasted into the text, every new value is a new text and gets planned again.
- The **warm** runs are measured on the client with `time.perf_counter()` (wall clock, including the network round trip and converting rows to Python). We report the median of 5, which ignores a single slow outlier.
- `record()` keeps everything for the report in section 8 and prints the assumptions as formatted text (`Markdown(...)`), so the assumptions live in one place.
''')

# ======================================================================= 2 parameters
md(r'''
## 2 · Choosing good sample parameters

A sample output should **show the query doing its job**. For 3a that means a buyer who really buys HS Y from country Z, and an HS code where some sellers outside Z ship Z-origin goods (the trap). Let's ask the graph which (HS code, origin) pairs are most often shipped by a company in a *different* country.
''')

code(r'''
pd.DataFrame(run("""
    MATCH (c:Company)-[:SHIPPED]->(s:Shipment)-[:ORIGIN]->(o:Country), (s)-[:OF_HS]->(h:HSCode)
    WHERE c.country_iso <> o.iso2
    RETURN h.code AS hs, left(h.description, 40) AS description, o.iso2 AS origin,
           c.country_iso AS shipper_country, count(*) AS shipments
    ORDER BY shipments DESC LIMIT 8"""))
''', explain=r'''
- `c.country_iso <> o.iso2`: the shipper's country differs from the goods' origin, i.e. re-exports and trading.
- Many traders in the UAE (AE) and the UK (GB) re-export goods produced elsewhere. **New pneumatic tyres (401120), China origin, shipped from the UK** is a clean case for 3a: a filter on the shipper's country would get it wrong.
''')

code(r'''
pd.DataFrame(run("""
    MATCH (b:Company {on_platform: true})<-[:CONSIGNED_TO]-(s:Shipment)-[:OF_HS]->(:HSCode {code: '401120'}),
          (s)-[:ORIGIN]->(o:Country)
    WITH b, count(s) AS shipments, sum(CASE WHEN o.iso2 = 'CN' THEN 1 ELSE 0 END) AS from_china
    WHERE from_china > 0
    MATCH (g:Registration)-[:REGISTRATION_OF]->(b)
    RETURN b.entity_id AS entity, collect(g.company_id) AS registrations, b.name AS buyer, b.country_iso AS country,
           shipments, from_china
    ORDER BY from_china DESC LIMIT 5"""))
''', explain=r'''
- On-platform buyers of HS 401120 with at least one China-origin shipment: the buyers for whom "find me alternatives to China" is a real question.
- `sum(CASE WHEN ... THEN 1 ELSE 0 END)` is the Cypher way to count rows that meet a condition (like `(df.origin == "CN").sum()` in pandas).
- We pick the top one as buyer X. The queries take a **`company_id`** (`CMP-…`), the ID a user of the platform knows, and resolve it to the company via `REGISTRATION_OF`.
''')

code(r'''
SAMPLE_BUYER = run("""
    MATCH (b:Company {on_platform: true})<-[:CONSIGNED_TO]-(s:Shipment)-[:OF_HS]->(:HSCode {code: '401120'}),
          (s)-[:ORIGIN]->(:Country {iso2: 'CN'})
    WITH b, count(s) AS n ORDER BY n DESC LIMIT 1
    MATCH (g:Registration)-[:REGISTRATION_OF]->(b)
    RETURN g.company_id AS company_id ORDER BY company_id LIMIT 1""")[0]["company_id"]
SAMPLE_BUYER
''')

# ======================================================================= 3a
md(r'''
## 3 · Query 3a: alternative suppliers of HS Y for buyer X, excluding origin Z

**Meaning.** Buyer X already buys HS Y. Which **other** companies have shipped HS Y produced **outside** Z? Ranked so that the most useful alternatives come first.

**Graph path.** `(Registration X)→(Company buyer)` and `(seller:Company)-[:SHIPPED]->(Shipment)-[:OF_HS]->(HSCode Y)`, with `(Shipment)-[:ORIGIN]->(Country ≠ Z)`.
''')

code(r'''
Q3A = """
// 3a. For buyer X, alternative suppliers of HS code Y, excluding goods of origin Z
MATCH (:Registration {company_id: $buyer_id})-[:REGISTRATION_OF]->(buyer:Company)
MATCH (hs:HSCode {code: $hs_code})
// suppliers X already buys HS Y from: not "alternatives"
CALL (buyer, hs) {
  OPTIONAL MATCH (current:Company)-[:SHIPPED]->(s:Shipment)-[:CONSIGNED_TO]->(buyer)
  WHERE (s)-[:OF_HS]->(hs)
  RETURN collect(DISTINCT current) AS current_suppliers
}
// every shipment of HS Y by another company, with the origin of the goods
MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(hs),
      (s)-[:ORIGIN]->(origin:Country)
WHERE seller <> buyer AND NOT seller IN current_suppliers
OPTIONAL MATCH (s)-[:DESTINATION]->(dest:Country)
WITH buyer, seller,
     [x IN collect({s: s, origin: origin.iso2, dest: dest.iso2}) WHERE x.origin <> $exclude_origin] AS ok,
     count(CASE WHEN origin.iso2 = $exclude_origin THEN 1 END) AS excluded_shipments
WHERE size(ok) > 0
RETURN seller.entity_id AS seller_id, seller.name AS seller, seller.country_iso AS seller_country,
       seller.on_platform AS on_platform,
       size(ok) AS shipments,
       toInteger(round(reduce(v = 0.0, x IN ok | v + coalesce(x.s.value_usd, 0)))) AS value_usd,
       size([x IN ok WHERE x.dest = buyer.country_iso]) AS to_buyer_country,
       reduce(o = [], x IN ok | CASE WHEN x.origin IN o THEN o ELSE o + x.origin END) AS origins,
       toString(reduce(d = date('1900-01-01'), x IN ok | CASE WHEN x.s.date > d THEN x.s.date ELSE d END)) AS last_shipment,
       excluded_shipments AS also_ships_excluded_origin
ORDER BY to_buyer_country > 0 DESC, shipments DESC, value_usd DESC
LIMIT $limit
"""
P3A = {"buyer_id": SAMPLE_BUYER, "hs_code": "401120", "exclude_origin": "CN", "limit": 10}
df3a, t3a = timed(Q3A, **P3A)
df3a
''', explain=r'''
Line by line:
- `MATCH (:Registration {company_id: $buyer_id})-[:REGISTRATION_OF]->(buyer:Company)`: start from the ID the user knows and hop to the **real company**. If the buyer registered twice, both registrations point to the same `Company`, so everything below covers both.
- `CALL (buyer, hs) { OPTIONAL MATCH ... RETURN collect(DISTINCT current) AS current_suppliers }`: a subquery that returns **one row**: the list of companies already selling HS Y to this buyer. `OPTIONAL MATCH` makes it an empty list (not zero rows) for a buyer with no current supplier, so the query still works for a first-time buyer.
- `MATCH (seller)-[:SHIPPED]->(s)-[:OF_HS]->(hs), (s)-[:ORIGIN]->(origin)`: every shipment of HS Y with the **origin of the goods**. The comma means "and also this pattern, sharing `s`".
- `WHERE seller <> buyer AND NOT seller IN current_suppliers`: drop the buyer itself and its current suppliers.
- `OPTIONAL MATCH (s)-[:DESTINATION]->(dest)`: the destination, for "already ships to the buyer's country". Optional, so a shipment with no destination isn't lost.
- `WITH buyer, seller, [x IN collect({...}) WHERE x.origin <> $exclude_origin] AS ok, ...`: **group by seller**. `collect({...})` gathers each seller's shipments as small maps; the list comprehension `[x IN list WHERE ...]` (like a Python list comprehension) keeps the non-Z ones. `count(CASE WHEN ... THEN 1 END)` counts the Z-origin ones (`count` skips the `null` that `CASE` returns otherwise).
- `WHERE size(ok) > 0`: a seller that only ever shipped Z-origin HS Y is not an alternative.
- In `RETURN`, `reduce(acc = start, x IN list | expression)` folds a list into one value, like Python's `functools.reduce`: total value, distinct origins, latest date.
- **Ranking** (`ORDER BY`): sellers that already ship HS Y to the buyer's country first (they know the route and paperwork), then by number of shipments, then value. `to_buyer_country > 0 DESC` sorts a true/false: `true` first.
- `also_ships_excluded_origin` is shown, not hidden: a trader with both Chinese and Indonesian tyres is an alternative only for its Indonesian goods; the buyer should know.
''')

md(r'''
### Check: does it avoid the origin trap?

A tempting shortcut is `WHERE seller.country_iso <> 'CN'` (the seller isn't Chinese). Let's list the sellers that shortcut would wrongly accept: non-Chinese companies whose HS 401120 shipments are **all** Chinese-origin.
''')

code(r'''
trap = pd.DataFrame(run("""
    MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(:HSCode {code: $hs_code}), (s)-[:ORIGIN]->(o:Country)
    WITH seller, collect(DISTINCT o.iso2) AS origins, count(s) AS shipments
    WHERE seller.country_iso <> $exclude_origin AND origins = [$exclude_origin]
    RETURN seller.name AS seller, seller.country_iso AS seller_country, origins, shipments
    ORDER BY shipments DESC""", **P3A))
CHECKS["3a_trap_sellers"] = len(trap)
print(f"{len(trap)} sellers would be wrongly returned by a shipper-country filter; "
      f"in our answer: {trap.seller.isin(df3a.seller).sum()}")
trap.head()
''', explain=r'''
- `origins = [$exclude_origin]`: the seller's set of origins is exactly `['CN']`.
- `.isin(...)` checks that none of them is in our answer. **0** is the expected result.
- `CHECKS[...] = ...` keeps the numbers of every check; section 8 saves them (`eval/task3/checks.json`) for the README and the design note.
''')

code(r'''
record("3a", "Alternative suppliers of HS Y for buyer X, excluding origin Z", Q3A, P3A, df3a, t3a, [
    "**Origin** means the country where the goods were produced (`Shipment-[:ORIGIN]->Country`, from `origin_country`), "
    "not the shipper's country. A UK trader shipping Chinese tyres is excluded for those shipments.",
    "A seller that ships HS Y from several origins qualifies on its non-Z shipments only; the Z-origin count is shown "
    "(`also_ships_excluded_origin`) so the buyer can judge.",
    "**Alternative** = not already supplying HS Y to buyer X (any shipment of HS Y from that seller to X). "
    "Suppliers of *other* products to X are allowed.",
    "The buyer is identified by any of its `company_id`s; all registrations of the same company are covered.",
    "Evidence is customs shipments (Oct 2024 to Sep 2026, duplicates merged). Platform listings are not used here "
    "(they are in the RFQ matcher). Shipments with no HS code (72 of 49,673) can't match.",
    "Ranking: already ships HS Y to the buyer's country, then number of non-Z shipments, then declared value. "
    "Off-platform sellers are included and flagged (`on_platform = false`): useful for sourcing, but not contactable on the platform.",
])
''')

# ======================================================================= 3b
md(r'''
## 4 · Query 3b: buyers of category A who never interacted with a seller on the platform

**Meaning.** A list of **leads**: companies that import category A (we can see it in customs data) but have never viewed, chatted with, quoted or answered any seller on the platform. Two kinds:
- **off-platform** buyers: not registered at all (acquisition targets);
- **on-platform** buyers that registered but never engaged a seller (activation targets).

**Definitions** (from the data, not guessed):
- **Category A** = the `category` column of `hs_codes.csv`, as `(HSCode)-[:IN_CATEGORY]->(Category)`.
- **Buyer** = a company that is the consignee of at least one category-A shipment (`IMPORTS_HS`). The role comes from what it did, not from its self-declared type.
- **Seller on the platform** = an on-platform company of type Manufacturer, Supplier or Trader, or one that lists at least one product.
- **Interaction** = any event in `interactions.csv`, in either direction: profile/product views, chats, quotations, RFQ responses (aggregated into `INTERACTED`).
''')

code(r'''
print(pd.DataFrame(run("MATCH (k:Category) RETURN k.name AS category ORDER BY category")).category.tolist())

Q3B = """
// 3b. Buyers that import category A but never interacted with any seller on the platform
MATCH (:Category {name: $category})<-[:IN_CATEGORY]-(h:HSCode)<-[i:IMPORTS_HS]-(buyer:Company)
WITH buyer, h, i ORDER BY h.code
WITH buyer, sum(i.shipments) AS shipments, sum(i.value_usd) AS value_usd,
     collect(h.code) AS hs_codes, max(i.last) AS last_import
WHERE NOT EXISTS {
  MATCH (buyer)-[:INTERACTED]-(seller:Company)
  WHERE seller.on_platform
    AND (seller.type_class IN $seller_types OR EXISTS { (seller)-[:LISTS]->(:Product) })
}
RETURN buyer.entity_id AS buyer_id, buyer.name AS buyer, buyer.country_iso AS country,
       buyer.on_platform AS on_platform, shipments, toInteger(round(value_usd)) AS value_usd,
       hs_codes, toString(last_import) AS last_import
ORDER BY value_usd DESC
"""
P3B = {"category": "Automotive", "seller_types": ["MANUFACTURER", "SUPPLIER", "TRADER"]}
df3b, t3b = timed(Q3B, **P3B)
print(f"{len(df3b)} buyers: {(~df3b.on_platform).sum()} off-platform, {df3b.on_platform.sum()} on-platform")
df3b.head(10)
''', explain=r'''
- `(:Category)<-[:IN_CATEGORY]-(h:HSCode)<-[i:IMPORTS_HS]-(buyer)`: from the category to its HS codes to the companies importing them. `IMPORTS_HS` is the derived edge from notebook 04 (one per buyer and HS code, with shipment count and value), so this is a short walk instead of a scan of 50,000 shipments. It only exists for `Company` consignees: **banks, TO ORDER and forwarders are never buyers**.
- `WITH buyer, sum(...), collect(h.code) ...`: group by buyer across the category's HS codes.
- `WHERE NOT EXISTS { MATCH ... }`: an **existential subquery**: keep the buyer only if the pattern inside has **no** match. Inside:
  - `(buyer)-[:INTERACTED]-(seller)` has **no arrow**, so it matches both directions: the buyer contacted a seller, *or* a seller contacted the buyer (e.g. answered its RFQ). Either one counts as an interaction.
  - `EXISTS { (seller)-[:LISTS]->(:Product) }`: a short existence check for "lists at least one product".
- Off-platform buyers have no registration, so they can't have interactions: they all pass, as they should.
- `$seller_types` is a **list parameter**; `IN` tests membership.
''')

md(r'''
### Check: excluded buyers really did interact, and results really didn't
''')

code(r'''
check = run("""
    MATCH (:Category {name: $category})<-[:IN_CATEGORY]-(:HSCode)<-[:IMPORTS_HS]-(buyer:Company)
    WITH DISTINCT buyer
    OPTIONAL MATCH (buyer)-[x:INTERACTED]-(seller:Company)
    WHERE seller.on_platform AND (seller.type_class IN $seller_types OR EXISTS { (seller)-[:LISTS]->(:Product) })
    WITH buyer, count(x) AS edges
    RETURN count(buyer) AS importers, sum(CASE WHEN edges = 0 THEN 1 ELSE 0 END) AS never_interacted,
           sum(CASE WHEN edges > 0 THEN 1 ELSE 0 END) AS interacted""", **P3B)[0]
print(check, "| query 3b rows:", len(df3b))
assert check["never_interacted"] == len(df3b)

by_category = pd.DataFrame(run("""
    MATCH (k:Category)<-[:IN_CATEGORY]-(:HSCode)<-[:IMPORTS_HS]-(buyer:Company)
    WITH k, buyer, EXISTS {
      MATCH (buyer)-[:INTERACTED]-(seller:Company)
      WHERE seller.on_platform AND (seller.type_class IN $seller_types OR EXISTS { (seller)-[:LISTS]->(:Product) }) } AS engaged
    WITH k, buyer, engaged
    RETURN k.name AS category, count(DISTINCT buyer) AS importers,
           count(DISTINCT CASE WHEN NOT engaged AND NOT buyer.on_platform THEN buyer END) AS leads_off_platform,
           count(DISTINCT CASE WHEN NOT engaged AND buyer.on_platform THEN buyer END) AS leads_on_platform
    ORDER BY importers DESC""", **P3B))
by_category.to_csv(OUT / "3b_by_category.csv", index=False)
by_category
''', explain=r'''
- The check counts the same thing a different way (`OPTIONAL MATCH` + `count`) and must agree with the query: two independent ways to the same number.
- `EXISTS { ... } AS engaged` uses the existential subquery as a **true/false value** instead of a filter.
- `count(DISTINCT CASE WHEN cond THEN buyer END)` counts distinct buyers meeting the condition (the `CASE` gives `null` otherwise, and `count` skips nulls).
- The second table is the same query for **every** category: a quick view of where the untapped demand is, useful for the design note.
''')

code(r'''
record("3b", "Buyers of category A with no interaction with any platform seller", Q3B, P3B, df3b, t3b, [
    "**Category** = the `category` column of `hs_codes.csv`; a shipment is in category A if its HS code is.",
    "**Buyer** = consignee of at least one category-A shipment, whatever its declared type. Banks, TO ORDER and "
    "freight forwarders named as consignee are not buyers.",
    "**Seller on the platform** = on-platform company of type Manufacturer/Supplier/Trader, or that lists a product.",
    "**Interacted** = any platform event in either direction (views, chats, quotations, RFQ responses). The event log "
    "covers Oct 2025 to Oct 2026, so 'never' means 'not in the log'.",
    "Off-platform buyers can't interact, so they are all leads; on-platform buyers in the list registered but never engaged a seller.",
    "Interactions of every registration of the buyer count (they are merged into one company).",
])
''')

# ======================================================================= 3c
md(r'''
## 5 · Query 3c: sellers sending more than 60% of their export value to one buyer

**Meaning.** Customer concentration, a **risk flag** for the supplier scorecard: if most of a seller's business goes to one buyer, the seller depends on it (and may be a captive or related company).

**The denominator matters.** Share = value to the top buyer ÷ the seller's **total** export value. "Total" must include shipments consigned to banks or TO ORDER (the real buyer is unknown) and shipments to off-platform buyers. Summing only the `SUPPLIES` edges would leave those out and overstate the share.
''')

code(r'''
Q3C = """
// 3c. Sellers that send more than $threshold of their export value to a single buyer
MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)
WITH seller, count(s) AS shipments, sum(coalesce(s.value_usd, 0)) AS total_value,
     count(s.value_usd) AS shipments_with_value
WHERE shipments >= $min_shipments AND total_value > 0
MATCH (seller)-[r:SUPPLIES]->(buyer:Company)
WITH seller, shipments, total_value, shipments_with_value, buyer, r
ORDER BY r.value_usd DESC
WITH seller, shipments, total_value, shipments_with_value, count(buyer) AS buyers,
     collect({buyer: buyer, value: r.value_usd, shipments: r.shipments})[0] AS top
WITH seller, shipments, total_value, shipments_with_value, buyers, top, top.value / total_value AS share
WHERE share > $threshold
RETURN seller.entity_id AS seller_id, seller.name AS seller, seller.country_iso AS country,
       seller.on_platform AS on_platform, seller.type_class AS type,
       round(share * 100, 1) AS top_buyer_share_pct,
       top.buyer.name AS top_buyer, top.buyer.country_iso AS top_buyer_country,
       top.shipments AS top_buyer_shipments, toInteger(round(top.value)) AS top_buyer_value_usd,
       toInteger(round(total_value)) AS total_export_value_usd, shipments, buyers, shipments_with_value
ORDER BY share DESC, total_value DESC
"""
P3C = {"threshold": 0.6, "min_shipments": 5}
df3c, t3c = timed(Q3C, **P3C)
print(f"{len(df3c)} sellers above {P3C['threshold']:.0%} ({df3c.on_platform.sum()} on the platform)")
df3c.head(10)
''', explain=r'''
- First `MATCH ... WITH seller, count(s), sum(...)`: the seller's **total**, over *all* its shipments, whoever the consignee is. This happens **before** we look at buyers, so nothing is left out.
- `coalesce(s.value_usd, 0)`: blank or zero declared values were stored as missing; they add 0. `count(s.value_usd)` counts only shipments that **have** a value (`count(expr)` skips nulls), shown as `shipments_with_value` so a reader can see how complete the number is.
- `WHERE shipments >= $min_shipments`: a seller with one shipment trivially sends 100% to one buyer. That isn't a risk signal, it's too little data. 5 is our default; the check below shows how the count changes.
- `ORDER BY r.value_usd DESC` then `collect(...)[0]`: the classic Cypher **top-1 per group**. Sorting before `collect` makes the list come out largest first, so `[0]` is the top buyer. (Same idea as `df.sort_values(...).groupby(...).first()` in pandas.)
- `count(buyer) AS buyers` in the same `WITH` gives the number of distinct buyers.
- `top.value / total_value`: `value_usd` is a float, so this is a real division. (Two integers in Cypher would do integer division: `3 / 5 = 0`.)
- Entity resolution matters here: a buyer registered twice, or filed under two spellings, is **one** `Company`, so its share isn't split in two.
''')

md(r'''
### Check: what if we got the denominator or the minimum wrong?
''')

code(r'''
naive = run("""
    MATCH (seller:Company)-[r:SUPPLIES]->(:Company)
    WITH seller, sum(r.value_usd) AS supplies_total, max(r.value_usd) AS top_value,
         COUNT { (seller)-[:SHIPPED]->() } AS shipments
    WHERE shipments >= $min_shipments AND supplies_total > 0 AND top_value / supplies_total > $threshold
    RETURN count(seller) AS n""", **P3C)[0]["n"]
CHECKS.update({"3c_sellers": len(df3c), "3c_naive_sellers": naive, "3c_on_platform": int(df3c.on_platform.sum())})
print(f"correct denominator (all shipments): {len(df3c)} sellers | SUPPLIES-only denominator: {naive} sellers")

sensitivity = pd.DataFrame([
    {"min_shipments": m, "sellers_over_60pct": len(run(Q3C, threshold=0.6, min_shipments=m)),
     "on_platform": sum(r["on_platform"] for r in run(Q3C, threshold=0.6, min_shipments=m))}
    for m in [1, 3, 5, 10]])
sensitivity
''', explain=r'''
- `COUNT { (seller)-[:SHIPPED]->() }` is a **count subquery**: the number of matches of a pattern, here the seller's shipments.
- The naive version divides by the sum of `SUPPLIES` edges only, i.e. ignoring shipments to banks / TO ORDER. More sellers cross 60% that way: the extra ones are **false alarms**.
- The sensitivity table re-runs the real query (same text, different parameters, so the cached plan is reused) for several minimums. Most of the jump at `min_shipments = 1` is sellers with only one or two shipments.
''')

code(r'''
record("3c", "Sellers sending more than 60% of export value to one buyer", Q3C, P3C, df3c, t3c, [
    "**Seller** = any company that appears as shipper (on or off the platform; `on_platform` shows which). "
    "For the scorecard risk flag only on-platform sellers matter.",
    "**Share** = declared value to the single largest buyer ÷ the seller's total declared export value over all its "
    "shipments, including those consigned to banks / TO ORDER (whose buyer is unknown and can't be the 'single buyer').",
    "Shipments with blank or zero value count as 0 value (their count is shown: `shipments_with_value`).",
    "Sellers need at least 5 shipments (parameter) so that a single deal isn't reported as concentration; "
    "the sensitivity table shows 1, 3, 5 and 10.",
    "Buyers are resolved companies: all registrations and name spellings of one buyer count as one.",
    "Whole period (Oct 2024 to Sep 2026), duplicate shipments merged. 'More than 60%' is strict (`>`).",
])
''')

# ======================================================================= 3d
md(r'''
## 6 · Query 3d: the five companies most similar to X by trade pattern

**What is a "trade pattern"?** What a company trades, in which direction, and with which countries. We describe each company by four groups of features, all from shipments:

| Group | Feature example | Weight |
|---|---|---|
| exports of HS code | `exports HS 710239` | share of the company's export shipments |
| imports of HS code | `imports HS 030617` | share of its import shipments |
| export markets | `ships to AE` | share of its export shipments |
| import origins | `buys from VN` | share of its import shipments |

Each company becomes a **vector** of weights (like a row in a pandas table with one column per feature), and we compare vectors with **cosine similarity**: 1 = identical pattern, 0 = nothing in common.

Why this design:
- **Direction is part of the feature.** A shrimp exporter and a shrimp importer touch the same HS code, but they are trading *partners*, not *similar*. `exports HS 030617` ≠ `imports HS 030617`, so they score 0.
- **Shares, not counts.** A small and a large diamond exporter with the same mix are similar; size is a different question.
- **Explainable.** The shared features with the largest contribution say *why* two companies are similar, the same principle as the RFQ explanations in Task 4.
''')

code(r'''
Q3D = """
// 3d. The $k companies most similar to company X by trade pattern (cosine over feature shares)
MATCH (:Registration {company_id: $company_id})-[:REGISTRATION_OF]->(x:Company)
// candidates: companies sharing at least one HS code with X in the same role
CALL (x) {
  MATCH (x)-[:EXPORTS_HS]->(:HSCode)<-[:EXPORTS_HS]-(c:Company) RETURN c
  UNION
  MATCH (x)-[:IMPORTS_HS]->(:HSCode)<-[:IMPORTS_HS]-(c:Company) RETURN c
}
WITH x, collect(c) + [x] AS companies
UNWIND companies AS co
// the trade-pattern features of each company, as raw counts per group
CALL (co) {
  MATCH (co)-[e:EXPORTS_HS]->(h:HSCode)
  RETURN 'export_hs' AS grp, 'exports HS ' + h.code AS feature, toFloat(e.shipments) AS n
  UNION ALL
  MATCH (co)-[i:IMPORTS_HS]->(h:HSCode)
  RETURN 'import_hs' AS grp, 'imports HS ' + h.code AS feature, toFloat(i.shipments) AS n
  UNION ALL
  MATCH (co)-[:SHIPPED]->(:Shipment)-[:DESTINATION]->(d:Country)
  RETURN 'export_market' AS grp, 'ships to ' + d.iso2 AS feature, toFloat(count(*)) AS n
  UNION ALL
  MATCH (co)<-[:CONSIGNED_TO]-(:Shipment)-[:ORIGIN]->(o:Country)
  RETURN 'import_origin' AS grp, 'buys from ' + o.iso2 AS feature, toFloat(count(*)) AS n
}
// counts -> shares within each group, then one vector (list of {f, w}) per company
WITH x, co, grp, collect({f: feature, n: n}) AS items, sum(n) AS total
UNWIND items AS it
WITH x, co, collect({f: it.f, w: it.n / total}) AS vec
WITH x, collect({co: co, vec: vec}) AS all
WITH x, all, [v IN all WHERE v.co = x][0].vec AS xv
UNWIND all AS cand
WITH x, xv, cand.co AS c, cand.vec AS cv
WHERE c <> x
// cosine similarity = dot(xv, cv) / (|xv| * |cv|)
WITH x, xv, c, cv,
     [a IN xv WHERE any(b IN cv WHERE b.f = a.f) |
       {f: a.f, contrib: a.w * [b IN cv WHERE b.f = a.f][0].w}] AS shared
WITH x, c, shared,
     reduce(s = 0.0, p IN shared | s + p.contrib) /
     (sqrt(reduce(s = 0.0, a IN xv | s + a.w * a.w)) * sqrt(reduce(s = 0.0, b IN cv | s + b.w * b.w))) AS similarity
ORDER BY similarity DESC, c.entity_id
LIMIT $k
// the three shared features that contribute most: the explanation
CALL (shared) {
  UNWIND shared AS p
  WITH p ORDER BY p.contrib DESC LIMIT 3
  RETURN collect(p.f) AS top_shared_features
}
RETURN c.entity_id AS entity_id, c.name AS company, c.country_iso AS country, c.on_platform AS on_platform,
       c.type_class AS type, round(similarity, 3) AS similarity, size(shared) AS shared_features, top_shared_features
"""
SAMPLE_COMPANY = "CMP-00260"
P3D = {"company_id": SAMPLE_COMPANY, "k": 5}
df3d, t3d = timed(Q3D, **P3D)
df3d
''', explain=r'''
This is the longest query; read it as a pipeline of stages (each `WITH` hands rows to the next stage, like chained pandas steps):
1. **Find X** from its `company_id`.
2. **Candidates** (`CALL (x) { ... UNION ... }`): companies that export an HS code X exports, or import one X imports. Anyone else would score 0, so there's no point computing them. `UNION` (not `UNION ALL`) removes duplicates.
3. `collect(c) + [x]` then `UNWIND`: one row per company **including X**, so the next stage computes X's vector with the same code as everyone else's.
4. **Features** (`CALL (co) { ... UNION ALL ... }`): four small queries, one per feature group, glued together. Each returns `(group, feature, count)`. Note the direction prefixes in the feature names.
5. **Counts → shares**: `WITH x, co, grp, collect(...) AS items, sum(n) AS total` groups by company **and** group, then `it.n / total` turns counts into shares that sum to 1 within the group.
6. **Vectors**: `collect({f, w})` gives one list per company; `[v IN all WHERE v.co = x][0].vec` pulls out X's own vector (`xv`).
7. **Cosine**: `shared` lists the features both have, with their product `a.w * b.w`. Their sum is the **dot product**. Divided by the two vector lengths (`sqrt(sum of squares)`), this is the cosine.
8. `ORDER BY similarity DESC, c.entity_id LIMIT $k`: the top 5. The ID is a **tie-breaker**, so the result is the same on every run.
9. **Explanation**: a small subquery sorts the shared features by contribution and keeps the top 3.

The same thing in pandas would be: pivot the features into a company × feature table, normalise each group, `cosine_similarity(X_row, table)`, `nlargest(5)`.
''')

md(r'''
### Check: what does X look like, and do the results make sense?
''')

code(r'''
profile = pd.DataFrame(run("""
    MATCH (g:Registration {company_id: $company_id})-[:REGISTRATION_OF]->(x:Company)
    OPTIONAL MATCH (x)-[e:EXPORTS_HS]->(h:HSCode)
    RETURN x.name AS company, x.country_iso AS country, x.type_class AS type,
           [r IN COLLECT { MATCH (r:Registration)-[:REGISTRATION_OF]->(x) RETURN r.company_id } | r] AS registrations,
           collect(h.code + ' (' + e.shipments + ' shipments)') AS exports,
           COUNT { (x)<-[:CONSIGNED_TO]-(:Shipment) } AS import_shipments""", **P3D))
display(profile)
print("X's own entity among the results:", (df3d.entity_id == run("MATCH (:Registration {company_id: $c})-[:REGISTRATION_OF]->(x) RETURN x.entity_id AS e", c=SAMPLE_COMPANY)[0]["e"]).any())
''', explain=r'''
- `COLLECT { MATCH ... RETURN ... }` is a **collect subquery**: it returns the list of values directly (Neo4j 5+).
- X's other registrations can never come back as "similar companies": entity resolution merged them into X before the graph was built. Without ER, a duplicate registration would be the "most similar company" every time.
- Read the result table against X's profile: similar companies should export the same goods to similar markets, and the `top_shared_features` column says so in words.
''')

md(r'''
### Same query, a buyer: does it find similar buyers, not its suppliers?

X = the UK tyre importer from 3a. Its suppliers ship the same HS codes, but in the **export** role, so they shouldn't appear.
''')

code(r'''
P3D_BUYER = {"company_id": SAMPLE_BUYER, "k": 5}
df3d_buyer, _ = timed(Q3D, **P3D_BUYER)
suppliers = {r["e"] for r in run("""MATCH (:Registration {company_id: $c})-[:REGISTRATION_OF]->(x)<-[:SUPPLIES]-(s)
                                    RETURN s.entity_id AS e""", c=SAMPLE_BUYER)}
CHECKS["3d_buyer_suppliers_in_results"] = int(df3d_buyer.entity_id.isin(suppliers).sum())
df3d_buyer.to_csv(OUT / "3d_buyer.csv", index=False)
print("suppliers of X among the results:", CHECKS["3d_buyer_suppliers_in_results"])
df3d_buyer
''', explain=r'''
- Same query text, new parameters: no new plan needed.
- `{r["e"] for r in ...}` is a Python **set comprehension**: X's suppliers, from the `SUPPLIES` edges.
- The similar companies are other **importers** of tyres and parts, in or near the same markets: the direction prefix in every feature keeps suppliers out (expected count: 0).
''')

code(r'''
record("3d", "Five companies most similar to X by trade pattern", Q3D, P3D, df3d, t3d, extra=[
    (f"a buyer ({SAMPLE_BUYER}, UK tyre importer)", P3D_BUYER, df3d_buyer)], assumptions=[
    "**Trade pattern** = four feature groups from shipments: exported HS codes, imported HS codes, export destination "
    "countries, import origin countries. Each feature is weighted by its share within its group (shares, not volumes, so "
    "company size doesn't dominate).",
    "Direction is part of a feature: a seller and its buyers are partners, not similar companies.",
    "**Similarity** = cosine of the feature vectors (0 to 1). The four groups have equal weight. Ties are broken by ID.",
    "Candidates are companies that share at least one HS code with X in the same role (all others score 0).",
    "Off-platform companies are included (flagged); X's own registrations are one company and never appear.",
    "Platform behaviour (views, chats) is not part of the trade pattern. At larger scale the same vectors could feed "
    "Neo4j GDS (kNN / node similarity) instead of a per-request Cypher computation.",
])
''')

# ======================================================================= 7 plan
md(r'''
## 7 · Why the queries are fast: reading a query plan

`PROFILE` runs a query and reports, for each step (operator), how many rows it produced and how many **db hits** (units of storage work) it cost. It's the first thing to look at when a query is slow.
''')

code(r'''
def profile_plan(query, **params):
    with get_driver().session(database=DATABASE) as session:
        summary = session.run("PROFILE " + query, **params).consume()
    rows = []

    def walk(op, depth=0):
        args = op.get("args", {})
        rows.append({"operator": "  " * depth + op["operatorType"].split("@")[0],
                     "rows": op.get("rows"), "db_hits": op.get("dbHits"),
                     "details": str(args.get("Details", ""))[:70]})
        for child in op.get("children", []):
            walk(child, depth + 1)

    walk(summary.profile)
    return pd.DataFrame(rows)


plan3a = profile_plan(Q3A, **P3A)
print("total db hits:", plan3a.db_hits.sum())
plan3a[plan3a.operator.str.contains("Seek|Expand|Scan")]
''', explain=r'''
- `session.run("PROFILE " + query).consume()` runs it and returns the summary, whose `.profile` is a **tree** of operators (each with `children`). The recursive `walk` flattens it into a table, indenting by depth.
- What to look for:
  - `NodeUniqueIndexSeek` on `Registration` / `HSCode`: the query **starts** with an index lookup, thanks to the uniqueness constraints from notebook 04. Without them it would be a `NodeByLabelScan` over all nodes of that label.
  - `Expand(All)` / `Expand(Into)`: following relationships from nodes already found. That's what graphs are good at: the cost depends on the **neighbourhood** of HS 401120, not on the size of the database.
  - There's no `AllNodesScan` anywhere.
- We show only the seek / expand / scan rows; the full plan has projections, filters and aggregations too.
''')

code(r'''
timing_table = pd.DataFrame([{"query": k, **v["timing"]} for k, v in RESULTS.items()])
timing_table
''')

# ======================================================================= 8 save
md(r'''
## 8 · Save the queries, outputs and report

- `queries/3a_….cypher` etc.: the query text, reusable by the RFQ matcher and the POC.
- `eval/task3/3a.csv` etc.: the full sample outputs.
- `docs/task3_queries.md`: the submission write-up, generated from `RESULTS`, so the report always matches what actually ran.
''')

code(r'''
FILES = {"3a": "3a_alternative_suppliers", "3b": "3b_unengaged_buyers",
         "3c": "3c_customer_concentration", "3d": "3d_similar_companies"}


def md_table(df, max_rows=10):
    df = df.head(max_rows).copy()
    for col in df.columns:
        df[col] = df[col].map(lambda v: ", ".join(map(str, v)) if isinstance(v, list) else "-" if pd.isna(v) else v)
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(str(v).replace("|", "/") for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


report = ["# Task 3 · Business queries", "",
          "Generated by `notebooks/05_business_queries.ipynb` against the loaded graph "
          f"({run('MATCH (n) RETURN count(n) AS n')[0]['n']:,} nodes). Neo4j "
          f"{run('CALL dbms.components() YIELD versions RETURN versions[0] AS v')[0]['v']}, local machine. "
          "Run time: server time of the first (cold, includes planning) run, and median wall-clock time of 5 warm runs "
          "from Python (includes network and conversion).", ""]
for name, r in RESULTS.items():
    (QUERIES / f"{FILES[name]}.cypher").write_text(r["query"] + "\n")
    r["df"].to_csv(OUT / f"{name}.csv", index=False)
    t = r["timing"]
    report += [f"## {name}. {r['title']}", "",
               f"Query file: `queries/{FILES[name]}.cypher`. Full output: `eval/task3/{name}.csv` ({t['rows']} rows).", "",
               "```cypher", r["query"], "```", "",
               "**Parameters:** `" + json.dumps(r["params"]) + "`", "",
               f"**Run time:** {t['first_run_server_ms']} ms first run (server), {t['median_warm_ms']} ms median warm run.", "",
               f"**Sample output** ({'first 10 of ' if t['rows'] > 10 else ''}{t['rows']} rows):", "", md_table(r["df"]), ""]
    for label, params, df in r["extra"]:
        report += [f"**Second example: {label}.** Parameters: `" + json.dumps(params) + "`", "", md_table(df), ""]
    report += ["**Assumptions:**", ""] + [f"- {a}" for a in r["assumptions"]] + [""]
(DOCS / "task3_queries.md").write_text("\n".join(report))
(OUT / "timings.json").write_text(json.dumps({k: v["timing"] for k, v in RESULTS.items()}, indent=2))
(OUT / "checks.json").write_text(json.dumps(CHECKS, indent=2))
print("saved:", sorted(p.name for p in QUERIES.glob("*.cypher")), "| docs/task3_queries.md |", len(report), "lines")
''', explain=r'''
- `md_table` writes a DataFrame as a Markdown table by hand (pandas' `to_markdown` needs an extra package). Lists become comma-separated text; `|` inside values would break the table, so it's replaced.
- The report is built from `RESULTS`, the same objects shown above, so query text, parameters, timings, outputs and assumptions can't drift apart.
- `write_text` overwrites, so re-running the notebook refreshes everything.
''')

md(r'''
## Summary and what's next

| Query | Key idea | Trap handled |
|---|---|---|
| 3a | shipments of HS Y by origin of the goods; current suppliers excluded; route experience ranked first | re-exporters of Z-origin goods are excluded |
| 3b | category → HS codes → `IMPORTS_HS` buyers, `NOT EXISTS` an interaction with a seller, either direction | banks / TO ORDER aren't buyers; all registrations count |
| 3c | total over **all** shipments first, then top-1 buyer per seller | denominator includes bank-consigned shipments; minimum shipments |
| 3d | cosine over direction-aware trade features, with shared features as the explanation | partners ≠ similar; X's duplicates merged by ER |

All four answer in milliseconds because each starts from an **index seek** and walks only the relevant neighbourhood (plus the pre-computed `SUPPLIES` / `EXPORTS_HS` / `IMPORTS_HS` edges).

**Next: Task 4 · RFQ-to-seller matching.** Parse the RFQ text (product, quantity, destination, certifications, preferred and excluded origins), reuse the HS classifier from notebook 03, rank sellers with a score built from graph paths like 3a's, and write the explanation from the path itself.
''')

nb = {"cells": cells,
      "metadata": {"kernelspec": {"display_name": "Python (kg-trade)", "language": "python", "name": "kg-trade"},
                   "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 5}
for i, c in enumerate(nb["cells"]):
    c["id"] = f"cell-{i:03d}"
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(nb, f, indent=1, ensure_ascii=False)
print(f"wrote {len(cells)} cells to {sys.argv[1]}")
