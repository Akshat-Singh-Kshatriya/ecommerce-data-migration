"""Cleaning rules. Every source row ends with exactly one outcome, so nothing disappears silently.

outcome           meaning
order_line        loaded as a sale or a return
charge            postage, fees, discounts, vouchers: money, but not a product
stock_adjustment  zero-price rows with no customer ("damaged", "found", stock counts)
file_overlap      the same invoice delivered in two files; the later file's copy is kept
quarantine        needs a decision from the client; not loaded
"""
import numpy as np
import pandas as pd

from .mapping import valid_gtin

CHARGES = {
    "POST": "postage", "DOT": "postage", "C2": "carriage", "C3": "carriage",
    "BANK CHARGES": "bank_charge", "AMAZONFEE": "marketplace_fee", "CRUK": "charity_commission",
    "S": "samples", "D": "discount", "M": "manual_entry", "ADJUST": "manual_adjustment",
    "ADJUST2": "manual_adjustment",
}
PRODUCT_CODE = r"\d{5}[A-Z]*|DCGS\w+|SP\d{4}|PADS"
COUNTRY = {
    "United Kingdom": "GB", "EIRE": "IE", "Germany": "DE", "France": "FR", "Netherlands": "NL",
    "Spain": "ES", "Switzerland": "CH", "Belgium": "BE", "Portugal": "PT", "Australia": "AU",
    "Channel Islands": "JE", "Italy": "IT", "Norway": "NO", "Sweden": "SE", "Cyprus": "CY",
    "Finland": "FI", "Austria": "AT", "Denmark": "DK", "Japan": "JP", "Poland": "PL", "USA": "US",
    "United Arab Emirates": "AE", "Singapore": "SG", "Israel": "IL", "Hong Kong": "HK",
    "Iceland": "IS", "Greece": "GR", "Malta": "MT", "Canada": "CA", "Lithuania": "LT", "RSA": "ZA",
    "Bahrain": "BH", "Brazil": "BR", "Thailand": "TH", "Korea": "KR", "Lebanon": "LB",
    "Nigeria": "NG", "Bermuda": "BM", "Saudi Arabia": "SA", "Czech Republic": "CZ",
    "West Indies": None, "European Community": None, "Unspecified": None,
}
LINE = ["order_no", "sku", "name", "qty", "order_date", "unit_price", "customer_id", "country"]


def squash(s):
    return s.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()


def _overlap(rows: pd.DataFrame) -> tuple[pd.Series, set]:
    """Mark invoices present in two files, only when both copies are identical."""
    drop = pd.Series(False, index=rows.index)
    conflict = set()
    files = rows["source_file"].unique()
    for older, newer in zip(files, files[1:]):
        a, b = rows[rows.source_file == older], rows[rows.source_file == newer]
        shared = set(a.order_no) & set(b.order_no)
        if not shared:
            continue
        a, b = a[a.order_no.isin(shared)], b[b.order_no.isin(shared)]
        key = lambda d: pd.util.hash_pandas_object(d[LINE], index=False).groupby(d.order_no.to_numpy()).sum()
        same = key(a) == key(b)
        conflict |= set(same.index[~same])
        drop |= rows.index.isin(a.index[a.order_no.isin(same.index[same])])
    return drop, conflict


def clean_orders(files: dict[str, pd.DataFrame]) -> dict:
    rows = pd.concat([d.assign(source_file=n, source_row=np.arange(2, len(d) + 2)) for n, d in files.items()],
                     ignore_index=True)
    raw_sku = rows["sku"].astype("string")
    rows["sku"] = raw_sku.str.strip().str.upper()
    rows["order_no"] = squash(rows["order_no"])
    rows["name"] = squash(rows["name"])
    rows["customer_id"] = pd.to_numeric(rows["customer_id"], errors="coerce").astype("Int64")

    overlap, conflict = _overlap(rows)
    charge = rows.sku.map(CHARGES)
    charge = charge.mask(rows.sku.str.fullmatch(r"GIFT(_\d+_\d+)?").fillna(False), "gift_voucher")
    no_cust, free = rows.customer_id.isna(), rows.unit_price.eq(0)
    known = rows.sku.str.fullmatch(PRODUCT_CODE).fillna(False)

    # The first matching rule wins.
    tests = [
        (overlap, "file_overlap", "same invoice in both files"),
        (rows.order_no.isin(conflict), "quarantine", "invoice differs between files"),
        (rows.qty.isna() | rows.unit_price.isna() | rows.order_date.isna(), "quarantine", "missing value"),
        (rows.sku.str.startswith("TEST").fillna(False), "quarantine", "test product"),
        (rows.sku.eq("B").fillna(False), "quarantine", "bad debt entry (accounts, not orders)"),
        (free & no_cust, "stock_adjustment", "zero price, no customer"),
        (charge.notna(), "charge", "not a product"),
        (~known, "quarantine", "unknown product code"),
        (rows.unit_price.lt(0), "quarantine", "negative price"),
    ]
    masks = [m.fillna(False).to_numpy(bool) for m, _, _ in tests]
    rows["outcome"] = np.select(masks, [t[1] for t in tests], "order_line")
    rows["reason"] = np.select(masks, [t[2] for t in tests], "")
    rows["charge_type"] = charge

    # Warnings: the row is still loaded, and the client sees how often it happened.
    live = rows.outcome.ne("file_overlap")
    line = rows.outcome.eq("order_line")
    rows["w_repeat"] = live & rows[live].duplicated(["source_file", *LINE]).reindex(rows.index, fill_value=False)
    rows["w_sku_case"] = live & raw_sku.ne(rows.sku).fillna(False)
    rows["w_free_item"] = line & free
    rows["w_no_customer"] = line & no_cust
    rows["w_country"] = live & rows.country.map(COUNTRY).isna()
    rows["country_code"] = rows.country.map(COUNTRY)
    unmapped = sorted(set(rows.country.dropna()) - set(COUNTRY))

    lines = rows[line].copy()
    lines["line_no"] = lines.groupby("order_no").cumcount() + 1
    lines["is_return"] = lines.qty.lt(0)
    booked = rows[line | rows.outcome.eq("charge")]
    first = booked.sort_values("order_date", kind="stable").groupby("order_no")
    orders = first.agg(order_date=("order_date", "first"), customer_id=("customer_id", "first"),
                       country_code=("country_code", "first")).reset_index()
    orders["order_type"] = np.where(orders.order_no.str.startswith("C"), "credit_note", "sale")

    cust = booked[booked.customer_id.notna()].sort_values("order_date", kind="stable").groupby("customer_id")
    customers = cust.agg(country_code=("country_code", "last"), first_order=("order_date", "first"),
                         last_order=("order_date", "last"), countries=("country_code", "nunique")).reset_index()
    return {"rows": rows, "lines": lines, "orders": orders, "customers": customers,
            "charges": rows[rows.outcome.eq("charge")], "adjustments": rows[rows.outcome.eq("stock_adjustment")],
            "quarantine": rows[rows.outcome.eq("quarantine")], "unmapped_countries": unmapped}


def build_products(lines: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One product per SKU: its most used name and its median price over its last 20 sales."""
    sales = lines[lines.unit_price.gt(0) & lines.qty.gt(0)].sort_values("order_date", kind="stable")
    named = lines[lines.name.notna()]
    counts = named.groupby(["sku", "name"]).size().rename("n").reset_index()
    counts = counts.sort_values(["sku", "n", "name"], ascending=[True, False, True])
    name = counts.drop_duplicates("sku").set_index("sku")["name"]
    products = pd.DataFrame({"sku": sorted(lines.sku.unique())})
    products["name"] = products.sku.map(name)
    products["price"] = products.sku.map(sales.groupby("sku").tail(20).groupby("sku").unit_price.median()).round(2)
    products["source"] = "order history"
    products["status"] = np.where(products.price.gt(0) & products.name.notna(), "ready", "draft")
    return products, counts


def clean_supplier(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = df.copy()
    d["name"] = squash(d["name"])
    d["pack_size"] = squash(d["pack_size"]) if "pack_size" in d else pd.NA
    d["category"] = squash(d["category"]).str.split(",").str[0] if "category" in d else pd.NA
    d["brand"] = (d["brand"].astype("string").str.split(",").str[0].str.replace(r"^[a-z]{2}:", "", regex=True)
                  .str.replace("-", " ").str.strip().str.title())
    d["ean"] = d["ean"].astype("string").str.strip()
    tests = [
        (~d.ean.map(valid_gtin).astype(bool), "invalid barcode"),
        (d.ean.duplicated(keep="first"), "barcode already used"),
        (d.name.isna() | d.name.str.len().lt(3).fillna(True), "missing product name"),
        (d.brand.isna() | d.brand.eq("").fillna(True), "missing brand"),
    ]
    d["reason"] = np.select([m.fillna(False).to_numpy(bool) for m, _ in tests], [r for _, r in tests], "")
    good = d[d.reason.eq("")].copy()
    good["sku"] = "BTY-" + good.ean
    good["price"], good["source"], good["status"] = np.nan, "supplier feed", "draft"
    return good, d[d.reason.ne("")]
