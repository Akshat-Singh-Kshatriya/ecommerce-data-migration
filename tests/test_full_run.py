"""Checks on the finished migration of the real files. Run `python migrate.py run` first."""
import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).parents[1]
OUT, RAW = ROOT / "output", (ROOT / "data/raw").as_posix()
pytestmark = pytest.mark.skipif(not (OUT / "summary.json").exists(), reason="run migrate.py first")


def test_all_reconciliation_checks_passed():
    assert pd.read_csv(OUT / "reconciliation.csv").passed.all()


def test_overlap_value_matches_independent_sql_on_the_raw_files():
    # Recomputed with DuckDB straight from the raw files, sharing no code with the pipeline.
    n, v = duckdb.sql(f"""
        SELECT COUNT(*), ROUND(SUM(Quantity * Price), 2) FROM '{RAW}/orders_2009_2010.parquet'
        WHERE Invoice IN (SELECT Invoice FROM '{RAW}/orders_2010_2011.parquet')""").fetchall()[0]
    s = json.loads((OUT / "summary.json").read_text())
    assert (n, v) == (s["outcomes"]["file_overlap"], s["overlap_value_gbp"])


def test_outcomes_add_up_to_the_source():
    s = json.loads((OUT / "summary.json").read_text())
    assert sum(s["outcomes"].values()) == s["source_rows"]


def test_every_base_request_is_valid():
    reqs = [json.loads(x) for x in (OUT / "base_products.jsonl").read_text(encoding="utf-8").splitlines()]
    assert reqs and all(r["parameters"]["text_fields"]["name"] and min(r["parameters"]["prices"].values()) > 0 for r in reqs)
    assert len({r["parameters"]["sku"] for r in reqs}) == len(reqs)
