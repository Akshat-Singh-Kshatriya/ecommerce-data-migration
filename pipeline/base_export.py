"""Write products as Base.com `addInventoryProduct` API requests. This is a dry run: nothing is sent.

Field names and limits follow https://api.baselinker.com/?method=addInventoryProduct
"""
import json

import pandas as pd

LIMITS = {"sku": 50, "ean": 32}


def product_request(p, inventory_id, price_group_id, tax_rate=20) -> dict:
    params = {"inventory_id": inventory_id, "sku": p.sku, "tax_rate": tax_rate,
              "text_fields": {"name": p.name_}}
    if pd.notna(p.ean):
        params["ean"] = p.ean
    if pd.notna(p.price):
        params["prices"] = {str(price_group_id): round(float(p.price), 2)}
    for field, size in LIMITS.items():
        if len(params.get(field, "")) > size:
            raise ValueError(f"{p.sku}: {field} is longer than {size} characters")
    return {"method": "addInventoryProduct", "parameters": params}


def export(products: pd.DataFrame, path, inventory_id=0, price_group_id=0) -> int:
    ready = products[products.status.eq("ready")].rename(columns={"name": "name_"})
    with open(path, "w", encoding="utf-8") as f:
        for p in ready.itertuples(index=False):
            f.write(json.dumps(product_request(p, inventory_id, price_group_id), ensure_ascii=False) + "\n")
    return len(ready)
