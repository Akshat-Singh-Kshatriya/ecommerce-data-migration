"""Suggest how a client's columns map to the target schema. A person approves the result.

The score combines two signals, because column names alone are misleading. In the supplier
feed, `quantity` means pack size ("100 ml"), not stock on hand.
  name score    - similarity between the column header and known names for the field
  content score - share of sampled values that look right for the field
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from scipy.optimize import linear_sum_assignment


def valid_gtin(code) -> bool:
    """True for an 8, 12, 13 or 14 digit barcode with a correct check digit."""
    code = str(code)
    if not (code.isascii() and code.isdigit()) or len(code) not in (8, 12, 13, 14):
        return False
    return sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(code.zfill(14))) % 10 == 0


def _number(s):
    return pd.to_numeric(s, errors="coerce")


def _share(mask):
    return float(np.mean(mask)) if len(mask) else 0.0


def _words(s):
    return s.str.contains(r"[A-Za-z]{3,} +\S*[A-Za-z]{2,}", regex=True)


CONTENT = {
    "order_no": lambda s: _share(s.str.fullmatch(r"[A-Z]?\d{5,8}")),
    "sku": lambda s: _share(s.str.fullmatch(r"\d{4,6}[A-Za-z]{0,3}")) * (s.nunique() > 5),
    "name": lambda s: _share(_words(s)),
    "whole_number": lambda s: _share(_number(s).mod(1).eq(0) & _number(s).abs().lt(100_000)),
    "money": lambda s: _share(s.str.fullmatch(r"-?\d+\.\d{1,4}")),
    "date": lambda s: _share(s.str.match(r"\d{4}-\d{2}-\d{2}")),
    "customer": lambda s: _share(s.str.fullmatch(r"\d{4,6}(\.0)?")),
    "country": lambda s: _share(s.str.fullmatch(r"[A-Za-z ,:-]+")) * (s.nunique() < 300),
    "barcode": lambda s: _share(s.map(valid_gtin)),
    "pack_size": lambda s: _share(s.str.contains(r"\d\s*(?:ml|g|l|kg|oz|cl|pcs|pack|tablets)\b", case=False)),
    "tagged_brand": lambda s: _share(s.str.match(r"[a-z]{2}:")),
    "category": lambda s: _share(s.str.contains(",")) * 0.5 + 0.5 * _share(s.str.fullmatch(r"[\w ,:&'-]+")),
}

# target field: (names seen in other client files, content check, required)
SCHEMAS = {
    "orders": {
        "order_no": (["invoice", "order number", "order id", "invoice no"], "order_no", True),
        "sku": (["stock code", "sku", "item code", "product code"], "sku", True),
        "name": (["description", "product name", "item name", "title"], "name", True),
        "qty": (["quantity", "qty", "units"], "whole_number", True),
        "order_date": (["invoice date", "order date", "created at"], "date", True),
        "unit_price": (["price", "unit price", "amount"], "money", True),
        "customer_id": (["customer id", "customer number", "account"], "customer", False),
        "country": (["country", "ship country"], "country", False),
    },
    "products": {
        "ean": (["code", "barcode", "ean", "gtin", "upc"], "barcode", True),
        "name": (["product name", "title", "description"], "name", True),
        "brand": (["brand", "brands", "manufacturer"], "tagged_brand", True),
        "pack_size": (["size", "pack size", "net content"], "pack_size", False),
        "stock_qty": (["quantity", "stock", "qty on hand"], "whole_number", False),
        "category": (["category", "categories", "product type"], "category", False),
    },
}


def _norm(name):
    return " ".join(pd.Series([name]).str.replace(r"([a-z])([A-Z])", r"\1 \2", regex=True)
                    .str.replace(r"[_\W]+", " ", regex=True).str.lower().str.split().iloc[0])


def suggest(df: pd.DataFrame, entity: str, sample=3000, min_score=0.55) -> pd.DataFrame:
    fields, cols = SCHEMAS[entity], list(df.columns)
    sampled = {}
    for c in cols:
        s = df[c].dropna()
        sampled[c] = s.sample(min(sample, len(s)), random_state=0).astype(str)
    name_s, body_s = (np.zeros((len(fields), len(cols))) for _ in range(2))
    for i, (aliases, check, _) in enumerate(fields.values()):
        for j, c in enumerate(cols):
            name_s[i, j] = max(fuzz.token_sort_ratio(_norm(c), a) for a in aliases) / 100
            body_s[i, j] = CONTENT[check](sampled[c]) if len(sampled[c]) else 0
    # A field whose content check fails outright is never suggested, however good the name looks.
    total = np.where(body_s < 0.05, 0, 0.5 * name_s + 0.5 * body_s)
    rows, cs = linear_sum_assignment(-total)
    best = dict(zip(rows, cs))
    out = []
    for i, (field, (_, _, required)) in enumerate(fields.items()):
        j = best.get(i)
        ok = j is not None and total[i, j] >= min_score
        out.append({
            "target_field": field, "required": required,
            "source_column": cols[j] if ok else None,
            "score": round(float(total[i, j]), 2) if j is not None else 0.0,
            "name_score": round(float(name_s[i, j]), 2) if j is not None else 0.0,
            "content_score": round(float(body_s[i, j]), 2) if j is not None else 0.0,
            "examples": " | ".join(sampled[cols[j]].head(3)) if ok else "",
        })
    return pd.DataFrame(out)


def save_approved(path: Path, entity: str, mapping: dict, approved_by: str):
    missing = [f for f, (_, _, req) in SCHEMAS[entity].items() if req and not mapping.get(f)]
    if missing:
        raise ValueError(f"Required fields have no source column: {', '.join(missing)}")
    used = [c for c in mapping.values() if c]
    if len(used) != len(set(used)):
        raise ValueError("One source column is mapped to more than one field")
    path.write_text(json.dumps({"entity": entity, "approved_by": approved_by, "columns": mapping}, indent=2))


def apply_mapping(df: pd.DataFrame, path: Path) -> pd.DataFrame:
    spec = json.loads(Path(path).read_text())
    if not spec.get("approved_by"):
        raise ValueError(f"{path} has not been approved")
    cols = {f: c for f, c in spec["columns"].items() if c}
    absent = [c for c in cols.values() if c not in df.columns]
    if absent:
        raise ValueError(f"The file is missing mapped columns: {', '.join(absent)}")
    return pd.DataFrame({f: df[c].to_numpy() for f, c in cols.items()})
