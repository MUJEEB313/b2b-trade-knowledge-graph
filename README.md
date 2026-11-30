# B2B Trade Knowledge Graph

A knowledge graph of companies, products, HS codes, shipments, buyer requests (RFQs) and platform interactions, built in Neo4j from the candidate pack. It is used for business queries and for ranking sellers against an RFQ, with explanations that come from paths in the graph.

The work is in six notebooks, run in order. Each one reads the previous one's output and writes its results to `eval/` and `docs/`.

| # | Notebook | Task | Result |
|---|---|---|---|
| 01 | [Data cleaning](notebooks/01_data_cleaning.ipynb) | 2 | Names, addresses, units, dates and countries normalised; placeholder parties ("TO THE ORDER OF …") removed |
| 02 | [Entity resolution](notebooks/02_entity_resolution.ipynb) | 2 | 5,020 registrations → 4,115 companies. **Precision 0.98, recall 0.98, F1 0.98** on `er_labels.csv` (5-fold CV, scored on final clusters) |
| 03 | [HS mapping](notebooks/03_hs_mapping.ipynb) | 2 | **100 / 100** on `product_hs_labels.csv`; 0.90 on shipment descriptions the model never saw; abstains below confidence 0.5 |
| 04 | [Ontology and load](notebooks/04_ontology_and_load.ipynb) | 1, 2 | 11 node labels, 20 relationship types, 68,100 nodes, ~474,000 relationships, loaded in ~56 s |
| 05 | [Business queries](notebooks/05_business_queries.ipynb) | 3 | Four Cypher queries with outputs, timings and assumptions: [docs/task3_queries.md](docs/task3_queries.md) |
| 06 | [RFQ matching](notebooks/06_rfq_matching.ipynb) | 4 | Top-10 sellers per RFQ with explanations: [docs/task4_rfq_matching.md](docs/task4_rfq_matching.md) |

Task 5 (Streamlit sourcing assistant in `app/`), the design note and the demo video are in progress.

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
| Graph-based ranking, hand-set weights | 0.83 | 0.50 | 0.39 |
| Graph-based ranking, tuned weights | **0.87** | **0.58** | **0.40** |

The ablation and the full metrics are in `eval/task4/`.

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

## Repository layout

| Path | Contents |
|---|---|
| `data/raw/` | Candidate pack, unchanged |
| `data/clean/` | Intermediate tables written by notebooks 01–03 (not committed; rebuilt by running them) |
| `ref/` | Hand-built reference tables: country and port spellings, units, certification patterns, city aliases, HS look-alike rules |
| `notebooks/` | The pipeline, with an explanation under every code cell |
| `kg/` | Reusable modules: `db.py` (Neo4j connection), `hs.py` (HS classifier), `rfq.py` (RFQ parser), `matcher.py` (seller ranking) |
| `queries/` | The Task 3 Cypher queries as standalone files |
| `models/` | Trained HS classifier (`hs_classifier.joblib`, written by notebook 03) |
| `eval/` | Metrics and query / RFQ outputs as JSON and CSV |
| `docs/` | Schema diagram, Task 3 and Task 4 reports, plain-language explainer PDF |
| `practice/` | Small loader for raw sample data, used to learn Cypher before the real pipeline |
| `tools/` | Scripts that generate notebooks 05–06 and the explainer PDF (the PDF needs `reportlab`) |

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
