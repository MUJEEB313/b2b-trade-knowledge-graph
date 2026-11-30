"""Entry points of the sourcing assistant, shared by the Streamlit app and tools/run_test_set.py.

No LLM is used: requests are parsed by rules on the reference tables plus the local HS classifier
(TF-IDF + logistic regression, notebook 03), and every answer is a graph query. Cost per query: US$0.
"""
import json
import time
from functools import lru_cache

import pandas as pd

from kg import matcher, prices, scorecard, search
from kg.db import ROOT, run
from kg.rfq import parse_rfq

LANGUAGE_MODEL = "None. Rules on the reference tables + local HS classifier (TF-IDF + logistic regression)"
COST_PER_QUERY_USD = 0.0


@lru_cache(maxsize=1)
def rfqs():
    return {r["rfq_id"]: r for r in json.loads((ROOT / "data" / "raw" / "rfqs.json").read_text())}


@lru_cache(maxsize=1)
def countries():
    return {r["iso2"]: r["name"] for r in run("MATCH (c:Country) RETURN c.iso2 AS iso2, c.name AS name ORDER BY name")}


@lru_cache(maxsize=1)
def certifications():
    return sorted(pd.read_csv(ROOT / "ref" / "certifications.csv").certification.unique())


@lru_cache(maxsize=1)
def hs_codes():
    return {r["code"]: r["description"] for r in run("MATCH (h:HSCode) RETURN h.code AS code, h.description AS description ORDER BY code")}


def ask(text, k=10, hs_override=None):
    """Natural-language request -> {request, suppliers, prices, ms}. Prices only when the request asks about price."""
    start = time.perf_counter()
    request = search.parse_query(text)
    if hs_override:
        request["items"][0].update(hs6=hs_override, method="chosen by user")
    item = request["items"][0]
    out = {"request": request, "suppliers": search.search(request, k=k), "prices": None}
    if "prices" in request["intent"] and item.get("hs6"):
        out["prices"] = prices.compare_prices(out["suppliers"]["hs6"] or item["hs6"], request["specs"], request["spec_words"])
    out["ms"] = round((time.perf_counter() - start) * 1000)
    return out


def price_check(text, hs_override=None):
    """Product words -> price comparison (with the parsed request, so the screen can show what was understood)."""
    start = time.perf_counter()
    request = search.parse_query(text)
    hs6 = hs_override or request["items"][0]["hs6"]
    result = prices.compare_prices(hs6, request["specs"], request["spec_words"]) if hs6 else None
    return {"request": request, "hs6": hs6, "prices": result, "ms": round((time.perf_counter() - start) * 1000)}


def card(key):
    start = time.perf_counter()
    c = scorecard.scorecard(key)
    return {"card": c, "ms": round((time.perf_counter() - start) * 1000)}


def parse_posted_rfq(text):
    return parse_rfq(text)


def post_rfq(parsed, buyer_company_id=None, as_of=None, k=10):
    """Parsed (and possibly corrected) RFQ -> matched sellers per item. The buyer's own company is never suggested."""
    start = time.perf_counter()
    buyer = scorecard.resolve(buyer_company_id) if buyer_company_id else None
    results = matcher.match_rfq(parsed, buyer_entity=buyer, as_of=as_of, k=k)
    return {"results": results, "buyer_entity": buyer, "ms": round((time.perf_counter() - start) * 1000)}
