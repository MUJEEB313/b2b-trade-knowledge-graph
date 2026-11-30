# Design note: B2B trade knowledge graph

**Today:** 68,100 nodes, 424,048 relationships, 49,673 shipments over 2 years (~70 a day), rebuilt from scratch in 56 s on one Neo4j 2026.10 Community instance. **Target:** 50 M nodes with daily loads, about 730 times larger. Shipments are 73 % of the nodes, so 50 M nodes means roughly 36 M shipments and ~50,000 new shipments a day.

## 1. Scaling to 50 M nodes with daily incremental loads

**Load only what changed.** A full rebuild stops being an option: at the measured rate (~1,240 fully connected shipments a second from one Python client) it would take about 8 hours. A daily batch of 50,000 shipments takes under a minute. The daily job:

1. **Stage and normalise** the day's files with the same code as notebook 01 (moved into `kg/` modules and run by a scheduler such as Airflow or Dagster).
2. **Resolve entities** for new registrations and new shipper/consignee names only (section 2).
3. **Upsert** with `UNWIND $batch MERGE` on natural keys (`shipment_id`, `bill_of_lading`, `company_id`), in batches of 5–10 k rows per transaction. Re-running a day does nothing, and an amended bill of lading updates its shipment instead of duplicating it.
4. **Refresh derived edges for the touched companies only.** `SUPPLIES`, `EXPORTS_HS` and `IMPORTS_HS` (counts, value, first/last date) are maintained per (seller, buyer) and (company, HS) pair from the day's delta, not recomputed globally.
5. **Run quality gates before publishing.** Check the share of rows with no HS code, unit-price outliers, unlinked parties (today 67 % of party mentions link to a platform company) and the row counts against the source. A failed gate holds the batch.

**Keep queries local.** At 50 M nodes the danger is supernodes. One `Country` node already has 10,001 incoming `DESTINATION` edges, and an `HSCode` averages 729 shipments; at full scale these become ~7 M and ~0.5 M. Today the RFQ matcher starts at an HS code and counts its raw shipments, which is fine at 1,275 shipments per code but not at 900,000. The fix is a **monthly lane aggregate**: `(Company)-[:EXPORTS {hs, month, shipments, qty, value}]->(Country)`, updated by the daily job. Ranking then reads a few hundred aggregate edges per HS code, and the 12-month and "as of the RFQ date" windows become filters on `month`. The same idea applies to the queries:

| Query | Today (warm) | At 50 M | Plan |
|---|---|---|---|
| 3a alternative suppliers | 21 ms | anchored on one buyer and one HS code | use the lane aggregate; stays interactive |
| 3b unengaged importers | 14 ms | scans importers of a category | read `IMPORTS_HS` edges plus a stored "has interacted" flag |
| 3c customer concentration | 160 ms | a global aggregation, ~2 min | compute nightly into a `top_buyer_share` property; the query becomes an index lookup |
| 3d similar companies | 9 ms | pairwise comparison too costly | nightly trade-profile vectors in a Neo4j vector index (or GDS kNN); top-5 lookup |

**Hardware and edition.** By record-size arithmetic, 50 M nodes and ~310 M relationships (today's 6.2 per node) with their properties come to roughly 25–40 GB of store. That fits on one server with a page cache close to the store size, so scale-up is enough at first. Enterprise (or Aura) adds read replicas for the app, online backup and role-based access. Raw shipments older than the scoring windows (24 months) can be archived out of the graph once their aggregates exist.

## 2. Keeping entity resolution correct as data arrives

Today's method: blocking on website, email, phone and name keys (blocking recall 1.0, 67,597 candidate pairs), a logistic-regression pair model, average-linkage clustering with cannot-link rules, and **P / R / F1 = 0.98 / 0.98 / 0.98** on `er_labels.csv`. Incrementally:

- **Block by index, not by pair scan.** Blocking keys are stored as indexed properties. A new record is compared only with the companies that share a key (tens, not millions), using the same pair model.
- **Three decision bands.** Above a high threshold with no cannot-link conflict: attach to the existing company. Below a low threshold: create a new company. In between: a human review queue. Review decisions become new labels, and the pair model is retrained and re-scored on a fixed hold-out before each release.
- **Stable IDs and reversible merges.** `Registration -[:REGISTRATION_OF]-> Company` keeps every original record, so a merge moves edges and never deletes data. A merged company keeps the surviving ID and records `MERGED_INTO` for the old one. A split creates a new ID and re-points only the registrations involved.
- **Weekly full re-cluster in a shadow database.** Incremental attachment can drift: a chain of individually good links can join two firms. Each week the full clustering runs offline, and its diff (merges and splits) is applied as events, with large clusters and sister-company patterns sent to review first.
- **Monitor.** Track precision on a weekly audited sample of automatic merges, the cluster-size distribution, the share of review-band pairs and the linked-party rate. The HS classifier gets the same treatment: 90 % of shipments declare an HS code, which supplies free labels for monthly retraining, and its abstain rate is tracked for drift.

## 3. What I would build next, and why

1. **The production pipeline (section 1).** Daily loads, lane aggregates and the ER review loop come first. Everything else depends on fresh, trusted data.
2. **A ranking learned from outcomes.** The hand-built score beats popularity on held-out RFQs (hit@10 0.87 vs 0.76), and the ablation shows *lane* (already shipping to the buyer's country) carries most of the signal while *responsiveness* adds almost nothing. A learning-to-rank model on responses, quotations and awards, judged by an online A/B test on "share of RFQs with a quotation within 48 h", is the next real gain.
3. **An optional LLM for request understanding only.** It would be used only when the rule parser leaves fields missing. Its output must match the same schema and reference tables, and the graph queries and template answers would stay unchanged, so it could not invent facts. Its cost per query would be logged.
4. **Image search (the bonus).** Product-photo embeddings in a vector index, linked to listings. It's useful, but it ranks below the three items above.

## 4. What I skipped, and why

| Skipped | Why |
|---|---|
| A generative LLM | Every sentence is a template filled from graph results, so nothing can be invented. It costs US$0 a query, runs in 20–320 ms and needs no API key to review. The cost is that wording the rules don't cover is missed; it covers all 500 RFQs and the 8 test queries. |
| Incremental loading and a scheduler | A full rebuild takes 56 s at this size; the notebooks are the runnable pipeline. |
| Clustering, security, backups | A single local Community instance is enough for a POC. |
| Incoterm-adjusted prices | CIF and FOB prices are compared side by side and the mix is flagged, not converted. Freight data would be needed to convert. |
| Winner-based evaluation | Only 4 RFQs record who won, so sellers that *responded* are the ground truth. This is a proxy for "good match", stated as such. |
| Calibrated risk thresholds | Concentration > 60 % (from the task) and "trader if ≥ 50 % foreign-origin goods or re-exports" are hand-set rules with evidence attached, not trained on outcomes. |
| Image search | Bonus; the time went into measured ER, HS mapping and ranking instead. |
