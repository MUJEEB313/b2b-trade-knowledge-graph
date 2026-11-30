"""Practice loader: HS codes + a sample of RAW shipments, to learn loading and Cypher.

Not the real pipeline - no normalisation or entity resolution, so the same company
shows up under several names. Run from the repo root:

    python -m practice.load_sample            # 2,000 shipments
    python -m practice.load_sample 10000      # more
    python -m practice.load_sample --reset    # wipe the database first
"""
import sys
import time

import pandas as pd

from kg.db import ROOT, run

RAW = ROOT / "data" / "raw"
BATCH = 1000

# 1. Constraints first: they make MERGE an index lookup instead of a full scan,
#    and stop duplicates from being created.
CONSTRAINTS = [
    "CREATE CONSTRAINT shipment_id IF NOT EXISTS FOR (x:Shipment) REQUIRE x.id IS UNIQUE",
    "CREATE CONSTRAINT company_name IF NOT EXISTS FOR (c:Company) REQUIRE c.name IS UNIQUE",
    "CREATE CONSTRAINT hs_code IF NOT EXISTS FOR (h:HSCode) REQUIRE h.code IS UNIQUE",
    "CREATE CONSTRAINT category_name IF NOT EXISTS FOR (c:Category) REQUIRE c.name IS UNIQUE",
    "CREATE CONSTRAINT country_name IF NOT EXISTS FOR (c:Country) REQUIRE c.name IS UNIQUE",
]

# 2. Reference data: one row per HS code.
LOAD_HS = """
UNWIND $rows AS r
MERGE (h:HSCode {code: r.hs_code})
  SET h.description = r.description, h.typical_unit = r.typical_unit
MERGE (c:Category {name: r.category})
MERGE (h)-[:IN_CATEGORY]->(c)
"""

# 3. Shipments: one row -> a Shipment node linked to its parties, countries and HS code.
LOAD_SHIPMENTS = """
UNWIND $rows AS r
MERGE (x:Shipment {id: r.shipment_id})
  SET x.date = date(r.shipment_date),
      x.bill_of_lading = r.bill_of_lading,
      x.description = r.goods_description,
      x.quantity = toFloat(r.quantity),
      x.unit = r.quantity_unit,
      x.value_usd = toFloat(r.value_usd),
      x.incoterm = r.incoterm
MERGE (s:Company {name: r.shipper})
MERGE (b:Company {name: r.consignee})
MERGE (o:Country {name: r.origin_country})
MERGE (d:Country {name: r.destination_country})
MERGE (s)-[:SHIPPED]->(x)
MERGE (x)-[:CONSIGNED_TO]->(b)
MERGE (x)-[:ORIGIN]->(o)
MERGE (x)-[:DESTINATION]->(d)
WITH x, r WHERE r.hs6 <> ''
MATCH (h:HSCode {code: r.hs6})
MERGE (x)-[:OF_HS]->(h)
"""


def load(query, rows, label):
    """Send rows to Neo4j in batches: one round-trip per BATCH rows, not per row."""
    start = time.perf_counter()
    for i in range(0, len(rows), BATCH):
        run(query, rows=rows[i:i + BATCH])
    print(f"{label:<10} {len(rows):>6} rows  {time.perf_counter() - start:5.1f}s")


def hs6(code):
    """Minimal HS clean-up: digits only, restore a dropped leading zero, cut to 6."""
    digits = "".join(ch for ch in code if ch.isdigit())
    if len(digits) == 5:
        digits = "0" + digits
    return digits[:6] if len(digits) >= 6 else ""


def main():
    args = sys.argv[1:]
    if "--reset" in args:
        run("MATCH (n) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 10000 ROWS")
        print("database wiped")
    n = int(next((a for a in args if a.isdigit()), 2000))

    for c in CONSTRAINTS:
        run(c)

    hs = pd.read_csv(RAW / "hs_codes.csv", dtype=str)
    load(LOAD_HS, hs.to_dict("records"), "HS codes")

    sh = pd.read_csv(RAW / "shipments.csv", dtype=str, nrows=n).fillna("")
    sh["shipper"] = sh.shipper_name.str.strip().str.upper()
    sh["consignee"] = sh.consignee_name.str.strip().str.upper()
    sh["hs6"] = sh.hs_code.map(hs6)
    load(LOAD_SHIPMENTS, sh.to_dict("records"), "Shipments")

    for row in run("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC"):
        print(f"  {row['label']:<10} {row['n']:>6}")
    for row in run("MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n ORDER BY n DESC"):
        print(f"  {row['rel']:<13} {row['n']:>6}")


if __name__ == "__main__":
    main()
