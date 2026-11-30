"""Price comparison for one HS code: shipment unit prices by origin and by supplier, next to listing prices.

Units are already normalised by notebook 01: every shipment has `unit_price_usd` per canonical unit (KG, PCS,
SQM, PAIRS, CT), and every listing has `unit_price_min/max` in the same units. Here we
  1. keep the HS code's main unit only (a price per KG can't be compared with a price per piece),
  2. narrow to the buyer's grade or size ('1121', 'ICUMSA 45') when enough shipments mention it,
  3. drop declared-value outliers (far outside the code's typical range), and say how many,
  4. summarise with medians and quartiles, which a few odd declarations can't move.
"""
import numpy as np
import pandas as pd

from kg.db import run

MIN_SPEC_ROWS = 5            # narrow to the grade only if at least this many shipments mention it

SHIPMENTS = """
MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(:HSCode {code: $hs})
WHERE s.unit_price_usd > 0
OPTIONAL MATCH (s)-[:ORIGIN]->(o:Country)
RETURN s.shipment_id AS shipment_id, toString(s.date) AS date, s.unit AS unit, s.unit_price_usd AS unit_price,
       s.quantity AS quantity, s.value_usd AS value_usd, s.incoterm AS incoterm,
       replace(toLower(s.description), ' ', '') AS desc_key, s.description AS description,
       o.iso2 AS origin, seller.entity_id AS seller_id, seller.name AS seller, seller.on_platform AS on_platform
"""
LISTINGS = """
MATCH (c:Company)-[:LISTS]->(p:Product)-[:CLASSIFIED_AS]->(:HSCode {code: $hs})
WHERE p.unit_price_min IS NOT NULL
OPTIONAL MATCH (p)-[:ORIGIN]->(o:Country)
RETURN p.product_id AS product_id, p.title AS title, p.unit AS unit, p.unit_price_min AS price_min,
       p.unit_price_max AS price_max, toString(p.listed_on) AS listed_on,
       replace(toLower(p.title + ' ' + coalesce(p.description, '')), ' ', '') AS desc_key,
       o.iso2 AS listed_origin, c.country_iso AS seller_country, c.entity_id AS seller_id, c.name AS seller
"""


def _spec_filter(df, specs):
    if not specs or df.empty:
        return df.assign(spec=False)
    hit = np.logical_and.reduce([df.desc_key.str.contains(t, regex=False) for t in specs])
    return df.assign(spec=hit)


def _outlier_bounds(prices):
    """Bounds in log space: 1.5 x the inter-quartile range beyond the quartiles (Tukey), on log prices."""
    logs = np.log(prices)
    q1, q3 = np.percentile(logs, [25, 75])
    spread = 1.5 * (q3 - q1)
    return float(np.exp(q1 - spread)), float(np.exp(q3 + spread))


def compare_prices(hs6, specs=(), spec_words=()):
    """-> {unit, by_origin, by_supplier, listings, notes, shipments_used}. All tables are DataFrames."""
    notes = []
    ships = pd.DataFrame(run(SHIPMENTS, hs=hs6))
    lists = pd.DataFrame(run(LISTINGS, hs=hs6))
    if ships.empty and lists.empty:
        return {"unit": None, "by_origin": pd.DataFrame(), "by_supplier": pd.DataFrame(), "listings": pd.DataFrame(),
                "notes": [f"No shipment or listing of HS {hs6} has a price."], "shipments_used": 0}

    # 1. one unit
    unit = (ships if not ships.empty else lists).unit.mode()[0]
    if not ships.empty:
        other = (ships.unit != unit).sum()
        if other:
            notes.append(f"{other} shipments declared in another unit than {unit} were left out (not comparable).")
        ships = ships[ships.unit == unit]
    if not lists.empty:
        lists = lists[lists.unit == unit]

    # 2. grade / size
    ships, lists = _spec_filter(ships, specs), _spec_filter(lists, specs)
    shown = " / ".join(spec_words)
    if specs:
        n_spec = int(ships.spec.sum()) if not ships.empty else 0
        if n_spec >= MIN_SPEC_ROWS:
            notes.append(f"Limited to the {n_spec} of {len(ships)} shipments whose description mentions {shown}, "
                         f"and to listings that mention it.")
            ships, lists = ships[ships.spec], lists[lists.spec] if not lists.empty else lists
        else:
            notes.append(f"Only {n_spec} shipments mention {shown}: prices are for all HS {hs6} shipments.")

    # 3. outliers
    if len(ships) >= 8:
        low, high = _outlier_bounds(ships.unit_price)
        out = ~ships.unit_price.between(low, high)
        if out.any():
            notes.append(f"{out.sum()} shipments with an implausible declared value (unit price outside "
                         f"US${low:,.2f}–{high:,.2f}/{unit}) were left out.")
        ships = ships[~out]
    if not ships.empty and ships.incoterm.nunique() > 1:
        mix = ", ".join(f"{k} {v:.0%}" for k, v in ships.incoterm.value_counts(normalize=True).head(3).items())
        notes.append(f"Shipment prices mix incoterms ({mix}); CIF/CFR prices include freight, FOB prices don't.")

    names = {r["iso2"]: r["name"] for r in run("MATCH (c:Country) RETURN c.iso2 AS iso2, c.name AS name")}

    # 4. tables
    by_origin = pd.DataFrame()
    by_supplier = pd.DataFrame()
    if not ships.empty:
        g = ships.groupby("origin")
        by_origin = pd.DataFrame({
            "shipments": g.size(),
            "sellers": g.seller_id.nunique(),
            "median": g.unit_price.median(),
            "p25": g.unit_price.quantile(0.25),
            "p75": g.unit_price.quantile(0.75),
            "last_shipment": g.date.max(),
            "example_shipments": g.shipment_id.apply(lambda s: ", ".join(sorted(s)[-2:])),
        })
        g = ships.groupby(["seller_id", "seller"])
        by_supplier = pd.DataFrame({
            "on_platform": g.on_platform.first(),
            "origins": g.origin.apply(lambda s: ", ".join(sorted(s.dropna().unique()))),
            "shipments": g.size(),
            "median": g.unit_price.median(),
            "min": g.unit_price.min(),
            "max": g.unit_price.max(),
            "last_shipment": g.date.max(),
        }).reset_index().sort_values(["shipments", "median"], ascending=[False, True])

    if not lists.empty:
        # a listing's origin: stated in the listing, else the seller's own country (marked)
        lists = lists.assign(origin=lists.listed_origin.fillna(lists.seller_country),
                             origin_from=np.where(lists.listed_origin.notna(), "listing", "seller country"),
                             mid=(lists.price_min + lists.price_max) / 2)
        g = lists.groupby("origin")
        listing_side = pd.DataFrame({"listings": g.size(), "listing_median": g.mid.median(),
                                     "listing_low": g.price_min.min(), "listing_high": g.price_max.max()})
        by_origin = by_origin.join(listing_side, how="outer") if not by_origin.empty else listing_side
        lists = lists.sort_values("mid")[["product_id", "seller_id", "seller", "title", "origin", "origin_from",
                                          "price_min", "price_max", "listed_on"]]
    if not by_origin.empty:
        by_origin = by_origin.reset_index().rename(columns={"index": "origin"})
        by_origin.insert(1, "country", by_origin.origin.map(names))
        sort = "median" if "median" in by_origin else "listing_median"
        by_origin = by_origin.sort_values(sort)
    for col in ("shipments", "sellers", "listings"):
        if col in by_origin:
            by_origin[col] = by_origin[col].fillna(0).astype(int)
    return {"unit": unit, "by_origin": by_origin, "by_supplier": by_supplier, "listings": lists,
            "notes": notes, "shipments_used": len(ships)}
