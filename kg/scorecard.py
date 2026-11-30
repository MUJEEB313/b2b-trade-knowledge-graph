"""Supplier scorecard: everything the graph knows about one company, across all of its registrations.

Shipments, listings and platform events hang off the resolved Company node (notebook 04), so a scorecard
for CMP-00260 automatically includes its second registration CMP-02827. Every number comes from one query
below; risk flags are rules on those numbers, each with the evidence that triggered it.
"""
from datetime import date

import pandas as pd

from kg.db import run

CONCENTRATION_LIMIT = 0.60     # same threshold as Task 3c: more than 60 % of export value to one buyer

FIND = """
OPTIONAL MATCH (:Registration {company_id: $key})-[:REGISTRATION_OF]->(a:Company)
OPTIONAL MATCH (b:Company {entity_id: $key})
WITH coalesce(a, b) AS c
RETURN c.entity_id AS entity_id
"""
SEARCH = """
MATCH (c:Company) WHERE toLower(c.name) CONTAINS toLower($text)
RETURN c.entity_id AS entity_id, c.name AS name, c.country_iso AS country, c.on_platform AS on_platform,
       COUNT { (c)-[:SHIPPED]->() } AS shipments
ORDER BY c.on_platform DESC, shipments DESC LIMIT 20
"""
IDENTITY = """
MATCH (c:Company {entity_id: $id})
OPTIONAL MATCH (c)-[:LOCATED_IN]->(k:Country)
RETURN c.entity_id AS entity_id, c.name AS name, c.country_iso AS country, k.name AS country_name,
       c.type_class AS type, c.on_platform AS on_platform,
       [(c)-[:HOLDS]->(x:Certification) | x.name] AS certifications,
       [(g:Registration)-[:REGISTRATION_OF]->(c) | g {.company_id, .name, .company_type, .city,
                                                      registered_on: toString(g.registered_on),
                                                      .year_established, .employee_range, .website}] AS registrations
"""
EXPORTS = """
MATCH (c:Company {entity_id: $id})-[:SHIPPED]->(s:Shipment)
OPTIONAL MATCH (s)-[:ORIGIN]->(o:Country)
OPTIONAL MATCH (s)-[:DESTINATION]->(d:Country)
OPTIONAL MATCH (s)-[:OF_HS]->(h:HSCode)
OPTIONAL MATCH (s)-[:CONSIGNED_TO]->(b)
RETURN s.shipment_id AS shipment_id, toString(s.date) AS date, coalesce(s.value_usd, 0.0) AS value_usd,
       o.iso2 AS origin, d.iso2 AS destination, h.code AS hs6, h.description AS hs_description,
       coalesce(b.entity_id, b.party_id) AS buyer_id, b.name AS buyer, b.on_platform AS buyer_on_platform,
       b.country_iso AS buyer_country
"""
IMPORTS = """
MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)-[:CONSIGNED_TO]->(c:Company {entity_id: $id})
OPTIONAL MATCH (s)-[:OF_HS]->(h:HSCode)
OPTIONAL MATCH (s)-[:ORIGIN]->(o:Country)
RETURN s.shipment_id AS shipment_id, toString(s.date) AS date, coalesce(s.value_usd, 0.0) AS value_usd,
       h.code AS hs6, o.iso2 AS origin, seller.entity_id AS seller_id, seller.name AS seller
"""
LISTINGS = """
MATCH (c:Company {entity_id: $id})-[:LISTS]->(p:Product)
OPTIONAL MATCH (p)-[:CLASSIFIED_AS]->(h:HSCode)
RETURN p.product_id AS product_id, p.title AS title, h.code AS hs6, p.unit_price_min AS price_min,
       p.unit_price_max AS price_max, p.unit AS unit, toString(p.listed_on) AS listed_on
ORDER BY p.listed_on DESC
"""
PLATFORM = """
MATCH (c:Company {entity_id: $id})
CALL (c) { OPTIONAL MATCH (:Company)-[i:INTERACTED]->(c)
           RETURN sum(coalesce(i.chat_requests, 0)) AS chat_requests_received,
                  sum(coalesce(i.profile_views, 0)) AS profile_views_received,
                  sum(coalesce(i.product_views, 0)) AS product_views_received }
CALL (c) { OPTIONAL MATCH (c)-[o:INTERACTED]->(:Company)
           RETURN sum(coalesce(o.chats_accepted, 0)) AS chats_accepted,
                  sum(coalesce(o.chats_rejected, 0)) AS chats_rejected,
                  sum(coalesce(o.quotations_sent, 0)) AS quotations_sent }
RETURN chat_requests_received, chats_accepted, chats_rejected, quotations_sent,
       profile_views_received, product_views_received,
       COUNT { (c)-[:RESPONDED_TO]->(:RFQ) } AS rfqs_answered,
       [(c)-[r:RESPONDED_TO]->(q:RFQ) | q.rfq_id][..5] AS rfq_examples,
       COUNT { (c)-[:POSTED]->(:RFQ) } AS rfqs_posted
"""
DATA_END = "MATCH (s:Shipment) RETURN toString(max(s.date)) AS d"


def resolve(key):
    """CMP-xxxxx (any registration), ENT-/EXT- entity ID -> entity_id, or None."""
    return run(FIND, key=key.strip())[0]["entity_id"]


def find_by_name(text):
    return pd.DataFrame(run(SEARCH, text=text.strip()))


def _share_table(df, by, label):
    total = df.value_usd.sum()
    g = df.groupby(by, dropna=False)
    out = pd.DataFrame({"shipments": g.size(), "value_usd": g.value_usd.sum()}).reset_index()
    out["share_of_value"] = out.value_usd / total if total else 0.0
    return out.sort_values("value_usd", ascending=False).rename(columns={by if isinstance(by, str) else by[0]: label})


def risk_flags(card):
    """Rules on the scorecard's numbers. Each flag: {flag, level, finding, evidence}."""
    flags = []
    ex, buyers, ident = card["exports"], card["buyers"], card["identity"]

    # 1. customer concentration (required)
    if not buyers.empty and card["export_value"] > 0:
        top = buyers.iloc[0]
        share = top.share_of_value
        flags.append({
            "flag": "Customer concentration",
            "level": "HIGH" if share > CONCENTRATION_LIMIT else ("MEDIUM" if share > 0.4 else "OK"),
            "finding": f"{share:.0%} of export value (US${top.value_usd:,.0f} of US${card['export_value']:,.0f}) "
                       f"went to one buyer, {top.buyer}." + (" Above the 60 % limit." if share > CONCENTRATION_LIMIT else ""),
            "evidence": ", ".join(ex[ex.buyer_id == top.buyer_id].shipment_id.head(3)),
        })
    else:
        flags.append({"flag": "Customer concentration", "level": "UNKNOWN",
                      "finding": "No export shipments with a declared value.", "evidence": ""})

    # 2. trading vs manufacturing (required): what it says it is vs what its shipments show
    declared = sorted({r["company_type"] for r in ident["registrations"] if r.get("company_type")})
    home = ident["country"]
    if not ex.empty:
        foreign = ex[ex.origin.notna() & (ex.origin != home)]
        foreign_share = len(foreign) / ex.origin.notna().sum() if ex.origin.notna().any() else 0.0
        resold = sorted(set(ex.hs6.dropna()) & set(card["imports"].hs6.dropna())) if not card["imports"].empty else []
        behaves_trader = foreign_share >= 0.5 or bool(resold)
        signals = [f"{foreign_share:.0%} of its export shipments carry goods produced outside {ident['country_name']}"]
        if not foreign.empty:
            names = card["country_names"]
            signals.append("origins: " + ", ".join(names.get(c, c) for c in foreign.origin.value_counts().index[:4]))
        if resold:
            signals.append(f"it also imports HS {', '.join(resold)}, which it exports (re-export)")
        says_maker = ident["type"] == "MANUFACTURER"
        if says_maker and behaves_trader:
            level, verdict = "HIGH", "Registered as a manufacturer but trades like a re-seller"
        elif behaves_trader:
            level, verdict = "INFO", "Trader: sells goods made by others"
        elif says_maker:
            level, verdict = "OK", "Manufacturer: its shipments are goods of its own country"
        else:
            level, verdict = "INFO", f"Registered as {(ident['type'] or 'unknown').lower()}; goods are of its own country"
        flags.append({"flag": "Trading vs manufacturing", "level": level,
                      "finding": f"{verdict}. Declared: {', '.join(declared) or 'not stated'}. " + "; ".join(signals) + ".",
                      "evidence": ", ".join(foreign.shipment_id.head(3)) if not foreign.empty else ", ".join(ex.shipment_id.head(2))})
    else:
        flags.append({"flag": "Trading vs manufacturing", "level": "UNKNOWN",
                      "finding": f"No export shipments to check against. Declared: {', '.join(declared) or 'not stated'}.",
                      "evidence": ""})

    # 3. registrations that disagree about what the company is
    if len(declared) > 1:
        flags.append({"flag": "Inconsistent registrations", "level": "MEDIUM",
                      "finding": f"{len(ident['registrations'])} registrations declare different types: {', '.join(declared)}.",
                      "evidence": ", ".join(r["company_id"] for r in ident["registrations"])})

    # 4. activity: no shipment in the 6 months before the end of the data
    if not ex.empty:
        last = date.fromisoformat(ex.date.max())
        gap = (date.fromisoformat(card["data_end"]) - last).days
        if gap > 182:
            flags.append({"flag": "Dormant exporter", "level": "MEDIUM",
                          "finding": f"Last export shipment on {last}, {gap} days before the latest shipment in the data.",
                          "evidence": ex.sort_values("date").shipment_id.iloc[-1]})

    # 5. responsiveness on the platform
    p = card["platform"]
    if p["chat_requests_received"] >= 3 and p["chats_accepted"] / p["chat_requests_received"] < 0.3:
        flags.append({"flag": "Low responsiveness", "level": "MEDIUM",
                      "finding": f"Accepted {p['chats_accepted']} of {p['chat_requests_received']} chat requests.",
                      "evidence": "INTERACTED events"})
    return flags


def scorecard(key):
    """CMP-/ENT-/EXT- ID -> scorecard dict, or None if the company isn't in the graph."""
    entity = resolve(key)
    if not entity:
        return None
    ident = run(IDENTITY, id=entity)[0]
    exports = pd.DataFrame(run(EXPORTS, id=entity))
    imports = pd.DataFrame(run(IMPORTS, id=entity))
    empty_ex = pd.DataFrame(columns=["shipment_id", "date", "value_usd", "origin", "destination", "hs6",
                                     "hs_description", "buyer_id", "buyer", "buyer_on_platform", "buyer_country"])
    exports = exports if not exports.empty else empty_ex
    imports = imports if not imports.empty else pd.DataFrame(columns=["shipment_id", "date", "value_usd", "hs6",
                                                                      "origin", "seller_id", "seller"])
    names = {r["iso2"]: r["name"] for r in run("MATCH (c:Country) RETURN c.iso2 AS iso2, c.name AS name")}
    card = {"identity": ident, "exports": exports, "imports": imports,
            "export_value": float(exports.value_usd.sum()), "import_value": float(imports.value_usd.sum()),
            "listings": pd.DataFrame(run(LISTINGS, id=entity)), "platform": run(PLATFORM, id=entity)[0],
            "data_end": run(DATA_END)[0]["d"], "country_names": names}
    if not exports.empty:
        q = pd.to_datetime(exports.date).dt.to_period("Q").astype(str)
        card["history"] = (exports.assign(quarter=q).groupby("quarter")
                           .agg(shipments=("shipment_id", "size"), value_usd=("value_usd", "sum")).reset_index())
        card["buyers"] = _share_table(exports, ["buyer_id", "buyer", "buyer_country", "buyer_on_platform"], "buyer_id")
        card["destinations"] = _share_table(exports, "destination", "destination")
        card["destinations"].insert(1, "country", card["destinations"].destination.map(names))
        card["origins"] = _share_table(exports, "origin", "origin")
        card["origins"].insert(1, "country", card["origins"].origin.map(names))
        hs = _share_table(exports, ["hs6", "hs_description"], "hs6")
        card["products_shipped"] = hs
    else:
        for k in ("history", "buyers", "destinations", "origins", "products_shipped"):
            card[k] = pd.DataFrame()
    if not imports.empty:
        card["suppliers"] = _share_table(imports, ["seller_id", "seller"], "seller_id")
    else:
        card["suppliers"] = pd.DataFrame()
    card["flags"] = risk_flags(card)
    return card
