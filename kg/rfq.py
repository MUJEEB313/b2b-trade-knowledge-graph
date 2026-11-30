"""Rule-based RFQ parser: free text -> product(s), quantity, destination, incoterm, certifications, origins.

Every field comes from a pattern in the text and a reference table (ref/*.csv), so each value can be shown
next to the words it came from. Fields that can't be found are listed in `missing` instead of being guessed.
"""
import re
from functools import lru_cache

import pandas as pd

from kg.db import ROOT
from kg.hs import classify

INCOTERMS = r"CIF|CFR|CNF|C&F|FOB|DAP|DDP|CIP|CPT|EXW|FCA|FAS|DPU"
UNIT_WORDS = {  # word in an RFQ -> (canonical unit, factor to it), same canonical units as the shipments
    "kg": ("KG", 1), "kgs": ("KG", 1), "kilogram": ("KG", 1), "kilograms": ("KG", 1),
    "mt": ("KG", 1000), "mts": ("KG", 1000), "m/t": ("KG", 1000), "metric ton": ("KG", 1000),
    "metric tons": ("KG", 1000), "ton": ("KG", 1000), "tons": ("KG", 1000), "tonne": ("KG", 1000), "tonnes": ("KG", 1000),
    "pcs": ("PCS", 1), "piece": ("PCS", 1), "pieces": ("PCS", 1), "unit": ("PCS", 1), "units": ("PCS", 1),
    "nos": ("PCS", 1), "set": ("PCS", 1), "sets": ("PCS", 1),
    "m2": ("SQM", 1), "sqm": ("SQM", 1), "square meters": ("SQM", 1), "square metres": ("SQM", 1),
    "pair": ("PAIRS", 1), "pairs": ("PAIRS", 1), "prs": ("PAIRS", 1),
    "carat": ("CT", 1), "carats": ("CT", 1), "ct": ("CT", 1), "cts": ("CT", 1),
    "g": ("KG", 0.001), "gm": ("KG", 0.001), "gms": ("KG", 0.001), "gram": ("KG", 0.001), "grams": ("KG", 0.001),
}
EXTRA_PLACES = {  # short forms seen in RFQs that the port / country tables don't list
    "nyc": ("port", "New York", "US"), "la": ("port", "Los Angeles", "US"), "jiddah": ("port", "Jeddah", "SA"),
    "canton": ("city", None, "CN"), "guangzhou": ("city", None, "CN"), "tenth of ramadan": ("city", None, "EG"),
}
_UNIT_RE = "|".join(sorted((re.escape(u) for u in UNIT_WORDS), key=len, reverse=True))
QTY = rf"(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>{_UNIT_RE})\b"
CONTAINERS = r"(?P<n>\d+)\s*x\s*(?P<size>20|40)\s*(?:ft|')\s*(?:hc\s*)?(?:fcl|containers?|ctrs?)?"

PRODUCT_PATTERNS = [  # one per RFQ template, tried in order
    rf"kindly provide price for (?P<p>.+?) qty\b",
    r"^requirement:\s*(?P<p>[^\n]+)",
    r"looking for (?P<p>.+?)\.\s*quantity",
    r"imports (?P<p>.+?) into ",
    r"urgent!+\s*(?P<p>.+?) required",
    rf"^need (?P<p>.+?)\s+(?:{QTY}|{CONTAINERS})\s+(?:{INCOTERMS})\b",
]
QTY_PATTERNS = [rf"(?:qty|quantity)\s*[-:]?\s*(?:{QTY}|{CONTAINERS})", rf"we need (?:{QTY}|{CONTAINERS})",
                rf"required,\s*(?:{QTY}|{CONTAINERS})", rf"\s(?:{QTY}|{CONTAINERS})\s+(?:{INCOTERMS})\b"]
PLACE_PATTERNS = [r"port\s*-\s*(?P<rest>[^\n]+)", rf"delivery (?P<rest>.+?)\s*\((?:{INCOTERMS})\)",
                  rf"(?:delivery\s+)?\b(?:{INCOTERMS})\s+(?P<rest>[^\n]+)"]


@lru_cache(maxsize=1)
def references():
    ref = ROOT / "ref"
    countries = pd.read_csv(ref / "countries.csv")
    ports = pd.read_csv(ref / "ports.csv")
    certs = pd.read_csv(ref / "certifications.csv")
    names = countries.drop_duplicates("iso2").set_index("iso2").country.to_dict()
    places = {}   # lower-case spelling -> (kind, port name or None, iso2)
    # inland cities: from the companies' own (cleaned) addresses, where a city name belongs to one country only
    companies = pd.read_csv(ROOT / "data" / "clean" / "companies_resolved.csv", dtype=str, usecols=["city_norm", "country_iso"])
    city_country = companies.dropna().groupby("city_norm").country_iso.agg(lambda s: s.iloc[0] if s.nunique() == 1 else None)
    for city, iso in city_country.dropna().items():
        places[city.lower()] = ("city", None, iso)
    for row in pd.read_csv(ref / "cities.csv").itertuples():      # old / local city names: 'Joburg' -> Johannesburg
        iso = city_country.get(row.city)
        if isinstance(iso, str):
            places[row.spelling.lower()] = ("city", None, iso)
    places.update(EXTRA_PLACES)
    for row in countries.itertuples():
        if len(row.spelling) > 2:            # 'AE', 'IN', 'US'... are too ambiguous inside free text
            places[row.spelling.lower()] = ("country", None, row.iso2)
    for row in ports.itertuples():
        places[row.spelling.lower()] = ("port", row.port, row.iso2)
    cert_rules = [(r.certification, re.sub(r"^\^(.*)\$$", r"\\b\1\\b", r.regex)) for r in certs.itertuples()]
    return names, places, cert_rules


def _number(text):
    return float(text.replace(",", ""))


def _quantity(match):
    if match.groupdict().get("n"):
        n, size = int(match["n"]), match["size"]
        return {"quantity": n, "unit": f"x{size}ft container", "quantity_canonical": None, "canonical_unit": None,
                "quantity_text": f"{n} x {size}ft container" + ("s" if n > 1 else "")}
    unit, factor = UNIT_WORDS[match["unit"].lower()]
    qty = _number(match["qty"])
    return {"quantity": qty, "unit": match["unit"], "quantity_canonical": qty * factor, "canonical_unit": unit,
            "quantity_text": f"{match['qty']} {match['unit']}"}


def resolve_place(rest):
    """Longest known port / country / city spelling at the start of `rest` -> dict, or None."""
    _, places, _ = references()
    rest = re.sub(r"^(?:the\s+)?port of\s+", "", rest.strip(), flags=re.I)
    low = rest.lower()
    for spelling in sorted(places, key=len, reverse=True):
        if low.startswith(spelling) and (len(low) == len(spelling) or not low[len(spelling)].isalnum()):
            kind, port, iso = places[spelling]
            return {"text": rest[:len(spelling)], "kind": kind, "port": port, "country_iso": iso}
    return None


def countries_in(text):
    """'Egypt or Turkey', 'Malaysia, Indonesia' -> ['EG', 'TR', ...] (known countries only, in order)."""
    out = []
    for part in re.split(r",|/|\bor\b|\band\b", text):
        place = resolve_place(part.strip())
        if place and place["kind"] == "country" and place["country_iso"] not in out:
            out.append(place["country_iso"])
    return out


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!])\s+|\n", text) if s.strip()]


def parse_rfq(text):
    names, _, cert_rules = references()
    out = {"items": [], "destination": None, "destination_country": None, "incoterm": None, "certifications": [],
           "preferred_origins": [], "excluded_origins": [], "export_experience_to": None, "target_price": None,
           "frequency": None, "missing": []}

    # ---- products and quantities (one item, or a numbered list "1) ... 2) ...")
    numbered = list(re.finditer(rf"\d\)\s*(?P<p>.+?)\s+-\s+(?:{QTY}|{CONTAINERS})", text, flags=re.I))
    if numbered:
        raw_items = [(m["p"], _quantity(m)) for m in numbered]
    else:
        product = next((m["p"] for pat in PRODUCT_PATTERNS
                        if (m := re.search(pat, text, flags=re.I | re.M))), None)
        qty = next((_quantity(m) for pat in QTY_PATTERNS if (m := re.search(pat, text, flags=re.I))), None)
        raw_items = [(product, qty)] if product else []
    for product, qty in raw_items:
        product = product.strip(" .,-")
        out["items"].append({"product": product, **classify(product), **(qty or {"quantity": None})})
    if not out["items"]:
        out["missing"].append("product")
    elif any(item["quantity"] is None for item in out["items"]):
        out["missing"].append("quantity")

    # ---- destination: port, country or city after 'Port -', 'delivery', or the incoterm
    for pat in PLACE_PATTERNS:
        for m in re.finditer(pat, text, flags=re.I):
            place = resolve_place(m["rest"])
            if place:
                out["destination"] = place
                break
        if out["destination"]:
            break
    into = re.search(r"\binto ([^.\n]+?)\.", text, flags=re.I)
    if not out["destination"] and into:
        out["destination"] = resolve_place(into[1])
    if out["destination"]:
        out["destination_country"] = out["destination"]["country_iso"]
    else:
        out["missing"].append("destination")

    inc = re.search(rf"\b({INCOTERMS})\b", text)
    out["incoterm"] = inc[1].replace("CNF", "CFR").replace("C&F", "CFR") if inc else None

    # ---- certifications: only from sentences that ask for them ("Only X certified", "must have", "required")
    for s in sentences(text):
        if re.search(r"certif|must have|certs\s*-", s, flags=re.I):
            low = s.lower()
            for name, pattern in cert_rules:
                m = re.search(pattern, low)
                if m:
                    out["certifications"].append(name)
                    low = low[:m.start()] + " " * (m.end() - m.start()) + low[m.end():]   # consume: 'WHO-GMP' isn't also 'GMP'

    # ---- origins, export experience, price, frequency
    for s in sentences(text):
        if m := re.search(r"origin preferred:\s*(.+)", s, flags=re.I):
            out["preferred_origins"] += countries_in(m[1])
        elif m := re.search(r"prefer(?:red)?\s+(.+?)\s+origin", s, flags=re.I):
            out["preferred_origins"] += countries_in(m[1])
        for pat in [r"^(?:origin\s*-\s*)?(.+?)\s+origin not acceptable", r"\bno (.+?) origin", r"do not offer (.+?) origin"]:
            if m := re.search(pat, s, flags=re.I):
                out["excluded_origins"] += countries_in(m[1])
        if m := re.search(r"export experience to (.+?) preferred", s, flags=re.I):
            found = countries_in(m[1])
            out["export_experience_to"] = found[0] if found else None
    if m := re.search(r"target price usd\s*([\d,.]+)\s*per\s*(\w+)", text, flags=re.I):
        out["target_price"] = {"usd": _number(m[1].rstrip(".")), "per": m[2].upper()}
    low = text.lower()
    out["frequency"] = next((f for key, f in [("one-time", "one-time"), ("trial order", "trial, then monthly"),
                                              ("monthly", "monthly"), ("quarterly", "quarterly")] if key in low), None)
    out["preferred_origins"] = [c for c in dict.fromkeys(out["preferred_origins"]) if c not in out["excluded_origins"]]
    out["excluded_origins"] = list(dict.fromkeys(out["excluded_origins"]))
    return out
