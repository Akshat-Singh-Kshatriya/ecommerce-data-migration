"""Each rule is tested with small rows copied from patterns found in the real files."""
import pandas as pd
import pytest

from pipeline import base_export, load, mapping, rules

T = pd.Timestamp("2010-12-01 09:00")


def row(order="489434", sku="85048", name="GLASS BALL LIGHTS", qty=2, date=T, price=1.5, cust=13085.0, country="United Kingdom"):
    return dict(zip(rules.LINE, [order, sku, name, qty, date, price, cust, country]))


def clean(*rows, second=None):
    files = {"a": pd.DataFrame(rows)}
    if second:
        files["b"] = pd.DataFrame(second)
    return rules.clean_orders(files)


def outcome(**kw):
    return clean(row(**kw))["rows"].outcome.iloc[0]


@pytest.mark.parametrize("kw,want", [
    ({}, "order_line"),
    ({"order": "C489435", "qty": -2}, "order_line"),
    ({"sku": "POST"}, "charge"),
    ({"sku": "gift_0001_20"}, "charge"),
    ({"sku": "TEST001"}, "quarantine"),
    ({"sku": "B", "price": -53594.36, "cust": None}, "quarantine"),
    ({"sku": "???"}, "quarantine"),
    ({"price": 0.0, "cust": None, "qty": -30, "name": "damaged"}, "stock_adjustment"),
    ({"price": 0.0}, "order_line"),
    ({"sku": "DCGS0058"}, "order_line"),
])
def test_each_row_gets_the_right_outcome(kw, want):
    assert outcome(**kw) == want


def test_invoice_in_both_files_is_loaded_once():
    r = clean(row(), row(order="489435"), second=[row(), row(order="600000")])
    assert r["rows"].outcome.tolist() == ["file_overlap", "order_line", "order_line", "order_line"]


def test_invoice_that_differs_between_files_is_quarantined_not_guessed():
    r = clean(row(qty=2), second=[row(qty=3)])
    assert r["rows"].outcome.eq("quarantine").all()


def test_repeated_line_is_flagged_but_kept():
    r = clean(row(), row())
    assert len(r["lines"]) == 2 and r["rows"].w_repeat.sum() == 1


def test_mixed_case_skus_become_one_product():
    r = clean(row(sku="15056BL"), row(sku="15056bl"))
    assert len(rules.build_products(r["lines"])[0]) == 1


@pytest.mark.parametrize("code,ok", [("4006000037660", True), ("07398773", True),
                                     ("4006000037661", False), ("abc", False), ("", False), ("123", False)])
def test_barcode_check_digit(code, ok):
    # The two valid codes are real products from the supplier feed.
    assert mapping.valid_gtin(code) is ok


def test_supplier_feed_rejects_bad_rows():
    good, bad = rules.clean_supplier(pd.DataFrame({
        "ean": ["4006000037660", "4006000037660", "4006000037661", "07398773"],
        "name": ["Cherry Shine Lip balm", "Copy", "Wrong digit", None],
        "brand": ["xx:nivea", "xx:nivea", "xx:nivea", "xx:superdrug"], "pack_size": ["4.8g"] * 4}))
    assert good.sku.tolist() == ["BTY-4006000037660"] and good.brand.tolist() == ["Nivea"]
    assert bad.reason.tolist() == ["barcode already used", "invalid barcode", "missing product name"]


def test_pack_size_is_not_mistaken_for_stock():
    df = pd.DataFrame({"code": ["4006000037660", "07398773"] * 20, "product_name": ["Lip balm cherry", "Face mask cream"] * 20,
                       "brands_tags": ["xx:nivea", "xx:superdrug"] * 20, "quantity": ["100 ml", "4.8g"] * 20})
    s = mapping.suggest(df, "products").set_index("target_field").source_column
    assert s["pack_size"] == "quantity" and pd.isna(s["stock_qty"])


def test_mapping_needs_required_fields_and_approval(tmp_path):
    with pytest.raises(ValueError, match="sku"):
        mapping.save_approved(tmp_path / "m.json", "orders", {"order_no": "Invoice"}, "A")
    f = tmp_path / "m.json"
    f.write_text('{"approved_by": "", "columns": {}}')
    with pytest.raises(ValueError, match="not been approved"):
        mapping.apply_mapping(pd.DataFrame(), f)


def test_failed_load_keeps_the_previous_data(tmp_path):
    r = clean(row())
    prods, _ = rules.build_products(r["lines"])
    frames = {"products": prods.reindex(columns=[c.name for c in load.products.columns]), "customers": r["customers"],
              "orders": r["orders"], "order_lines": r["lines"],
              "charges": pd.DataFrame(columns=[c.name for c in load.charges.columns]),
              "stock_adjustments": pd.DataFrame(columns=[c.name for c in load.stock_adjustments.columns])}
    eng = load.engine_for(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    load.load(eng, frames)
    with pytest.raises(Exception):
        load.load(eng, {**frames, "order_lines": r["lines"].assign(sku="NOT-A-PRODUCT")})
    assert pd.read_sql("SELECT sku FROM order_lines", eng).sku.tolist() == ["85048"]
    eng.dispose()


def test_base_export_leaves_out_drafts_and_checks_limits(tmp_path):
    p = pd.DataFrame({"sku": ["1", "2"], "name": ["A", "B"], "ean": [None, None], "price": [2.5, None], "status": ["ready", "draft"]})
    assert base_export.export(p, tmp_path / "x.jsonl") == 1
    with pytest.raises(ValueError, match="longer than"):
        base_export.export(p.assign(sku="X" * 51), tmp_path / "x.jsonl")
