"""HS classifier from notebook 03, packaged as a function: text -> 6-digit HS code."""
import json
import re
from functools import lru_cache

import joblib
import numpy as np

from kg.db import ROOT

CONFIDENCE_THRESHOLD = 0.5   # below this the classifier abstains ("can't classify"), as in notebook 03


def normalise_text(text):
    """Lower-case, keep the part before the first comma, collapse spaces (same as notebook 03)."""
    return re.sub(r"\s+", " ", str(text).lower().split(",")[0]).strip()


@lru_cache(maxsize=1)
def _model():
    return joblib.load(ROOT / "models" / "hs_classifier.joblib")


@lru_cache(maxsize=1)
def _close_splits():
    splits = json.loads((ROOT / "ref" / "hs_close_splits.json").read_text())
    group_of = {code: group for group, rules in splits.items() for code in rules}
    return splits, group_of


def refine(text, predicted):
    """If the prediction is one of a look-alike group, the group's rules pick the variant."""
    splits, group_of = _close_splits()
    group = group_of.get(predicted)
    if group:
        for code, pattern in splits[group].items():
            if re.search(pattern, text):
                return code
    return predicted


def classify(text, top=3):
    """Return {hs6, confidence, method, alternatives}. hs6 is None when the model isn't confident enough."""
    model = _model()
    clean = normalise_text(text)
    proba = model.predict_proba([clean])[0]
    order = np.argsort(proba)[::-1]
    best, confidence = model.classes_[order[0]], float(proba[order[0]])
    alternatives = [(model.classes_[i], round(float(proba[i]), 3)) for i in order[:top]]
    if confidence < CONFIDENCE_THRESHOLD:
        return {"hs6": None, "confidence": round(confidence, 3), "method": "unmappable", "alternatives": alternatives}
    final = refine(clean, best)
    return {"hs6": final, "confidence": round(confidence, 3), "method": "model+rule" if final != best else "model",
            "alternatives": alternatives}
