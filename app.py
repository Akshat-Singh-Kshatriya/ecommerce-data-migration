"""Client-facing view of the migration. Start with: streamlit run app.py"""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

import migrate
from pipeline import mapping

OUT = migrate.OUT
st.set_page_config(page_title="Migration review", layout="wide")
st.title("Data migration review")
st.caption("Real order history from a UK online gift retailer (UCI Online Retail II), plus a beauty supplier feed (Open Beauty Facts).")

if not (OUT / "summary.json").exists():
    st.info("No migration has been run yet. Run `python migrate.py approve --by \"Your name\"`, then `python migrate.py run`.")
    st.stop()

s = json.loads((OUT / "summary.json").read_text())
issues, checks = pd.read_csv(OUT / "issues.csv"), pd.read_csv(OUT / "reconciliation.csv")
issues["value_gbp"] = issues.value_gbp.map(lambda v: "" if pd.isna(v) else f"{v:,.2f}")
LABELS = {"issue": "Issue", "action": "What we did", "value_gbp": "Value (£)", "client_decision": "Your decision",
          "rows": st.column_config.NumberColumn("Rows", format="localized")}

tabs = st.tabs(["Result", "Issues to decide", "Column mapping", "Possible duplicates", "Rows left out", "Find a product"])

with tabs[0]:
    passed = s["checks_passed"] == s["checks_total"]
    (st.success if passed else st.error)(
        f"{s['checks_passed']} of {s['checks_total']} reconciliation checks passed. "
        + ("The loaded data matches the source files." if passed else "Do not go live until every check passes."))
    c = st.columns(4)
    c[0].metric("Source rows checked", f"{s['source_rows']:,}")
    c[1].metric("Orders loaded", f"{s['loaded']['orders']:,}")
    c[2].metric("Products loaded", f"{s['loaded']['products']:,}")
    c[3].metric("Double-counted sales caught", f"£{s['overlap_value_gbp']:,.0f}",
                help=f"{s['overlap_invoices']:,} invoices were in both yearly files.")
    st.subheader("Reconciliation")
    st.dataframe(checks.assign(passed=checks.passed.map({True: "✓ Pass", False: "✗ Fail"})), hide_index=True, width="stretch",
                 column_config={"check": "Check", "passed": "Result", **{k: st.column_config.NumberColumn(k.title(), format="localized")
                                                                         for k in ["expected", "actual", "difference"]}})

with tabs[1]:
    need = issues.client_decision.str.startswith("Yes")
    st.subheader(f"{need.sum()} questions for you")
    st.dataframe(issues[need].assign(client_decision=issues.client_decision.str.removeprefix("Yes: ").str.capitalize()),
                 hide_index=True, width="stretch", column_config=LABELS)
    st.subheader("Fixed automatically")
    st.dataframe(issues[~need].drop(columns="client_decision"), hide_index=True, width="stretch",
                 column_config=LABELS)

with tabs[2]:
    up = st.file_uploader("Try another file (CSV)", type="csv", help="The file is read here and is not saved.")
    entity = st.radio("What does the file contain?", ["orders", "products"], horizontal=True)
    df = pd.read_csv(up, nrows=50_000) if up else pd.read_parquet(
        migrate.RAW / (migrate.ORDER_FILES[0] if entity == "orders" else migrate.SUPPLIER_FILE))
    sug = mapping.suggest(df, entity)
    st.write("Suggested mapping. The score is half column name, half whether the values look right.")
    st.dataframe(sug, hide_index=True, width="stretch")
    if entity == "products" and not up:
        st.info("The supplier's `quantity` column holds pack sizes such as “100 ml”. Matching on names alone would load it as stock.")
    missing = sug[sug.required & sug.source_column.isna()].target_field.tolist()
    if missing:
        st.warning("No good match for required fields: " + ", ".join(missing))

with tabs[3]:
    d, m = pd.read_csv(OUT / "duplicate_review.csv"), s["duplicate_model"]
    st.write(f"{len(d)} product pairs look like the same item under two SKUs. Nothing is merged without your decision.")
    if "decisions" not in st.session_state:
        st.session_state.decisions = d.assign(decision="Undecided")
    edited = st.data_editor(st.session_state.decisions, hide_index=True, width="stretch",
                            disabled=[c for c in d.columns], key="dupe_editor",
                            column_config={"decision": st.column_config.SelectboxColumn("Decision", options=["Undecided", "Same product", "Different"], required=True)})
    st.download_button("Download decisions", edited.to_csv(index=False), "duplicate_decisions.csv", "text/csv")
    with st.expander("How reliable is this list?"):
        st.write(f"Tested on {m['known_matches']} known matches and {m['known_non_matches']:,} look-alike non-matches, "
                 f"it finds {m['recall']:.0%} of matches, and {m['model_precision']:.0%} of the pairs it flags are correct. "
                 f"Plain text similarity gets {m['text_similarity_precision_at_same_recall']:.0%} correct at the same level.")

with tabs[4]:
    for label, f in [("Order rows", "quarantine_orders.csv"), ("Supplier products", "quarantine_supplier.csv")]:
        q = pd.read_csv(OUT / f, dtype=str)
        st.subheader(f"{label} ({len(q):,})")
        st.dataframe(q, hide_index=True, width="stretch", height=260)
        st.download_button(f"Download {label.lower()}", q.to_csv(index=False), f, "text/csv")

with tabs[5]:
    has_db = (OUT / "migration.db").exists()
    if not has_db:
        st.info("The database is not here yet. Run `python migrate.py run` to create it, then reload this page.")
    term = st.text_input("SKU, barcode or part of a name", disabled=not has_db)
    if term and has_db:
        from sqlalchemy import create_engine, text
        eng = create_engine(migrate.DEFAULT_DB)
        hits = pd.read_sql(text("""
            SELECT p.sku, p.name, p.brand, p.ean, p.price, p.status, COALESCE(SUM(l.qty), 0) AS units_sold,
                   ROUND(COALESCE(SUM(l.qty * l.unit_price), 0), 2) AS sales_gbp
            FROM products p LEFT JOIN order_lines l ON l.sku = p.sku
            WHERE UPPER(p.sku) = UPPER(:t) OR p.ean = :t OR UPPER(p.name) LIKE '%' || UPPER(:t) || '%'
            GROUP BY p.sku, p.name, p.brand, p.ean, p.price, p.status ORDER BY units_sold DESC LIMIT 100"""), eng, params={"t": term.strip()})
        eng.dispose()
        st.dataframe(hits, hide_index=True, width="stretch") if len(hits) else st.info("No products match.")
