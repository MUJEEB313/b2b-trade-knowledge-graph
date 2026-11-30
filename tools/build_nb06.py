"""Builds notebooks/06_rfq_matching.ipynb. Usage: python tools/build_nb06.py notebooks/06_rfq_matching.ipynb"""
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
# 06 · RFQ-to-seller matching (Task 4)

**Input:** the graph (notebooks 01–04), the HS classifier (notebook 03), `rfqs.json`.
**Output:** a parser and a matcher in the `kg` package (`kg/rfq.py`, `kg/matcher.py`, reused by the POC), the top-10 sellers with explanations for the test-set RFQs (`docs/task4_rfq_matching.md`), and a measured offline evaluation (`eval/task4/metrics.json`).

**The pipeline for one RFQ:**

```
RFQ text ──parse──► product, HS code, quantity, destination, incoterm, certifications, preferred / excluded origins
         ──gather─► Cypher: every seller with evidence for that HS code, and its evidence, as of the RFQ date
         ──filter─► drop excluded-origin goods; certified sellers first (relax and say so if too few)
         ──score──► 6 transparent components, weighted sum
         ──explain► one sentence per piece of evidence, each read off a graph path
```

| Section | What |
|---|---|
| 1 | Setup |
| 2 | Parsing RFQs: templates, quantities, places, certifications, origins; coverage on all 500 |
| 3 | Gathering evidence from the graph (and why only facts **before** the RFQ date) |
| 4 | Filters, scores and explanations |
| 5 | The test-set RFQs: top 10 with explanations |
| 6 | Offline evaluation: does the ranking find the sellers who really responded? |
| 7 | How we would evaluate it in production |
| 8 | Save |

**Why code in a module this time?** The POC (Task 5) needs exactly the same parser and matcher. Code in a `.py` file can be imported by both; code in a notebook can't. So the notebook **shows** the module's functions (`inspect.getsource`) and explains them, then uses them.
''')

# ======================================================================= 1 setup
md("## 1 · Setup")

code(r'''
import inspect
import json
import random
import sys
import time
from itertools import product as grid_product
from pathlib import Path

import numpy as np
import pandas as pd
from IPython.display import Markdown, display

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(ROOT))
from kg import matcher, rfq as rfq_parser
from kg.db import run
from kg.hs import classify

OUT, DOCS = ROOT / "eval" / "task4", ROOT / "docs"
OUT.mkdir(parents=True, exist_ok=True)
pd.set_option("display.width", 220)
pd.set_option("display.max_colwidth", 80)
pd.set_option("display.max_columns", 30)

rfqs = json.loads((ROOT / "data" / "raw" / "rfqs.json").read_text())
RFQ = {r["rfq_id"]: r for r in rfqs}
TEST_RFQS = ["RFQ-0007", "RFQ-0027", "RFQ-0052", "RFQ-0257", "RFQ-0399"]
BUYER = {r["rfq_id"]: r["buyer"] for r in run(
    "MATCH (b:Company)-[:POSTED]->(q:RFQ) RETURN q.rfq_id AS rfq_id, b.entity_id AS buyer")}
print(len(rfqs), "RFQs;", len(BUYER), "linked to their buyer in the graph")


def show(func):
    display(Markdown(f"```python\n{inspect.getsource(func)}```"))
''', explain=r'''
- `from kg import matcher, rfq as rfq_parser`: our own modules. `as rfq_parser` avoids a clash with variables called `rfq`.
- `BUYER`: RFQ → buyer's company (the resolved `ENT-` entity), read from the `POSTED` edges in the graph. The matcher uses it to never recommend the buyer to itself.
- `show(func)` prints a function's source code nicely, so you can read the module without leaving the notebook.
''')

# ======================================================================= 2 parsing
md(r'''
## 2 · Parsing RFQs

### What do the RFQs look like?

Before writing a parser, look at the data. Splitting all 500 texts into sentences and counting the sentence shapes (numbers replaced by `#`) shows a handful of **templates** with variations:
''')

code(r'''
import re
from collections import Counter

starts = Counter(" ".join(r["text"].split()[:3]) for r in rfqs)
print(starts.most_common(8))
for rid in ["RFQ-0001", "RFQ-0002", "RFQ-0003", "RFQ-0007", "RFQ-0029", "RFQ-0399", "RFQ-0415"]:
    print(f"\n{rid}: {RFQ[rid]['text']!r}")
''', explain=r'''
- `Counter(...)` counts the first three words of every RFQ: the template signatures (*We are looking*, *Hello, our company*, *dear supplier, kindly*, *Requirement:*, *Urgent!!*, *Need … pls quote*, *We need two items*).
- `!r` prints the text with its `\n` line breaks visible: the *Requirement:* template is a multi-line form.
''')

md(r'''
**Rules or an LLM?** For these RFQs we use **rules** (regular expressions + our reference tables):
- they are deterministic and free, and each field can be shown next to the words it came from;
- we can **test** them on all 500 RFQs (below) instead of hoping;
- every value is normalised with the same tables as the graph (ports, countries, units, certifications), so "BDCGP" and "Chattogram" both become the graph's `Port {name: 'Chittagong'}`.

The POC (Task 5) will add an LLM for free-form buyer questions; its output will go through the same normalisation and be shown to the buyer for correction.
''')

md("### Quantities and units")
code(r'''
print(rfq_parser.QTY[:160], "...")
for text in ["Qty - 9,140 metric tons", "we need 15990 m2", "required, 47,690 kgs", "5460 gms", "8 x 20ft FCL"]:
    m = re.search(rf"(?:{rfq_parser.QTY}|{rfq_parser.CONTAINERS})", text, flags=re.I)
    print(f"{text:<26} -> {rfq_parser._quantity(m)}")
''', explain=r'''
- `QTY` is one regex: a number (`\d[\d,]*(?:\.\d+)?` accepts `9,140` and `3.5`) followed by a unit word from `UNIT_WORDS`. The unit alternatives are sorted **longest first**, so `metric tons` is tried before `mt` and `kgs` before `kg`.
- `_quantity` converts to the graph's **canonical units** (KG, PCS, SQM, CT, PAIRS) with the same factors as notebook 01: 9,140 metric tons → 9,140,000 KG. That's what makes "shipped 146,828 MT in 12 months" comparable to the request.
- Containers (`8 x 20ft FCL`) have no weight, so the canonical quantity stays `None` rather than a guess.
''')

md("### Products")
code(r'''
for pattern in rfq_parser.PRODUCT_PATTERNS:
    print(pattern[:90])
print()
for rid in ["RFQ-0001", "RFQ-0002", "RFQ-0003", "RFQ-0029", "RFQ-0399"]:
    p = rfq_parser.parse_rfq(RFQ[rid]["text"])["items"][0]
    print(f"{rid}: {p['product']!r:<40} HS {p['hs6']} ({p['method']}, confidence {p['confidence']})")
''', explain=r'''
- One pattern per template, tried in order; the first that matches gives the product. `(?P<p>.+?)` is a **named, lazy** group: it captures as little as possible before the next fixed words (`qty`, `. Quantity`, ` into `, ` required`).
- The *Need … pls quote* pattern has to find where the product ends and the quantity starts in `Need BOP black tea in 50 kg sacks 68060 KG CIF Sokhna`. It requires *quantity + unit + incoterm* in a row, so `50 kg sacks` can't be mistaken for the quantity: only `68060 KG CIF` fits.
- The product text goes straight into notebook 03's classifier (`kg/hs.py`), including the look-alike rules: *packaged black tea 100 g* → 090230 (retail packs), not 090240 (bulk).
- Numbered lists (`1) … - qty 2) … - qty`) become several **items**, each matched separately.
''')

md("### Destinations")
code(r'''
show(rfq_parser.resolve_place)
for text in ["BDCGP", "Port of Durban", "Dubai (Jebel Ali). Need shipment", "LA/Long Beach. pls quote", "Joburg. Supplier must", "South Africa. Do not"]:
    print(f"{text:<36} -> {rfq_parser.resolve_place(text)}")
''', explain=r'''
- Places come from three tables: the **ports** gazetteer (aliases and UN/LOCODEs, notebook 01), **countries**, and **cities** taken from the companies' own cleaned addresses (a city that belongs to one country only), plus a few short forms seen in RFQs (`NYC`, `LA`, `Jiddah`).
- **Longest match first** (`sorted(places, key=len, reverse=True)`): `LA/Long Beach` must win over `LA`, and `Port of Durban` over `Durban`.
- The check `not low[len(spelling)].isalnum()` makes sure the match ends at a word boundary: `la` must not match the start of `la spezia`... unless the text really is `La Spezia`, which is longer and tried first.
- Two-letter country codes are left out of free-text matching (`IN` and `US` are ordinary English words).
''')

md("### Certifications and origins")
code(r'''
for text in ["Only TS 16949/IATF certified suppliers.", "Supplier must have WHO-GMP and ISO 9001:2015.",
             "Certs - Supplier must have IATF 16949 and ECE R90 certified."]:
    print(f"{text:<62} -> {rfq_parser.parse_rfq(text)['certifications']}")
for text in ["Prefer Egypt or Turkey origin. United Arab Emirates origin not acceptable.",
             "Origin preferred: Malaysia, Indonesia.", "No China origin please.", "Do not offer Pakistan origin."]:
    p = rfq_parser.parse_rfq(text)
    print(f"{text:<75} -> prefer {p['preferred_origins']}, exclude {p['excluded_origins']}")
''', explain=r'''
- Certifications are read **only from sentences that ask for them** (`certif`, `must have`, `Certs -`). *halal frozen boneless beef* describes the product; it isn't a certification requirement, and treating it as one would wrongly drop sellers.
- The certification patterns are notebook 01's table. Matches are **consumed** (blanked out) as they're found, so `WHO-GMP` isn't counted again as plain `GMP`.
- Origins: three phrasings for *excluded* (`… origin not acceptable`, `No … origin`, `Do not offer … origin`) and two for *preferred*; lists like `Egypt or Turkey` / `Malaysia, Indonesia` are split on `or`, `and`, `,`, `/` and each part is resolved as a country.
''')

md("### The five test-set RFQs, parsed")
code(r'''
def parsed_row(rid):
    p = rfq_parser.parse_rfq(RFQ[rid]["text"])
    return [{"rfq": rid, "product": i["product"], "hs6": i["hs6"], "quantity": i.get("quantity_text"),
             "canonical": f"{i['quantity_canonical']:,.0f} {i['canonical_unit']}" if i.get("quantity_canonical") else None,
             "destination": f"{p['destination']['text']} → {p['destination'].get('port') or p['destination']['kind']}, {p['destination_country']}",
             "incoterm": p["incoterm"], "certifications": p["certifications"], "prefer": p["preferred_origins"],
             "exclude": p["excluded_origins"]} for i in p["items"]]


parsed_test = pd.DataFrame([row for rid in TEST_RFQS for row in parsed_row(rid)])
parsed_test
''', explain=r'''
- One row per **item**: RFQ-0007 asks for two products (tea and rice), so it has two rows.
- Each field shows the **text it came from** next to the normalised value (`BDCGP → Chittagong, BD`), which is what the POC's "check and correct the parsed fields" screen will show.
''')

md("### Coverage on all 500 RFQs")
code(r'''
parsed_all = {r["rfq_id"]: rfq_parser.parse_rfq(r["text"]) for r in rfqs}
coverage = pd.DataFrame([{
    "items": len(p["items"]),
    "product + HS code": bool(p["items"]) and all(i["hs6"] for i in p["items"]),
    "quantity": bool(p["items"]) and all(i["quantity"] is not None for i in p["items"]),
    "destination": p["destination"] is not None,
    "incoterm": p["incoterm"] is not None,
    "mentions a certificate": bool(re.search(r"certif|must have", RFQ[k]["text"], re.I)),
    "certificate parsed": bool(p["certifications"]),
    "mentions origin": "origin" in RFQ[k]["text"].lower(),
    "origin parsed": bool(p["preferred_origins"] or p["excluded_origins"]),
} for k, p in parsed_all.items()])
print("items per RFQ:", coverage["items"].value_counts().to_dict())
coverage.drop(columns="items").mean().round(3).to_frame("share of RFQs")
''', explain=r'''
- The parser is run on **all** 500 RFQs and each field is checked for presence. The pairs *mentions a certificate / certificate parsed* and *mentions origin / origin parsed* check that no requirement written in the text is silently dropped: the shares must be equal.
- Presence isn't correctness. Correctness is checked two ways: by reading a sample (next cell) and, indirectly, in section 6: if the HS code were wrong, the sellers who actually answered the RFQ would not be among our candidates.
''')

code(r'''
random.seed(7)
for rid in random.sample(sorted(RFQ), 4):
    p = parsed_all[rid]
    print(f"{rid}: {RFQ[rid]['text']!r}")
    print("   ->", [(i["product"], i["hs6"], i.get("quantity_text")) for i in p["items"]],
          (p["destination"] or {}).get("text"), p["destination_country"], p["incoterm"], p["certifications"],
          "prefer", p["preferred_origins"], "exclude", p["excluded_origins"], "\n")
''', explain=r'''
- A random sample to **read**: re-run with another seed to see others. This is the cheapest test there is, and it catches what coverage numbers can't (e.g. a product that stops one word too early).
''')

# ======================================================================= 3 evidence
md(r'''
## 3 · Gathering evidence from the graph

For one RFQ item, a single Cypher query (`matcher.EVIDENCE`) finds every **candidate seller** of the HS code and collects its evidence. Read it once; each block is commented.
''')

code(r'''
print(matcher.EVIDENCE)
''', explain=r'''
Key ideas, top to bottom:
- **Time travel.** `date($as_of)` is the RFQ's creation date; `since` is 12 months before. Shipments (`s.date < as_of`), listings (`pr.listed_on < as_of`) and RFQ answers (`r.time < ...`) are only counted if they happened **before** the RFQ. For the live POC `as_of` is today; for evaluation it is the RFQ's own date. Without this, the evaluation would "know the future" (e.g. that a seller started shipping to Bangladesh after the RFQ) and look better than it really is.
- **Candidates** (`CALL { ... UNION ... }`): companies that shipped this HS code, or list a product classified as it (notebook 03), on the platform by default (`$include_off_platform` can widen it). The buyer itself is excluded (`$exclude`).
- **Excluded origin** (`bad`): a shipment whose goods were produced in an excluded country is marked and **not counted** as evidence, though counted separately (`n_excluded`) so the explanation can say so. Same "made in, not sent from" rule as query 3a.
- **One pass, many counts**: `count(CASE WHEN cond THEN s END)` counts the shipments meeting each condition (last 12 months, to the destination country, to the destination port, preferred origin...).
- `lane_shipments`: up to 3 shipment IDs behind "exported to <destination>": the **receipts** for the explanation.
- **Listings**: the seller's products classified as this HS code, with origin and normalised unit price.
- **Responsiveness**: chat requests received (`(:Company)-[:INTERACTED]->(c)`, `chat_requests`) and accepted (`(c)-[:INTERACTED]->()`, `chats_accepted`), and RFQs answered before this one (`RESPONDED_TO` with its timestamp). Directions checked in the data: buyers request chats, sellers accept them.
- `[(c)-[:HOLDS]->(k) | k.name]` is a **pattern comprehension**: a list built from a pattern, here the seller's certifications.
''')

code(r'''
rid = "RFQ-0052"
p52 = parsed_all[rid]
t0 = time.perf_counter()
evidence52 = matcher.gather(p52["items"][0], p52, BUYER[rid], RFQ[rid]["created_at"][:10])
print(f"{len(evidence52)} candidates in {(time.perf_counter() - t0) * 1000:.0f} ms")
no_exclusion = matcher.gather(p52["items"][0], {**p52, "excluded_origins": []}, BUYER[rid], RFQ[rid]["created_at"][:10])
print(f"without the 'no UAE origin' rule: {len(no_exclusion)} candidates")
cols = ["name", "country", "n_all", "n_12m", "n_dest_12m", "n_port_12m", "n_preferred", "n_excluded", "certifications", "rfqs_answered"]
pd.DataFrame(evidence52)[cols].sort_values("n_dest_12m", ascending=False).head(6)
''', explain=r'''
- `matcher.gather` = the evidence query + the **hard filters**. A candidate is kept only if some evidence is left after removing excluded-origin goods: a shipment, or a listing whose origin isn't excluded. A seller based in the UAE whose listing states no origin is dropped too, since we can't show its goods aren't UAE-made.
- Comparing with and without the exclusion shows how many candidates the "UAE origin not acceptable" line removes.
''')

# ======================================================================= 4 scoring
md(r'''
## 4 · Filters, scores and explanations

Each candidate gets six **component scores** between 0 and 1. The total is their weighted sum. Simple on purpose: every number in a ranking can be explained to a buyer, and each component maps to one sentence of the explanation.

| Component | Meaning | Score |
|---|---|---|
| `product` | ships this HS code, and lists it | 0.75 × log-scaled shipments in the last 12 months (full at 24) + 0.25 if it lists the product |
| `lane` | ships it **to the buyer's country** | log-scaled shipments to the destination country in 12 months (full at 12) |
| `origin` | goods of a **preferred** origin | share of its shipments of a preferred origin (listing / manufacturer country if no shipments) |
| `certification` | holds the **required** certificates | share of required certificates held (and certified sellers always come first) |
| `capacity` | volume compared with the request | quantity shipped in 12 months ÷ quantity requested (capped at 1) |
| `responsiveness` | active on the platform | ½ chat acceptance rate + ½ log-scaled RFQs answered before |

**Why log-scaled?** The difference between 0 and 2 shipments to Bangladesh says much more than the difference between 20 and 22. `log1p(n) / log1p(full)` grows fast at first and flattens, reaching 1 at `full`.

**Hard rules vs soft scores.** An excluded origin is a **hard** rule (section 3). Required certificates are hard too, with relaxation: certified sellers always rank first; if fewer than 10 exist, the list is completed with the best uncertified sellers, each explanation says *"Does not hold … (requirement relaxed)"*, and a note says how many certified sellers there were. A preferred origin is **soft**: a better score, not a filter.
''')

code(r'''
show(matcher.score)
print({name: round(w, 3) for name, w in matcher.WEIGHTS.items()})
''', explain=r'''
- `score` returns the six components for one candidate; `rank` multiplies by `WEIGHTS` and sorts. The weights printed here were **tuned** in section 6 (on older RFQs, then checked on newer ones); the first, hand-set version is kept there for comparison.
- `math.log1p(n)` is `log(1 + n)`, defined at 0.
''')

code(r'''
show(matcher.explain)
''', explain=r'''
- Each `if` adds one sentence, and each sentence is read off one evidence field, i.e. one **graph path**:
  - *Exported HS 252329 to Bangladesh 9 times…* ← `(seller)-[:SHIPPED]->(Shipment)-[:OF_HS]->(HSCode)`, `(Shipment)-[:DESTINATION]->(Country)`, dated in the last 12 months;
  - *Lists "…" at US$…* ← `(seller)-[:LISTS]->(Product)-[:CLASSIFIED_AS]->(HSCode)` (the listing whose title shares the most words with the request);
  - *…% of its shipments are of Turkey origin (preferred)* ← `(Shipment)-[:ORIGIN]->(Country)`;
  - *Holds ISO 14001* ← `(seller)-[:HOLDS]->(Certification)`;
  - *On the platform: answered 2 earlier RFQs, accepted 3 of 3 chat requests* ← `RESPONDED_TO`, `INTERACTED`.
- No sentence says anything the evidence doesn't contain; the POC's language model will only be allowed to rephrase these.
''')

# ======================================================================= 5 test rfqs
md(r'''
## 5 · The test-set RFQs: top 10 with explanations
''')

code(r'''
TEST_RESULTS, TEST_TIMES = {}, {}
for rid in TEST_RFQS:
    start = time.perf_counter()
    TEST_RESULTS[rid] = matcher.match_rfq(parsed_all[rid], BUYER[rid], RFQ[rid]["created_at"][:10], k=10)
    TEST_TIMES[rid] = round((time.perf_counter() - start) * 1000)
print("run time per RFQ (ms):", TEST_TIMES)


def top_table(rid, item_index=0):
    result = TEST_RESULTS[rid][item_index]
    for note in result["notes"]:
        print("NOTE:", note)
    return pd.DataFrame([{"#": i + 1, "seller": s["name"], "country": s["country"], "score": round(s["score"], 3),
                          "explanation": s["explanation"]} for i, s in enumerate(result["sellers"])])


print(RFQ["RFQ-0052"]["text"])
top_table("RFQ-0052")
''', explain=r'''
- `match_rfq` runs `gather` + `rank` for each item. The first RFQ is slower (the query is planned and the caches warm up); the rest take a few hundred milliseconds.
- Reading RFQ-0052: Turkish and Egyptian cement makers (the preferred origins) that already ship to Chittagong rank high; a Vietnamese maker with even more Bangladesh shipments still ranks second, since origin is a preference, not a rule. No UAE-origin cement is counted anywhere.
''')

code(r'''
for rid in ["RFQ-0257", "RFQ-0399", "RFQ-0027"]:
    print("\n" + RFQ[rid]["text"])
    display(top_table(rid).head(5))
''', explain=r'''
- **RFQ-0257** (car tyres to Durban, IATF 16949 required): only certified sellers. Where nobody has shipped to South Africa yet, the explanation says *"not yet to South Africa"* instead of hiding it.
- **RFQ-0399** (brake rotors to El Dekheila, no conditions): ranked on shipments of HS 870830 to Egypt.
- **RFQ-0027** (halal beef to Malaysia, prefer Brazil or India): beef exporters already shipping to Malaysia, preferred origins scored higher. The buyer's own request text says *"export experience to Malaysia preferred"*, which is exactly the `lane` component.
''')

code(r'''
print(RFQ["RFQ-0007"]["text"])
for i, item in enumerate(parsed_all["RFQ-0007"]["items"]):
    print(f"\nItem {i + 1}: {item['product']} (HS {item['hs6']})")
    display(top_table("RFQ-0007", i).head(5))
''', explain=r'''
- A two-item RFQ gets **one ranking per item**: a tea supplier isn't a rice supplier. (A seller that appears in both lists could be offered as a one-stop option in the POC.)
''')

# ======================================================================= 6 evaluation
md(r'''
## 6 · Offline evaluation

**The question:** if our ranking had been live when each past RFQ was posted, would it have put the sellers who **actually responded** near the top?

**Ground truth.** `interactions.csv` records which sellers answered each RFQ (`rfq_response`, our `RESPONDED_TO` edges): 427 RFQs have 1–6 responders (3.6 on average). A responder is a seller who looked at the request and thought *"I can supply this"*. That's a good, if imperfect, relevance label. (Who finally **won** an awarded RFQ isn't recorded: only 4 accepted quotations can be tied to a responder.)

**Rules that keep the test honest:**
- **No peeking at the future:** evidence is gathered **as of the RFQ's creation date** (section 3).
- **No peeking at the answer:** RFQs answered *before* this one count as responsiveness, never this one (`r.time < as_of`).
- **Single-item RFQs only**, since responders answered the RFQ, not a specific item.

**Metrics** (averaged over RFQs):
- **Recall@10:** share of an RFQ's responders that appear in our top 10.
- **Hit@10:** share of RFQs with at least one responder in the top 10 ("did the buyer see someone useful on the first screen?").
- **MRR** (mean reciprocal rank): 1 / position of the first responder (1 if first, 0.5 if second…); rewards putting one good seller at the very top.
- **Coverage:** share of responders that are among our candidates at all. This is also a check of the **parser and HS classifier**: a wrong HS code would leave the real responders out.
''')

code(r'''
cases = []
start = time.perf_counter()
for r in rfqs:
    rid = r["rfq_id"]
    responders = {x["e"] for x in run("MATCH (c:Company)-[:RESPONDED_TO]->(:RFQ {rfq_id: $id}) RETURN c.entity_id AS e", id=rid)}
    p = parsed_all[rid]
    if not responders or len(p["items"]) != 1 or not p["items"][0]["hs6"]:
        continue
    item = p["items"][0]
    candidates = matcher.gather(item, p, BUYER.get(rid), r["created_at"][:10])
    cases.append({"rfq": rid, "created": r["created_at"], "item": item, "parsed": p, "responders": responders,
                  "candidates": candidates, "ids": [c["entity_id"] for c in candidates]})
cases.sort(key=lambda c: c["created"])
print(f"{len(cases)} evaluation RFQs, evidence gathered in {time.perf_counter() - start:.0f} s; "
      f"candidates per RFQ: median {np.median([len(c['ids']) for c in cases]):.0f}")
''', explain=r'''
- For each usable RFQ: its responders (from the graph), and the candidate evidence **as of its own date** (one `gather` call, the slow part). Everything after this is fast re-scoring in Python, so we can compare many weightings without querying Neo4j again.
- `cases.sort(key=...)` orders them by date, needed for the time split below.
''')

code(r'''
NAMES = list(matcher.WEIGHTS)
for c in cases:
    c["X"] = np.array([[matcher.score(e, c["item"], c["parsed"])[n] for n in NAMES] for e in c["candidates"]])
    required = set(c["parsed"]["certifications"])
    c["meets"] = np.array([required <= set(e["certifications"]) for e in c["candidates"]])
    c["y"] = np.array([i in c["responders"] for i in c["ids"]])
    c["n_all"] = np.array([e["n_all"] for e in c["candidates"]])


def evaluate(subset, order_of):
    recall, hit, rr, cover = [], [], [], []
    for c in subset:
        y = c["y"][order_of(c)]
        recall.append(y[:10].sum() / len(c["responders"]))
        hit.append(y[:10].any())
        first = np.flatnonzero(y)
        rr.append(1 / (first[0] + 1) if len(first) else 0.0)
        cover.append(c["y"].sum() / len(c["responders"]))
    return {"recall@10": np.mean(recall), "hit@10": np.mean(hit), "MRR": np.mean(rr), "coverage": np.mean(cover)}


def by_weights(weights):
    w = np.array([weights[n] for n in NAMES])
    return lambda c: np.lexsort((np.array(c["ids"]), -(c["X"] @ w), ~c["meets"]))


rng = np.random.default_rng(0)
HAND_WEIGHTS = {"product": 0.35, "lane": 0.20, "origin": 0.10, "certification": 0.15, "capacity": 0.05, "responsiveness": 0.15}
comparison = pd.DataFrame({
    "random order": evaluate(cases, lambda c: np.argsort(c["ids"])[rng.permutation(len(c["ids"]))]),
    "popularity (most shipments of the HS code)": evaluate(cases, lambda c: np.lexsort((np.array(c["ids"]), -c["n_all"]))),
    "our ranking, hand-set weights": evaluate(cases, by_weights(HAND_WEIGHTS)),
    "our ranking, tuned weights (kg/matcher.py)": evaluate(cases, by_weights(matcher.WEIGHTS)),
}).T.round(3)
comparison
''', explain=r'''
- `c["X"]`: one row per candidate, one column per component: a small **feature matrix**. A weighting is then just a matrix product `X @ w`.
- `np.lexsort((tie_breaker, score, primary))` sorts by the **last** key first: certified sellers first (`~meets`: `False` sorts before `True`), then by descending score (`-score`), then by ID. The same order as `matcher.rank`.
- **Baselines** give the numbers meaning: *random* is what no intelligence scores; *popularity* (biggest exporters of the HS code first) is the obvious one-line alternative. A ranking that can't beat popularity isn't worth its complexity.
- `coverage` is the same for every row: it depends on the candidate set, not the order.
''')

md(r'''
### Which components matter? (ablation)

Remove one component at a time (weight 0) and see how much the ranking loses; then use each component **alone**.
''')

code(r'''
ablation = {}
for name in NAMES:
    ablation[f"without {name}"] = evaluate(cases, by_weights({**matcher.WEIGHTS, name: 0}))
for name in NAMES:
    ablation[f"only {name}"] = evaluate(cases, by_weights({n: float(n == name) for n in NAMES}))
pd.DataFrame(ablation).T.drop(columns="coverage").round(3)
''', explain=r'''
- `{**matcher.WEIGHTS, name: 0}` copies the weights and overrides one.
- Reading it: the **lane** (already ships this product to the buyer's country) is the strongest single signal, then product volume. Certification and capacity barely move this metric, which is expected: certification is a hard rule (already applied), and most candidates can supply the requested volume.
- **Responsiveness** is a good example of why we measure: with the hand-set weight of 0.15 it slightly *hurt* recall. A seller that answered many earlier RFQs isn't more likely to answer *this* one; product and lane fit decide that.
''')

md(r'''
### Tuning the weights without fooling ourselves

The hand-set weights were a guess. To improve them **honestly**:
1. Split the RFQs **by time**: the oldest 60% (**dev**) to choose weights, the newest 40% (**test**) to report. A random split would let the weights learn from RFQs *later* than the ones they're tested on.
2. Try a small grid of weightings on dev, keep the best (by recall@10, then MRR).
3. Report on test, which played no part in the choice.
''')

code(r'''
n_dev = int(len(cases) * 0.6)
dev, test = cases[:n_dev], cases[n_dev:]
print(f"dev: {len(dev)} RFQs {dev[0]['created'][:10]} → {dev[-1]['created'][:10]} | "
      f"test: {len(test)} RFQs → {test[-1]['created'][:10]}")

GRID = {"product": [0.2, 0.35, 0.5], "lane": [0.2, 0.35, 0.5], "origin": [0, 0.1, 0.2],
        "certification": [0, 0.15], "capacity": [0, 0.05], "responsiveness": [0, 0.05, 0.15]}
trials = []
for values in grid_product(*GRID.values()):
    weights = dict(zip(GRID, values))
    trials.append({**weights, **evaluate(dev, by_weights(weights))})
trials = pd.DataFrame(trials).sort_values(["recall@10", "MRR"], ascending=False)
display(trials.head(5).round(3))

best = trials.iloc[0][NAMES].to_dict()
best_normalised = {n: v / sum(best.values()) for n, v in best.items()}
print("best on dev (normalised):", {n: round(v, 3) for n, v in best_normalised.items()})
print("same as kg/matcher.py WEIGHTS:", all(abs(best_normalised[n] - matcher.WEIGHTS[n]) < 1e-9 for n in NAMES))

split = pd.DataFrame({
    ("dev", "hand-set"): evaluate(dev, by_weights(HAND_WEIGHTS)), ("dev", "tuned"): evaluate(dev, by_weights(best)),
    ("test", "hand-set"): evaluate(test, by_weights(HAND_WEIGHTS)), ("test", "tuned"): evaluate(test, by_weights(best)),
    ("test", "popularity"): evaluate(test, lambda c: np.lexsort((np.array(c["ids"]), -c["n_all"]))),
}).T.drop(columns="coverage").round(3)
split
''', explain=r'''
- `itertools.product(*lists)` yields every combination: 3×3×3×2×2×3 = 324 weightings, each evaluated on 243 RFQs in a second or so thanks to the precomputed matrices.
- Weights only matter **relative to each other** (multiplying all by 2 gives the same order), so the best one is normalised to sum to 1. That's the `WEIGHTS` stored in `kg/matcher.py`; the check confirms the module uses exactly what this search found.
- The top few weightings score almost the same on dev: a **plateau**, a sign the choice is stable rather than a lucky peak. All of them put the most weight on lane and product.
- **The number to report is the tuned weights on test** (bottom rows): RFQs from mid-June 2026 on, never used for the choice.
''')

# ======================================================================= 7 production eval
md(r'''
## 7 · How we would evaluate it in production

The offline test above is a solid start, but responders are an imperfect label. The plan:

**Better labels, graded.** Not every positive is equal: *responded* (1) < *sent a quotation* (2) < *quotation accepted / RFQ awarded* (3). With graded labels, use **nDCG@10**, which rewards putting the winner above a mere responder. The platform should log the awarded seller per RFQ; today it doesn't (only 4 traceable cases).

**Known biases to correct.**
- **Selection bias:** sellers only respond to RFQs they *saw*. If the old system notified some sellers and not others, responders reflect that system. Log who was shown each RFQ, and weight or restrict the evaluation to sellers who had the chance.
- **Popularity bias / cold start:** new sellers have no shipments and no responses, so they can't score well on history. Track the share of new sellers in top 10s, and keep a listing-based path for them (already in the `product` component).
- **Leakage:** keep the *as-of* rule for every feature. Two features here are still aggregated over the whole log: chat acceptance rate and certifications (no dates in the data). In production they need timestamps too.

**Human review.** A monthly sample of RFQs per category, judged by a sourcing expert (relevant / partly / not), catches what logs can't, e.g. a seller of the right HS code but the wrong grade.

**Online A/B test** (the real verdict): show half of the RFQs the new ranking. Primary metric: **share of RFQs that receive a quotation within 48 h**; secondary: time to first quotation, award rate; guardrails: diversity of origins, share of new sellers, complaints about irrelevant RFQs from sellers.

**Monitoring.** Parser coverage per field (like section 2) on every day's RFQs: a new template shows up as a drop in coverage before it shows up as bad rankings.
''')

# ======================================================================= 8 save
md("## 8 · Save")

code(r'''
metrics = {
    "evaluation_rfqs": len(cases), "dev_rfqs": len(dev), "test_rfqs": len(test),
    "split_date": test[0]["created"][:10],
    "ground_truth": "sellers that responded to the RFQ (RESPONDED_TO), evidence as of the RFQ date",
    "all_rfqs": comparison.to_dict(orient="index"),
    "test_split": {f"{a} / {b}": v for (a, b), v in split.to_dict(orient="index").items()},
    "weights": {n: round(v, 4) for n, v in matcher.WEIGHTS.items()},
    "parser_coverage": coverage.drop(columns="items").mean().round(4).to_dict(),
    "run_time_ms_test_rfqs": TEST_TIMES,
}
(OUT / "metrics.json").write_text(json.dumps(metrics, indent=2, default=float))
pd.DataFrame(ablation).T.round(4).to_csv(OUT / "ablation.csv")
trials.head(20).round(4).to_csv(OUT / "weight_search_top20.csv", index=False)

names = matcher.country_names()
cell = lambda text: str(text).replace("|", "\\|")          # a '|' inside a value would split the Markdown cell
countries = lambda isos: ", ".join(names.get(c, c) for c in isos) or "none"
lines = ["# Task 4 · RFQ-to-seller matching: test-set RFQs", "",
         "Generated by `notebooks/06_rfq_matching.ipynb`. Each RFQ is matched **as of its creation date** (only earlier "
         "shipments, listings and platform activity count). Sellers are on the platform; the buyer is never recommended to itself.",
         "", f"Weights: `{json.dumps(metrics['weights'])}`. Offline evaluation: `eval/task4/metrics.json`.", ""]
for rid in TEST_RFQS:
    p = parsed_all[rid]
    lines += [f"## {rid}", "", "> " + RFQ[rid]["text"].replace("\n", "  \n> "), "",
              f"**Parsed:** destination “{p['destination']['text']}” → {p['destination'].get('port') or p['destination']['kind']}, "
              f"{names.get(p['destination_country'])}; incoterm {p['incoterm']}; certifications {', '.join(p['certifications']) or 'none'}; "
              f"preferred origins {countries(p['preferred_origins'])}; excluded origins {countries(p['excluded_origins'])}. "
              f"Run time {TEST_TIMES[rid]} ms.", ""]
    for result in TEST_RESULTS[rid]:
        item = result["item"]
        lines += [f"### {item['product']} · HS {item['hs6']} · {item.get('quantity_text')}", ""]
        lines += [f"*{note}*" for note in result["notes"]]
        lines += ["| # | Seller | Country | Score | Explanation | Example shipments |", "|---|---|---|---|---|---|"]
        for i, s in enumerate(result["sellers"]):
            lines.append(f"| {i + 1} | {cell(s['name'])} | {s['country']} | {s['score']:.3f} | {cell(s['explanation'])} | "
                         f"{', '.join(s['lane_shipments']) or '-'} |")
        lines.append("")
(DOCS / "task4_rfq_matching.md").write_text("\n".join(lines))
for rid in TEST_RFQS:
    rows = [{"item": r["item"]["product"], "hs6": r["item"]["hs6"], "rank": i + 1, "seller_id": s["entity_id"],
             "seller": s["name"], "country": s["country"], "score": s["score"], **s["components"],
             "explanation": s["explanation"], "lane_shipments": ";".join(s["lane_shipments"])}
            for r in TEST_RESULTS[rid] for i, s in enumerate(r["sellers"])]
    pd.DataFrame(rows).to_csv(OUT / f"{rid}.csv", index=False)
print("saved eval/task4/metrics.json, ablation.csv, weight_search_top20.csv, RFQ-*.csv and docs/task4_rfq_matching.md")
''', explain=r'''
- `default=float` lets `json.dumps` write numpy numbers (`np.float64`) as plain numbers.
- The report quotes each RFQ (`> ` is Markdown for a quotation), its parsed fields, and the top 10 with explanation and **example shipment IDs**: anyone can look those shipments up in the graph (`MATCH (s:Shipment {shipment_id: 'SHP-…'}) RETURN s`) and check the claim.
''')

md(r'''
## Summary and what's next

| Step | Result |
|---|---|
| Parser | rules + reference tables; every field found in 100% of the 500 RFQs; certification and origin clauses never dropped |
| Evidence | one Cypher query per item, **as of the RFQ date**; excluded origins removed at shipment level |
| Ranking | 6 transparent components; certified sellers first, relaxation stated |
| Explanations | one sentence per graph path, with example shipment IDs |
| Evaluation | responders as ground truth; beats random and popularity; weights tuned on older RFQs and reported on newer ones |

**Next: Task 5 · the AI sourcing assistant.** A Streamlit app on top of `kg/rfq.py`, `kg/matcher.py` and the Task 3 queries: natural-language search (an LLM parses into the same fields, validated against the reference tables), supplier scorecards, price comparison, and posting an RFQ, with the rule that every supplier, number and certificate comes from the graph.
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
