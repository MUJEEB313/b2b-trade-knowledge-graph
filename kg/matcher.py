"""RFQ -> top sellers. Cypher gathers each candidate's evidence from the graph; Python scores and explains it.

Only facts dated before the RFQ (`as_of`) are used, so a ranking can be evaluated on past RFQs without
peeking at the future. Every sentence of an explanation is built from one evidence field, i.e. one graph path.
"""
import math
import re
from functools import lru_cache
from datetime import date

from kg.db import run

# Chosen in notebook 06 by a small grid search on RFQs up to 2026-06-10, checked on the later ones (held out).
# Normalised so a score is between 0 and 1. The first, hand-set weights were 0.35/0.20/0.10/0.15/0.05/0.15.
_RAW = {"product": 0.35, "lane": 0.50, "origin": 0.10, "certification": 0.15, "capacity": 0.05, "responsiveness": 0.05}
WEIGHTS = {name: w / sum(_RAW.values()) for name, w in _RAW.items()}

EVIDENCE = """
MATCH (hs:HSCode {code: $hs})
WITH hs, date($as_of) AS as_of, date($as_of) - duration('P12M') AS since
// candidates: companies that shipped this HS code before the RFQ, or list a product classified as it
CALL (hs, as_of) {
  MATCH (c:Company)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(hs) WHERE s.date < as_of RETURN c
  UNION
  MATCH (c:Company)-[:LISTS]->(:Product)-[:CLASSIFIED_AS]->(hs) RETURN c
}
WITH hs, as_of, since, c
WHERE (c.on_platform OR $include_off_platform) AND NOT c.entity_id IN $exclude
// shipments of this HS code before the RFQ; goods of an excluded origin are not evidence
CALL (c, hs, as_of, since) {
  OPTIONAL MATCH (c)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(hs)
  WHERE s.date < as_of
  OPTIONAL MATCH (s)-[:ORIGIN]->(o:Country)
  OPTIONAL MATCH (s)-[:DESTINATION]->(d:Country)
  OPTIONAL MATCH (s)-[:DISCHARGED_AT]->(p:Port)
  WITH s, o, d, p, s IS NOT NULL AND o.iso2 IN $excluded AS bad
  ORDER BY s.date DESC, s.shipment_id          // fixed order: receipts are the most recent shipments
  RETURN count(CASE WHEN NOT bad THEN s END) AS n_all,
         count(CASE WHEN NOT bad AND s.date >= since THEN s END) AS n_12m,
         count(CASE WHEN NOT bad AND s.date >= since AND d.iso2 = $dest THEN s END) AS n_dest_12m,
         count(CASE WHEN NOT bad AND d.iso2 = $dest THEN s END) AS n_dest_all,
         count(CASE WHEN NOT bad AND s.date >= since AND p.name = $port THEN s END) AS n_port_12m,
         count(CASE WHEN NOT bad AND o.iso2 IN $preferred THEN s END) AS n_preferred,
         count(CASE WHEN bad THEN s END) AS n_excluded,
         [x IN collect(DISTINCT CASE WHEN NOT bad THEN o.iso2 END) WHERE x IS NOT NULL] AS origins,
         sum(CASE WHEN NOT bad AND s.date >= since AND s.unit = $unit THEN s.quantity ELSE 0 END) AS qty_12m,
         toString(max(CASE WHEN NOT bad THEN s.date END)) AS last_shipment,
         [x IN collect(CASE WHEN NOT bad AND d.iso2 = $dest THEN s.shipment_id END) WHERE x IS NOT NULL][..3] AS lane_shipments
}
// platform listings of this HS code
CALL (c, hs, as_of) {
  OPTIONAL MATCH (c)-[:LISTS]->(pr:Product)-[:CLASSIFIED_AS]->(hs)
  WHERE pr.listed_on < as_of
  OPTIONAL MATCH (pr)-[:ORIGIN]->(po:Country)
  WITH pr, po ORDER BY pr.listed_on DESC
  RETURN [x IN collect(CASE WHEN pr IS NOT NULL THEN {id: pr.product_id, title: pr.title, origin: po.iso2,
          price_min: pr.unit_price_min, price_max: pr.unit_price_max, unit: pr.unit} END) WHERE x IS NOT NULL] AS listings
}
// responsiveness on the platform: RFQs answered before this one, share of chat requests accepted
CALL (c) {
  OPTIONAL MATCH (:Company)-[i:INTERACTED]->(c)
  RETURN sum(coalesce(i.chat_requests, 0)) AS chats_in
}
CALL (c) {
  OPTIONAL MATCH (c)-[o:INTERACTED]->(:Company)
  RETURN sum(coalesce(o.chats_accepted, 0)) AS chats_accepted
}
RETURN c.entity_id AS entity_id, c.name AS name, c.country_iso AS country, c.type_class AS type, c.on_platform AS on_platform,
       [(c)-[:HOLDS]->(k:Certification) | k.name] AS certifications,
       [(g:Registration)-[:REGISTRATION_OF]->(c) | g.company_id] AS company_ids,
       n_all, n_12m, n_dest_12m, n_dest_all, n_port_12m, n_preferred, n_excluded, origins, qty_12m, last_shipment,
       lane_shipments, listings,
       COUNT { (c)-[r:RESPONDED_TO]->(:RFQ) WHERE r.time < datetime($as_of + 'T00:00:00') } AS rfqs_answered,
       chats_in, chats_accepted,
       COUNT { (c)-[:SHIPPED]->(:Shipment)-[:CONSIGNED_TO]->(b:Company) WHERE b.entity_id IN $exclude } AS shipments_to_buyer
"""


def _log_scale(n, full):
    """0 for 0, 1 at `full` or more, logarithmic in between (the 20th shipment adds less than the 2nd)."""
    return min(1.0, math.log1p(n) / math.log1p(full))


def score(e, item, rfq):
    """Evidence dict -> component scores in [0, 1]."""
    preferred = rfq["preferred_origins"]
    listing_origins = {l["origin"] for l in e["listings"] if l["origin"]}
    if preferred:
        if e["n_all"]:
            origin = e["n_preferred"] / e["n_all"]
        else:   # no shipments yet: use listing origin, else the seller's own country for a manufacturer
            origin = float(bool(listing_origins & set(preferred)) or (e["type"] == "MANUFACTURER" and e["country"] in preferred))
    else:
        origin = 0.0
    required = rfq["certifications"]
    need = item.get("quantity_canonical")
    capacity = min(1.0, e["qty_12m"] / need) if need and item.get("canonical_unit") else 0.0
    accept_rate = e["chats_accepted"] / e["chats_in"] if e["chats_in"] else 0.0
    return {
        "product": 0.75 * _log_scale(e["n_12m"], 24) + 0.25 * bool(e["listings"]),
        "lane": _log_scale(e["n_dest_12m"], 12),
        "origin": origin,
        "certification": len(set(required) & set(e["certifications"])) / len(required) if required else 0.0,
        "capacity": capacity,
        "responsiveness": 0.5 * min(1.0, accept_rate) + 0.5 * _log_scale(e["rfqs_answered"], 8),
    }


def _words(text):
    return set(re.findall(r"[a-z0-9]+", str(text).lower()))


def best_listing(listings, product):
    """The listing whose title shares the most words with the requested product."""
    want = _words(product)
    return max(listings, key=lambda l: len(want & _words(l["title"]))) if listings else None


def _times(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def explain(e, item, rfq, names):
    """One short sentence per piece of evidence, each read off a graph path."""
    hs, dest = item["hs6"], names.get(rfq["destination_country"], rfq["destination_country"])
    port = (rfq.get("destination") or {}).get("port")
    parts = []
    if e["n_dest_12m"]:
        s = f"Exported HS {hs} to {dest} {_times(e['n_dest_12m'], 'time')} in the last 12 months"
        parts.append(s + (f", {e['n_port_12m']} of them to {port}" if e["n_port_12m"] else ""))
    elif e["n_12m"]:
        parts.append(f"Exported HS {hs} {_times(e['n_12m'], 'time')} in the last 12 months" + (f" (not yet to {dest})" if dest else ""))
    elif e["n_all"]:
        parts.append(f"Exported HS {hs} {_times(e['n_all'], 'time')} before, last on {e['last_shipment']}")
    if e["listings"]:
        l = best_listing(e["listings"], item["product"])
        price = (f" at US${l['price_min']:,.2f}–{l['price_max']:,.2f}/{l['unit']}"
                 if l.get("price_min") is not None and l.get("price_max") is not None and l.get("unit") else "")
        parts.append(f"Lists “{l['title']}”{price}")
    preferred = [names.get(c, c) for c in rfq["preferred_origins"] if c in e["origins"]]
    if preferred and e["n_all"]:
        parts.append(f"{e['n_preferred'] / e['n_all']:.0%} of its shipments are of {' / '.join(preferred)} origin (preferred)")
    if e["n_excluded"]:
        excluded = ", ".join(names.get(c, c) for c in rfq["excluded_origins"])
        parts.append(f"{_times(e['n_excluded'], 'shipment')} of {excluded} origin not counted (excluded)")
    held = [c for c in rfq["certifications"] if c in e["certifications"]]
    missing = [c for c in rfq["certifications"] if c not in e["certifications"]]
    if held:
        parts.append("Holds " + " and ".join(held))
    if missing:
        parts.append("Does not hold " + " and ".join(missing) + " (requirement relaxed)")
    if e["qty_12m"] and item.get("canonical_unit"):
        unit = item["canonical_unit"]
        qty = f"{e['qty_12m'] / 1000:,.0f} MT" if unit == "KG" and e["qty_12m"] >= 10000 else f"{e['qty_12m']:,.0f} {unit}"
        parts.append(f"Shipped {qty} of it in the last 12 months")
    if e["shipments_to_buyer"]:
        parts.append(f"Already supplied this buyer ({_times(e['shipments_to_buyer'], 'shipment')})")
    if e["rfqs_answered"] or e["chats_in"]:
        bits = []
        if e["rfqs_answered"]:
            bits.append(f"answered {_times(e['rfqs_answered'], 'earlier RFQ')}")
        if e["chats_in"]:
            bits.append(f"accepted {e['chats_accepted']} of {_times(e['chats_in'], 'chat request')}")
        parts.append("On the platform: " + ", ".join(bits))
    return ". ".join(parts) + "."


@lru_cache(maxsize=1)
def country_names():
    return {r["iso2"]: r["name"] for r in run("MATCH (c:Country) RETURN c.iso2 AS iso2, c.name AS name")}


def gather(item, rfq, buyer_entity=None, as_of=None, include_off_platform=False):
    """Run the evidence query and apply the hard filters. Returns the candidate evidence dicts."""
    as_of = as_of or date.today().isoformat()
    evidence = run(EVIDENCE, hs=item["hs6"], as_of=as_of, dest=rfq["destination_country"],
                   port=(rfq.get("destination") or {}).get("port"), unit=item.get("canonical_unit"),
                   preferred=rfq["preferred_origins"], excluded=rfq["excluded_origins"],
                   exclude=[buyer_entity] if buyer_entity else [], include_off_platform=include_off_platform)
    excluded = set(rfq["excluded_origins"])
    candidates = []
    for e in evidence:
        # evidence left after removing excluded-origin goods: a shipment, or a listing not of an excluded origin.
        # A listing that states no origin is taken to be of the seller's own country (in this data no stated
        # listing origin differs from the seller's country: 0 of 885).
        e["listings"] = [l for l in e["listings"] if (l["origin"] or e["country"]) not in excluded]
        if e["n_all"] > 0 or e["listings"]:
            candidates.append(e)
    return candidates


def rank(candidates, item, rfq, k=10, weights=WEIGHTS, explain_top=True):
    """Score, sort, explain. Returns (ranked list of at most k, notes about relaxed requirements)."""
    notes = []
    required = set(rfq["certifications"])
    if required:
        certified = sum(required <= set(e["certifications"]) for e in candidates)
        if k and certified < k:
            notes.append(f"Only {certified} sellers hold all required certifications ({', '.join(sorted(required))}); "
                         f"the list is completed with sellers that don't, marked as such.")
    ranked = []
    for e in candidates:
        parts = score(e, item, rfq)
        total = sum(weights[name] * value for name, value in parts.items())
        ranked.append({**e, "score": round(total, 4), "meets_requirements": required <= set(e["certifications"]),
                       "components": {n: round(v, 3) for n, v in parts.items()}})
    # sellers meeting every hard requirement first, then by score; the ID breaks ties so the order is reproducible
    ranked.sort(key=lambda r: (not r["meets_requirements"], -r["score"], r["entity_id"]))
    ranked = ranked[:k] if k else ranked
    if explain_top:
        names = country_names()
        for r in ranked:
            r["explanation"] = explain(r, item, rfq, names)
    if not ranked:
        notes.append("No seller has shipped or listed this product (outside the excluded origins).")
    return ranked, notes


def match_item(item, rfq, buyer_entity=None, as_of=None, k=10, include_off_platform=False, weights=WEIGHTS):
    """Rank sellers for one RFQ item. Returns (ranked list, notes)."""
    return rank(gather(item, rfq, buyer_entity, as_of, include_off_platform), item, rfq, k, weights)


def match_rfq(parsed, buyer_entity=None, as_of=None, k=10, **kwargs):
    """All items of a parsed RFQ -> [{item, sellers, notes}]."""
    results = []
    for item in parsed["items"]:
        if not item.get("hs6"):
            results.append({"item": item, "sellers": [], "notes": ["Product could not be classified; please correct the HS code."]})
            continue
        sellers, notes = match_item(item, parsed, buyer_entity, as_of, k, **kwargs)
        results.append({"item": item, "sellers": sellers, "notes": notes})
    return results
