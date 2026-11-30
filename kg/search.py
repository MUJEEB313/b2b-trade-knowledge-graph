"""Natural-language supplier search without an LLM.

A buyer's sentence ("Brake pads manufacturer with IATF 16949, no China origin") is turned into a structured
request by rules on the reference tables (ref/*.csv) and the HS classifier from notebook 03 (kg/hs.py).
The request is then answered from the graph with the Task 4 ranking (kg/matcher.py). Nothing on screen is
generated text: every supplier, number and sentence is read off a graph query.

parse_query(text) -> request dict (same keys the matcher uses, plus `intent`, `requirements` and `understood`)
search(request)   -> ranked suppliers with explanations, receipts and notes on anything relaxed
"""
import re
from functools import lru_cache

import pandas as pd

from kg import matcher
from kg.db import ROOT, run
from kg.hs import classify
from kg.rfq import CONTAINERS, QTY, _quantity, references

PRICE_WORDS = r"\b(?:price|prices|pricing|priced|cost|costs|going rate|how much)\b"
SUPPLIER_WORDS = r"\b(?:who sells|who supplies|suppliers?|manufacturers?|exporters?|sellers?|vendors?|factory|factories)\b"
MAKER_WORDS = r"\b(?:manufacturers?|makers?|factory|factories|producers?|mills?)\b"
LEAD_INS = (r"^(?:who sells|who supplies|compare prices (?:for|of)|prices? (?:for|of)|find|search for|looking for|"
            r"i need|we need|need|show me|i want|we want)\s+")
PRODUCT_END = (r",|;|\?|\.\s|\b(?:suppliers?|manufacturers?|exporters?|sellers?|vendors?|makers?|with|from|for|to|that|"
               r"which|and what|across|by origin|needs?|certified|origin|no|not)\b")

# words just before / after a place that say what role the place plays in the request
EXCLUDED_BEFORE = r"(?:\bno|\bnot(?:\s+from)?|\bnon-?|\bexcluding|\bexclude|\bexcept|\bwithout|\bavoid)\s*(?:the\s+)?$"
EXCLUDED_AFTER = r"^\s*(?:origin\s+)?(?:not acceptable|not allowed|excluded)"
ORIGIN_BEFORE = r"\b(?:from|made in|produced in|sourced from|origin:?|origin is)\s+(?:the\s+)?$"
ORIGIN_AFTER = r"^\s*-?\s*origin\b"
LANE_BEFORE = (r"(?:\b(?:ship|ships|shipped|shipping|export|exports|exported|exporting|sell|sells|supply|supplies|supplying)"
               r"\s+(?:\w+\s+){0,2}(?:to|into|in)|\bexperience\s+(?:\w+\s+){0,2}(?:to|in|with))\s+(?:the\s+)?$")
DEST_BEFORE = r"\b(?:to|into|in|for|at|deliver(?:y|ed)?(?:\s+to)?)\s+(?:the\s+)?(?:port of\s+)?$"


@lru_cache(maxsize=1)
def place_index():
    """lower-case spelling -> (kind, port, iso2) for free text: countries, nationality words, ports, cities."""
    _, places, _ = references()
    index = {s: v for s, v in places.items() if len(s) > 2}       # 2-letter forms ('la', 'in') are ordinary words
    for row in pd.read_csv(ROOT / "ref" / "demonyms.csv").itertuples():
        index[row.spelling] = ("country", None, row.iso2)
    return index


def find_places(text):
    """Every known place in the text, longest spelling first, no overlaps -> [(start, end, kind, port, iso2)]."""
    low, taken, found = text.lower(), [], []
    for spelling in sorted(place_index(), key=len, reverse=True):
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(spelling)}(?![a-z0-9])", low):
            if not any(m.start() < e and s < m.end() for s, e in taken):
                taken.append((m.start(), m.end()))
                found.append((m.start(), m.end(), *place_index()[spelling]))
    return sorted(found)


def place_role(low, start, end, kind):
    """excluded / origin / lane (must already ship there) / destination, from the words around the place."""
    before, after = low[:start], low[end:]
    if re.search(EXCLUDED_BEFORE, before) or re.search(EXCLUDED_AFTER, after):
        return "excluded"
    if re.search(ORIGIN_AFTER, after) or re.search(ORIGIN_BEFORE, before):
        return "origin"
    if re.search(LANE_BEFORE, before):
        return "lane"
    if re.search(DEST_BEFORE, before):
        return "destination"
    if kind == "city":
        return None                    # a city name with no cue around it is more likely an ordinary word
    return "destination" if kind == "port" else "origin"     # 'Indian basmati rice', 'Vietnam pepper'


def spec_terms(text):
    """Grades and sizes that narrow a product, as written: 'ICUMSA 45', '600x600', '205/55R16', '1121'."""
    specs = []
    patterns = [r"\b[A-Z]{3,}\s?\d{1,3}\b",                              # ICUMSA 45
                r"\b\d+(?:\s?[x×/]\s?\d+)+[A-Za-z]*\d*\b",              # 600x600, 205/55R16
                r"\b\d{3,}\b"]                                          # 1121
    for pat in patterns:
        for m in re.finditer(pat, text):
            specs.append(m.group())
            text = text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]
    return specs


def product_phrase(text):
    """The product words: the start of the request, up to the first word that begins a condition."""
    t = re.sub(LEAD_INS, "", text.strip(), flags=re.I)
    t = re.split(PRODUCT_END, t, maxsplit=1, flags=re.I)[0]
    return t.strip(" .,-") or text.strip()


def parse_query(text):
    """Free-text request -> structured request. `understood` lists each value next to the words it came from."""
    names, _, cert_rules = references()
    low = text.lower()
    understood = []

    # quantities and certificates first, so their numbers ('2 x 40ft', 'ISO 9001') aren't taken as grades or sizes
    rest = text
    qty = None
    for pat in (CONTAINERS, QTY):
        if m := re.search(pat, rest, flags=re.I):
            qty = qty or _quantity(m)
            understood.append(("quantity", qty["quantity_text"], m.group()))
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
    certifications, cert_low = [], rest.lower()
    for name, pattern in cert_rules:
        if m := re.search(pattern, cert_low):
            certifications.append(name)
            end = m.end() + len(re.match(r"[\s:-]*\d*", cert_low[m.end():]).group())   # 'IATF' + ' 16949'
            understood.append(("certification", name, rest[m.start():end].strip()))
            cert_low = cert_low[:m.start()] + " " * (end - m.start()) + cert_low[end:]
            rest = rest[:m.start()] + " " * (end - m.start()) + rest[end:]

    # product -> HS code (classify the product words; fall back to the whole sentence)
    product = product_phrase(rest)
    hs = classify(product)
    if hs["hs6"] is None:
        whole = classify(text)
        if whole["hs6"]:
            hs = whole
    understood.append(("product", product, product))
    understood.append(("HS code", hs["hs6"] or "not classified", f"confidence {hs['confidence']:.2f}, {hs['method']}"))

    # places and their roles
    preferred, excluded, lane, destination = [], [], None, None
    for start, end, kind, port, iso in find_places(text):
        role = place_role(low, start, end, kind)
        words = text[start:end]
        if role == "excluded":
            excluded.append(iso)
        elif role == "origin":
            preferred.append(iso)
        elif role == "lane":
            lane = lane or iso
        elif role == "destination" and destination is None:
            destination = {"text": words, "kind": kind, "port": port, "country_iso": iso}
        if role:
            label = names.get(iso, iso) + (f" ({port})" if port else "")
            understood.append({"excluded": ("excluded origin", label, words), "origin": ("origin wanted", label, words),
                               "lane": ("must already ship to", label, words),
                               "destination": ("destination", label, words)}[role])
    dest_country = destination["country_iso"] if destination else lane

    spec_words = spec_terms(rest)
    specs = [re.sub(r"\s+", "", w.lower()) for w in spec_words]      # matched without case or spaces
    for w in spec_words:
        understood.append(("grade / size", w, w))
    must_be = "MANUFACTURER" if re.search(MAKER_WORDS, low) else None
    if must_be:
        understood.append(("seller type", "manufacturer", re.search(MAKER_WORDS, low).group()))
    intent = ["prices"] if re.search(PRICE_WORDS, low) else []
    if re.search(SUPPLIER_WORDS, low) or not intent:
        intent = ["suppliers"] + intent
    understood.append(("question type", " + ".join(intent), ""))

    item = {"product": product, **hs, **(qty or {"quantity": None})}
    return {
        "text": text, "intent": intent, "items": [item],
        "destination": destination, "destination_country": dest_country,
        "certifications": certifications,
        "preferred_origins": [c for c in dict.fromkeys(preferred) if c not in excluded],
        "excluded_origins": list(dict.fromkeys(excluded)),
        "require_lane": lane is not None, "must_be": must_be, "specs": specs, "spec_words": spec_words,
        "understood": understood,
    }


SPEC_EVIDENCE = """
UNWIND $ids AS id
MATCH (c:Company {entity_id: id})
RETURN id AS entity_id,
  [(c)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(:HSCode {code: $hs})
     WHERE all(t IN $specs WHERE replace(toLower(s.description), ' ', '') CONTAINS t) | s.shipment_id] AS spec_shipments,
  [(c)-[:LISTS]->(p:Product)-[:CLASSIFIED_AS]->(:HSCode {code: $hs})
     WHERE all(t IN $specs WHERE replace(toLower(p.title + ' ' + coalesce(p.description, '')), ' ', '') CONTAINS t)
     | p.product_id] AS spec_listings
"""


def requirements_met(r, request):
    """Which of the buyer's hard requirements this seller meets (only the ones the buyer asked for)."""
    met = {}
    if request["certifications"]:
        met["certifications"] = set(request["certifications"]) <= set(r["certifications"])
    if request["preferred_origins"]:
        met["origin"] = r["components"]["origin"] > 0
    if request["require_lane"]:
        met["ships to destination"] = r["n_dest_all"] > 0
    if request["must_be"]:
        met["manufacturer"] = r["type"] == request["must_be"]
    if request["specs"]:
        met["grade / size"] = bool(r["spec_shipments"] or r["spec_listings"])
    return met


def matching_products(r, product, n=2):
    """The seller's listings of this HS code, closest title to the request first."""
    want = matcher._words(product)
    listings = sorted(r["listings"], key=lambda l: -len(want & matcher._words(l["title"])))
    return listings[:n]


def _sentence_extras(r, request, names):
    bits = []
    if request["specs"] and (r["spec_shipments"] or r["spec_listings"]):
        shown = " / ".join(request["spec_words"])
        for key, word in (("spec_shipments", "shipment"), ("spec_listings", "listing")):
            n = len(r[key])
            if n:
                bits.append(f"{matcher._times(n, word)} {'mentions' if n == 1 else 'mention'} {shown}")
    if request["must_be"]:
        bits.append("Registered as a manufacturer" if r["type"] == "MANUFACTURER"
                    else f"Registered as {(r['type'] or 'unknown').lower()}, not a manufacturer (requirement relaxed)")
    if request["require_lane"] and not r["n_dest_all"]:
        dest = names.get(request["destination_country"], request["destination_country"])
        bits.append(f"No recorded shipment to {dest} yet (requirement relaxed)")
    if request["preferred_origins"] and r["components"]["origin"] == 0:
        wanted = " / ".join(names.get(c, c) for c in request["preferred_origins"])
        bits.append(f"No shipment or listing of {wanted} origin (requirement relaxed)")
    return bits


def _rank_for_hs(request, item, k, as_of):
    candidates = matcher.gather(item, request, as_of=as_of)
    if not candidates:
        return []
    ranked, _ = matcher.rank(candidates, item, request, k=None, explain_top=False)
    specs = {r["entity_id"]: r for r in run(SPEC_EVIDENCE, ids=[r["entity_id"] for r in ranked], hs=item["hs6"],
                                             specs=request["specs"] or [""])}
    for r in ranked:
        s = specs.get(r["entity_id"], {})
        r["spec_shipments"] = s.get("spec_shipments", []) if request["specs"] else []
        r["spec_listings"] = s.get("spec_listings", []) if request["specs"] else []
        r["requirements"] = requirements_met(r, request)
        r["met"] = sum(r["requirements"].values())
    # most requirements met first, then the Task 4 score; the ID breaks ties so the order is reproducible
    ranked.sort(key=lambda r: (-r["met"], -r["score"], r["entity_id"]))
    return ranked


def search(request, k=10, as_of=None):
    """Ranked suppliers for a parsed request. Returns {hs6, sellers, notes, total_candidates}."""
    item = request["items"][0]
    names = matcher.country_names()
    notes = []
    if not item.get("hs6"):
        alts = ", ".join(f"{code} ({p:.0%})" for code, p in item.get("alternatives", []))
        return {"hs6": None, "sellers": [], "total_candidates": 0,
                "notes": [f"The product could not be matched to an HS code with enough confidence. "
                          f"Closest codes: {alts}. Pick one to search."]}
    ranked = _rank_for_hs(request, item, k, as_of)
    hs6 = item["hs6"]
    if not ranked:
        # nothing for this code: try the other codes of the same 4-digit heading, and say so
        notes.append(f"No platform seller has shipped or listed HS {hs6} outside the excluded origins.")
        siblings = [r["code"] for r in run("MATCH (h:HSCode) WHERE h.code STARTS WITH $p AND h.code <> $hs "
                                           "RETURN h.code AS code ORDER BY code", p=hs6[:4], hs=hs6)]
        for code in siblings:
            ranked = _rank_for_hs(request, {**item, "hs6": code}, k, as_of)
            if ranked:
                notes.append(f"Showing sellers of the closest related code, HS {code} (same heading {hs6[:4]}).")
                hs6 = code
                break
    if not ranked:
        return {"hs6": hs6, "sellers": [], "total_candidates": 0, "notes": notes + ["No related code has sellers either."]}

    asked = list(ranked[0]["requirements"])
    full = sum(r["met"] == len(asked) for r in ranked)
    if asked:
        if full == 0:
            notes.append(f"No seller meets every requirement ({', '.join(asked)}). "
                         f"Showing the closest alternatives; each row says what was relaxed.")
        elif full < k:
            notes.append(f"{full} seller{'s' if full != 1 else ''} meet every requirement ({', '.join(asked)}); "
                         f"the rest of the list relaxes at least one, marked on each row.")
    top = ranked[:k]
    shown_item = {**item, "hs6": hs6}
    for r in top:
        sentence = matcher.explain(r, shown_item, request, names).rstrip(".")
        r["explanation"] = ". ".join([sentence, *_sentence_extras(r, request, names)]) + "."
        r["products"] = matching_products(r, item["product"])
        r["receipts"] = list(dict.fromkeys(r["lane_shipments"] + r["spec_shipments"][:3] + [p["id"] for p in r["products"]]))
    return {"hs6": hs6, "sellers": top, "notes": notes, "total_candidates": len(ranked)}
