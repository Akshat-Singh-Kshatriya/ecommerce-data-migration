"""Command line entry point.

  python migrate.py suggest                  propose column mappings for a person to review
  python migrate.py approve --by "Name"      save the proposals as approved mappings
  python migrate.py run [--db URL]           clean, load, reconcile and write reports
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

from pipeline import base_export, dupes, load, mapping, rules

HERE = Path(__file__).parent
RAW, CLEAN, OUT, MAPS = HERE / "data/raw", HERE / "data/clean", HERE / "output", HERE / "mappings"
ORDER_FILES = ["orders_2009_2010.parquet", "orders_2010_2011.parquet"]
SUPPLIER_FILE = "supplier_beauty_uk.parquet"
DEFAULT_DB = f"sqlite:///{(OUT / 'migration.db').as_posix()}"


def suggestions():
    return {"orders": mapping.suggest(pd.read_parquet(RAW / ORDER_FILES[0]), "orders"),
            "products": mapping.suggest(pd.read_parquet(RAW / SUPPLIER_FILE), "products")}


def approve(by):
    MAPS.mkdir(exist_ok=True)
    for entity, s in suggestions().items():
        cols = {f: (c if isinstance(c, str) else None) for f, c in zip(s.target_field, s.source_column)}
        mapping.save_approved(MAPS / f"{entity}.json", entity, cols, by)


def issue_table(res, supplier_rejects, supplier_n, reused):
    rows, val = res["rows"], res["rows"].qty * res["rows"].unit_price
    out = []

    def add(issue, mask, action, decision):
        out.append({"issue": issue, "rows": int(mask.sum()), "value_gbp": round(float(val[mask].sum()), 2),
                    "action": action, "client_decision": decision})
    add("Same invoices delivered in both yearly files", rows.outcome.eq("file_overlap"), "Loaded once", "No")
    add("Repeated identical lines on one invoice", rows.w_repeat, "Loaded and flagged",
        "Yes: genuine repeat scans or duplicates?")
    add("Orders with no customer ID", rows.w_no_customer, "Loaded as guest orders", "Yes: is guest checkout expected?")
    add("Stock movements recorded as zero-price sales", rows.outcome.eq("stock_adjustment"),
        "Moved to stock adjustments", "No")
    add("Postage, fees, discounts and vouchers listed as products", rows.outcome.eq("charge"), "Moved to charges", "No")
    add("SKUs written in mixed upper and lower case", rows.w_sku_case, "Merged to upper case", "No")
    add("Countries with no ISO code", rows.w_country, "Loaded with a blank country", "Yes: supply the country")
    add("Free items on customer orders", rows.w_free_item, "Loaded at zero price", "No")
    for r, g in res["quarantine"].groupby("reason"):
        add(f"Quarantined: {r}", rows.index.isin(g.index), "Not loaded", "Yes: confirm it can be left out")
    for r, n in supplier_rejects.reason.value_counts().items():
        out.append({"issue": f"Supplier feed: {r}", "rows": int(n), "value_gbp": None, "action": "Not loaded",
                    "client_decision": "Yes: ask the supplier for corrected data"})
    out.append({"issue": "SKUs sold under more than one name", "rows": reused, "value_gbp": None,
                "action": "Most used name kept", "client_decision": "Yes: spot-check the names"})
    return pd.DataFrame(out)


def run(db=DEFAULT_DB):
    t0 = time.time()
    OUT.mkdir(exist_ok=True)
    CLEAN.mkdir(exist_ok=True)
    files = {f: mapping.apply_mapping(pd.read_parquet(RAW / f), MAPS / "orders.json") for f in ORDER_FILES}
    raw = pd.concat(files.values(), ignore_index=True)
    res = rules.clean_orders(files)
    if res["unmapped_countries"]:
        sys.exit(f"Add these countries to rules.COUNTRY first: {res['unmapped_countries']}")
    prods, name_counts = rules.build_products(res["lines"])
    feed = mapping.apply_mapping(pd.read_parquet(RAW / SUPPLIER_FILE), MAPS / "products.json")
    supplier, rejects = rules.clean_supplier(feed)
    products = pd.concat([prods, supplier], ignore_index=True)

    ch = res["charges"].assign(id=range(1, len(res["charges"]) + 1), charge_date=lambda d: d.order_date)
    adj = res["adjustments"].assign(id=range(1, len(res["adjustments"]) + 1), note=lambda d: d.name,
                                    adjusted_at=lambda d: d.order_date)
    adj["note"] = res["adjustments"]["name"]
    frames = {"products": products.reindex(columns=[c.name for c in load.products.columns]),
              "customers": res["customers"], "orders": res["orders"], "order_lines": res["lines"],
              "charges": ch, "stock_adjustments": adj}
    engine = load.engine_for(db)
    load.load(engine, frames)
    checks = load.reconcile(engine, raw, res["rows"], frames)
    engine.dispose()

    review, metrics = dupes.find_duplicates(prods, name_counts)
    reused = int((name_counts.groupby("sku").size() > 1).sum())
    issues = issue_table(res, rejects, len(feed), reused)
    exported = base_export.export(frames["products"], OUT / "base_products.jsonl")

    issues.to_csv(OUT / "issues.csv", index=False)
    checks.to_csv(OUT / "reconciliation.csv", index=False)
    review.to_csv(OUT / "duplicate_review.csv", index=False)
    res["quarantine"][["source_file", "source_row", "reason", *rules.LINE]].to_csv(OUT / "quarantine_orders.csv", index=False)
    rejects.to_csv(OUT / "quarantine_supplier.csv", index=False)
    res["lines"][["order_no", "line_no", "sku", "qty", "unit_price", "order_date", "customer_id", "country_code",
                  "is_return"]].to_parquet(CLEAN / "order_lines.parquet", index=False)
    prods.to_parquet(CLEAN / "products.parquet", index=False)

    outcomes = res["rows"].groupby("outcome").size().to_dict()
    ov = res["rows"][res["rows"].outcome.eq("file_overlap")]
    summary = {
        "source_rows": len(raw), "supplier_rows": len(feed), "outcomes": {k: int(v) for k, v in outcomes.items()},
        "overlap_invoices": int(ov.order_no.nunique()), "overlap_value_gbp": round(float((ov.qty * ov.unit_price).sum()), 2),
        "loaded": {k: len(v) for k, v in frames.items()}, "products_ready": exported,
        "supplier_products_loaded": len(supplier), "supplier_rejected": len(rejects),
        "checks_passed": int(checks.passed.sum()), "checks_total": len(checks),
        "duplicate_pairs_to_review": len(review), "duplicate_model": metrics,
        "database": engine.dialect.name, "seconds": round(time.time() - t0, 1),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary, checks


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["suggest", "approve", "run"])
    ap.add_argument("--by", help="name of the person approving the mapping")
    ap.add_argument("--db", default=DEFAULT_DB, help="SQLAlchemy URL, e.g. postgresql+psycopg://user@host/db")
    a = ap.parse_args()
    if a.command == "suggest":
        for entity, s in suggestions().items():
            print(f"\n{entity}\n{s.to_string(index=False, max_colwidth=60)}")
    elif a.command == "approve":
        if not a.by:
            ap.error("--by is required: a person must approve the mapping")
        approve(a.by)
        print("Approved mappings saved in", MAPS)
    else:
        summary, checks = run(a.db)
        print(checks.to_string(index=False))
        print(json.dumps(summary, indent=2))
        sys.exit(0 if checks.passed.all() else 1)
