"""Load into a relational database and reconcile it against the raw files."""
import io

import pandas as pd
from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, ForeignKey, Integer, MetaData, Numeric,
                        String, Table, create_engine, text)

meta = MetaData()
products = Table("products", meta, Column("sku", String(50), primary_key=True), Column("name", String(300)),
                 Column("ean", String(14), unique=True), Column("brand", String(120)),
                 Column("category", String(200)), Column("pack_size", String(200)),
                 Column("price", Numeric(14, 4, asdecimal=False), CheckConstraint("price >= 0")),
                 Column("source", String(20), nullable=False),
                 Column("status", String(10), CheckConstraint("status in ('ready','draft')"), nullable=False))
customers = Table("customers", meta, Column("customer_id", Integer, primary_key=True),
                  Column("country_code", String(2)), Column("first_order", DateTime), Column("last_order", DateTime))
orders = Table("orders", meta, Column("order_no", String(20), primary_key=True),
               Column("order_date", DateTime, nullable=False),
               Column("customer_id", Integer, ForeignKey("customers.customer_id")),
               Column("country_code", String(2)), Column("order_type", String(12), nullable=False))
order_lines = Table("order_lines", meta,
                    Column("order_no", String(20), ForeignKey("orders.order_no"), primary_key=True),
                    Column("line_no", Integer, primary_key=True),
                    Column("sku", String(50), ForeignKey("products.sku"), nullable=False, index=True),
                    Column("qty", Integer, CheckConstraint("qty <> 0"), nullable=False),
                    Column("unit_price", Numeric(14, 4, asdecimal=False), CheckConstraint("unit_price >= 0"),
                           nullable=False),
                    Column("is_return", Boolean, nullable=False))
charges = Table("charges", meta, Column("id", Integer, primary_key=True),
                Column("order_no", String(20), ForeignKey("orders.order_no"), nullable=False),
                Column("charge_type", String(30), nullable=False), Column("qty", Integer, nullable=False),
                Column("unit_price", Numeric(14, 4, asdecimal=False), nullable=False),
                Column("charge_date", DateTime, nullable=False))
stock_adjustments = Table("stock_adjustments", meta, Column("id", Integer, primary_key=True),
                          Column("sku", String(50), nullable=False), Column("qty", Integer, nullable=False),
                          Column("note", String(300)), Column("adjusted_at", DateTime, nullable=False))


def engine_for(url):
    return create_engine(url)


def load(engine, frames: dict[str, pd.DataFrame]):
    """Replace all data in one transaction. If any table fails, the previous load is untouched."""
    meta.create_all(engine)
    with engine.begin() as con:
        if engine.dialect.name == "sqlite":
            con.execute(text("PRAGMA foreign_keys=ON"))
        for t in reversed(meta.sorted_tables):
            con.execute(t.delete())
        for t in meta.sorted_tables:
            df = frames[t.name][[c.name for c in t.columns]]
            if engine.dialect.name == "postgresql":
                buf = io.StringIO()
                df.to_csv(buf, index=False, header=False)
                cols = ", ".join(df.columns)
                with con.connection.cursor() as cur, cur.copy(f"COPY {t.name} ({cols}) FROM STDIN (FORMAT csv)") as cp:
                    cp.write(buf.getvalue())
            else:
                recs = df.astype(object).where(df.notna(), None)
                dates = [c.name for c in t.columns if isinstance(c.type, DateTime)]
                for c in dates:
                    recs[c] = [None if v is None else v.isoformat(sep=" ", timespec="microseconds") for v in recs[c]]
                sql = f"INSERT INTO {t.name} ({', '.join(recs.columns)}) VALUES ({', '.join('?' * recs.shape[1])})"
                con.connection.driver_connection.executemany(sql, recs.itertuples(index=False, name=None))


SQL = {
    "products": "SELECT COUNT(*) FROM products",
    "orders": "SELECT COUNT(*) FROM orders",
    "customers": "SELECT COUNT(*) FROM customers",
    "lines": "SELECT COUNT(*) FROM order_lines",
    "units": "SELECT SUM(qty) FROM order_lines",
    "line_value": "SELECT ROUND(SUM(qty * unit_price), 2) FROM order_lines",
    "charge_value": "SELECT ROUND(SUM(qty * unit_price), 2) FROM charges",
    "adjust_units": "SELECT SUM(qty) FROM stock_adjustments",
    "orphans": "SELECT COUNT(*) FROM order_lines l LEFT JOIN products p ON p.sku = l.sku WHERE p.sku IS NULL",
    "case_dupes": "SELECT COUNT(*) FROM (SELECT UPPER(sku) FROM products GROUP BY UPPER(sku) HAVING COUNT(*) > 1) x",
    "empty_orders": """SELECT COUNT(*) FROM orders o WHERE NOT EXISTS (SELECT 1 FROM order_lines l WHERE
                       l.order_no = o.order_no) AND NOT EXISTS (SELECT 1 FROM charges c WHERE c.order_no = o.order_no)""",
}


def reconcile(engine, raw: pd.DataFrame, rows: pd.DataFrame, frames: dict) -> pd.DataFrame:
    """Compare the database with the raw files. `raw` is untouched client data, not pipeline output."""
    with engine.connect() as con:
        got = {k: float(con.execute(text(q)).scalar() or 0) for k, q in SQL.items()}
        month = "strftime('%Y-%m', {})" if engine.dialect.name == "sqlite" else "to_char({}, 'YYYY-MM')"
        monthly = pd.read_sql(text(f"""
            SELECT ym, SUM(v) AS value FROM (
              SELECT {month.format('o.order_date')} AS ym, l.qty * l.unit_price AS v
              FROM order_lines l JOIN orders o ON o.order_no = l.order_no
              UNION ALL SELECT {month.format('charge_date')}, qty * unit_price FROM charges) t GROUP BY ym"""), con)

    value = raw.qty * raw.unit_price
    by = rows.groupby("outcome").agg(n=("qty", "size"), units=("qty", "sum"))
    out_value = (rows.qty * rows.unit_price).groupby(rows.outcome).sum()
    o = lambda k: float(out_value.get(k, 0))
    # Monthly check: raw totals less rows deliberately not loaded.
    held = rows.outcome.isin(["file_overlap", "quarantine"]).to_numpy()
    want_m = value[~held].groupby(raw.order_date[~held].dt.strftime("%Y-%m")).sum()
    diff_m = want_m.sub(monthly.set_index("ym").value.astype(float), fill_value=0).abs()

    checks = [
        ("Every source row has one outcome", len(raw), int(by.n.sum())),
        ("Source value = loaded + overlap + quarantined", round(float(value.sum()), 2),
         round(got["line_value"] + got["charge_value"] + o("file_overlap") + o("quarantine"), 2)),
        ("Order lines loaded", int(by.n["order_line"]), got["lines"]),
        ("Units loaded", int(by.units["order_line"]), got["units"]),
        ("Order line value (GBP)", round(o("order_line"), 2), got["line_value"]),
        ("Charges value (GBP)", round(o("charge"), 2), got["charge_value"]),
        ("Stock adjustment units", int(by.units["stock_adjustment"]), got["adjust_units"]),
        ("Orders loaded", len(frames["orders"]), got["orders"]),
        ("Customers loaded", len(frames["customers"]), got["customers"]),
        ("Products loaded", len(frames["products"]), got["products"]),
        (f"Months with matching value (of {len(want_m)})", len(want_m), int((diff_m < 0.01).sum())),
        ("Order lines without a product", 0, got["orphans"]),
        ("SKUs differing only by case", 0, got["case_dupes"]),
        ("Orders with no lines or charges", 0, got["empty_orders"]),
    ]
    df = pd.DataFrame(checks, columns=["check", "expected", "actual"])
    df[["expected", "actual"]] = df[["expected", "actual"]].astype(float)
    df["difference"] = (df.actual - df.expected).round(2)
    df["passed"] = df.difference.abs() < 0.01
    return df
