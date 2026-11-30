# B2B Trade Knowledge Graph

A knowledge graph of companies, products, HS codes, shipments, buyer requests (RFQs) and platform interactions, built in Neo4j from the candidate pack. It is used for business queries and for ranking sellers against an RFQ, with explanations that come from paths in the graph.

The work is in six notebooks, run in order. Each one reads the previous one's output and writes its results to `eval/` and `docs/`.

| # | Notebook | Task | Result |
|---|---|---|---|
| 01 | [Data cleaning](notebooks/01_data_cleaning.ipynb) | 2 | Names, addresses, units, dates and countries normalised; placeholder parties ("TO THE ORDER OF …") removed |
| 02 | [Entity resolution](notebooks/02_entity_resolution.ipynb) | 2 | 5,020 registrations → 4,115 companies. **Precision 0.98, recall 0.98, F1 0.98** on `er_labels.csv` (5-fold CV, scored on final clusters) |
| 03 | [HS mapping](notebooks/03_hs_mapping.ipynb) | 2 | **100 / 100** on `product_hs_labels.csv`; 0.90 on shipment descriptions the model never saw; abstains below confidence 0.5 |
| 04 | [Ontology and load](notebooks/04_ontology_and_load.ipynb) | 1, 2 | 11 node labels, 20 relationship types, 68,100 nodes, 424,048 relationships, loaded in ~56 s |
| 05 | [Business queries](notebooks/05_business_queries.ipynb) | 3 | Four Cypher queries with outputs, timings and assumptions: [docs/task3_queries.md](docs/task3_queries.md) |
| 06 | [RFQ matching](notebooks/06_rfq_matching.ipynb) | 4 | Top-10 sellers per RFQ with explanations: [docs/task4_rfq_matching.md](docs/task4_rfq_matching.md) |
| – | [Sourcing assistant app](app/streamlit_app.py) | 5 | Search, supplier scorecard, price comparison, post an RFQ. Test-set outputs: [docs/task5_poc_test_set.md](docs/task5_poc_test_set.md) |

**Design note** (scaling to 50 M nodes, entity resolution with new data, what's next, what was skipped): [docs/design_note.md](docs/design_note.md) · [PDF, 2 pages](docs/design_note.pdf). The demo video is in progress.

## Results at a glance

**Task 3 queries** (Neo4j 2026.10.2 Community, local machine; cold first run → warm median)

| Query | Rows | Cold | Warm |
|---|---|---|---|
| 3a Alternative suppliers of HS Y for buyer X, excluding origin Z | 10 | 403 ms | 21 ms |
| 3b Buyers importing category A that never interacted with a seller on the platform | 154 | 112 ms | 14 ms |
| 3c Sellers sending more than 60 % of export value to a single buyer | 335 | 318 ms | 160 ms |
| 3d Five companies most similar to company X by trade pattern | 5 | 374 ms | 9 ms |

**Task 4 RFQ matching.** The ground truth is the sellers that actually responded to each RFQ. Evidence is taken only from before the RFQ date. Weights were tuned on the earlier 60 % of RFQs and tested on the later 40 %.

| Ranking (163 held-out RFQs) | hit@10 | recall@10 | MRR |
|---|---|---|---|
| Popularity (most shipments of the HS code) | 0.76 | 0.40 | 0.34 |
| Graph-based ranking, hand-set weights | 0.84 | 0.51 | 0.39 |
| Graph-based ranking, tuned weights | **0.87** | **0.58** | **0.40** |

The ablation and the full metrics are in `eval/task4/`.

**Task 5 sourcing assistant.** All of the POC test set (8 queries, 5 RFQs, 3 scorecards) runs with no errors, in 20–320 ms per query. Full outputs: [docs/task5_poc_test_set.md](docs/task5_poc_test_set.md) and `eval/task5/`.

A plain-language explanation of the whole approach, written for non-technical readers, is in [docs/approach_explained.pdf](docs/approach_explained.pdf).

## Setup

**1. Python** (3.12)

```bash
conda env create -f environment.yml && conda activate kg-trade
# or:  python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

**2. Neo4j.** Neo4j 5 or later (developed on 2026.10.2 Community). Local install, Docker or AuraDB all work.

```bash
docker run -d --name neo4j -p 7474:7474 -p 7687:7687 -e NEO4J_AUTH=neo4j/<password> neo4j:latest
```

**3. Credentials**

```bash
cp .env.example .env        # set NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
python -m kg.db             # prints the Neo4j version and node count
```

**4. Build and load the graph.** This runs the notebooks in order. Notebook 04 empties the target database before loading.

```bash
for nb in notebooks/0[1-6]_*.ipynb; do
  jupyter nbconvert --to notebook --execute --inplace "$nb"
done
```

The committed notebooks already contain their outputs, so they can be read without running anything.

**5. Run the sourcing assistant**

```bash
streamlit run app/streamlit_app.py         # opens http://localhost:8501
python tools/run_test_set.py               # re-runs the POC test set → docs/task5_poc_test_set.md
```

A search or a company can be opened straight from the address bar, e.g. `http://localhost:8501/?q=brake pads with IATF 16949, no China origin` or `?company=CMP-00260` (shown in the Scorecard tab).

## Sourcing assistant (Task 5): request design and guardrails

**Language model: none. Cost per query: US$0.00.** The assignment allows "any LLM provider or local model". This POC uses a local model, the HS classifier from notebook 03, together with rules on the reference tables. It uses no generative LLM. This choice was deliberate:

- **Nothing can be invented.** No part of the system writes free text. Every sentence on screen is a template filled with values from one graph query, so a made-up supplier, price or certificate is impossible by design, not just checked for afterwards.
- **It's free, fast and repeatable.** A query takes 20–320 ms, the same request always gives the same answer, and the reviewer needs no API key to run it.
- **It covers the test set.** All 8 test queries are understood correctly. The trade-off is that unusual phrasing a rule doesn't cover is missed. See "What would change with an LLM" below.

**How a request is understood** (`kg/search.py`). This replaces the prompt; each step is shown on screen under "What the assistant understood", next to the words it came from.

| Step | Rule | Example |
|---|---|---|
| Quantity | Number + unit word, or a container count; unit words map to the canonical shipment units (`kg/rfq.py`) | "2 x 40ft containers" |
| Certifications | Patterns from `ref/certifications.csv`; the number after the name is consumed with it | "IATF 16949", "ISO 9001" |
| Product | The words before the first condition word (*with, from, for, origin, suppliers…*) | "Brake pads" |
| HS code | Local classifier (TF-IDF + logistic regression, notebook 03); abstains below 0.5 confidence and offers its top 3 | 870830, confidence 1.00 |
| Places | Countries, nationality words (`ref/demonyms.csv`), ports and cities from the reference tables | "Saudi", "KSA", "Mombasa" |
| Role of each place | The words around it: *no / not / excluding* → excluded origin; *from / … origin* → wanted origin; *ship to / experience shipping to* → must already ship there; *to / in / for* → destination | "no China origin" → excluded |
| Grade or size | Codes such as `ICUMSA 45`, `600x600`, `205/55R16`, `1121`, matched against shipment descriptions and listing titles | "1121" in 213 of 994 rice shipments |
| Seller type | *manufacturer / factory / producer* → must be registered as a manufacturer | Q3 |
| Question type | *price / prices / going price / cost* → price comparison as well as suppliers | Q5, Q8 |

**Guardrails**

1. **Graph-only facts.** Suppliers, numbers and sentences are read from Cypher results (`kg/matcher.py`, `kg/prices.py`, `kg/scorecard.py`). Each answer lists receipts: shipment (SHP-) and listing (PRD-) IDs that can be looked up in Neo4j.
2. **Requirements are checked per seller**, never assumed. Each row shows ✅ or ❌ for every requirement the buyer gave: certifications, origin, lane experience, manufacturer, grade or size.
3. **Nothing found → said plainly.** If no seller meets every requirement, the assistant says so and shows the closest alternatives, with what was relaxed written on each row. If no seller has the HS code at all, it tries the other codes of the same 4-digit heading and says so. If the product can't be classified, it shows the classifier's top 3 codes for the buyer to choose from.
4. **Excluded origins are hard filters.** Shipments of an excluded origin don't count as evidence, and the explanation says how many were left out. Listings of an excluded origin are dropped.
5. **The buyer can correct the parse.** The HS code can be changed in Search. In "Post a sourcing request", every parsed field (items, HS, quantity, destination, certifications, origins) is an editable form before matching.
6. **Comparable prices only.** Prices are compared in one canonical unit, outliers (Tukey fences on log price) are removed with a count, and a note warns when incoterms are mixed (CIF includes freight, FOB doesn't).

**What would change with an LLM.** An LLM would replace only the first step (text → the same structured request), with the rule parser as a fallback and the same validation against the reference tables. The graph queries, the requirement checks and the template sentences would stay as they are, so the guardrails above would still hold.

## Repository layout

| Path | Contents |
|---|---|
| `data/raw/` | Candidate pack, unchanged |
| `data/clean/` | Intermediate tables written by notebooks 01–03 (not committed; rebuilt by running them) |
| `ref/` | Hand-built reference tables: country and port spellings, units, certification patterns, city aliases, HS look-alike rules |
| `notebooks/` | The pipeline, with an explanation under every code cell |
| `kg/` | Reusable modules: `db.py` (Neo4j connection), `hs.py` (HS classifier), `rfq.py` (RFQ parser), `matcher.py` (seller ranking), `search.py` (free-text search), `prices.py` (price comparison), `scorecard.py` (supplier scorecard), `poc.py` (entry points used by the app) |
| `app/` | Streamlit sourcing assistant (`streamlit_app.py`) |
| `queries/` | The Task 3 Cypher queries as standalone files |
| `models/` | Trained HS classifier (`hs_classifier.joblib`, written by notebook 03) |
| `eval/` | Metrics and query / RFQ outputs as JSON and CSV |
| `docs/` | Schema diagram, Task 3 and Task 4 reports, plain-language explainer PDF |
| `practice/` | Small loader for raw sample data, used to learn Cypher before the real pipeline |
| `tools/` | Scripts that generate notebooks 05–06, run the POC test set (`run_test_set.py`) and build the explainer PDF (needs `reportlab`) |

## Main design choices

- **A shipment is a node, not an edge.** It links a seller, a consignee, an HS code, an origin, a destination and two ports. Making it a node keeps each of those links queryable.
- **A registration is separate from the company.** `Registration -[:REGISTRATION_OF]-> Company` keeps every original record, so a merge can be traced or undone. Off-platform shipment parties become `Company {on_platform: false}`.
- **Entity resolution.**
  - Blocking on website, email, phone and name keys (blocking recall 1.0).
  - A logistic-regression pair model, then average-linkage clustering.
  - Cannot-link rules for sister companies (same group name, different trade).
- **HS mapping.**
  - Uses the declared HS code where there is one.
  - Otherwise a TF-IDF and logistic-regression classifier, with rules that separate look-alike codes.
  - It abstains rather than guess.
- **RFQ matching.**
  - The parser is rule-based on the reference tables, so every parsed field points back to the words it came from.
  - Hard filters: an excluded origin, and required certificates (relaxed and flagged when fewer than 10 sellers qualify).
  - Six weighted scores: product, lane, origin, certification, capacity, responsiveness.
  - Every explanation sentence comes from a graph path and cites shipment IDs.
