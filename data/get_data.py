"""Download the two real, openly licensed datasets and save them as raw client files.

1. Online Retail II (UCI, CC BY 4.0): every transaction of a UK online gift retailer,
   Dec 2009 to Dec 2011, delivered as two yearly sheets.
2. Open Beauty Facts (ODbL): real branded products with barcodes. We keep the UK rows
   and treat them as a supplier's product feed.

Nothing is cleaned here. Problems in the files are left for the migration tool to find.
"""
import io
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
DL, RAW = HERE / "downloads", HERE / "raw"
UCI_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
OBF_URL = "https://static.openbeautyfacts.org/data/en.openbeautyfacts.org.products.csv.gz"
OBF_COLS = ["code", "product_name", "generic_name", "quantity", "brands_tags", "categories_en",
            "labels_en", "stores", "countries_en", "created_datetime", "last_modified_datetime"]


def fetch(url, name):
    DL.mkdir(exist_ok=True)
    path = DL / name
    if not path.exists():
        print("downloading", url)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(path)
    return path


def main():
    RAW.mkdir(exist_ok=True)
    book = zipfile.ZipFile(fetch(UCI_URL, "online_retail_II.zip")).read("online_retail_II.xlsx")
    text = {c: str for c in ["Invoice", "StockCode", "Description", "Country"]}
    sheets = pd.read_excel(io.BytesIO(book), sheet_name=None, engine="calamine", dtype=text)
    for sheet, df in sheets.items():
        out = "orders_" + sheet.replace("Year ", "").replace("-", "_") + ".parquet"
        df.to_parquet(RAW / out, index=False)
        print(out, df.shape)

    obf = pd.read_csv(fetch(OBF_URL, "openbeautyfacts.csv.gz"), sep="\t", dtype=str,
                      quoting=3, on_bad_lines="skip", usecols=OBF_COLS)
    uk = obf[obf.countries_en.fillna("").str.contains("United Kingdom")][OBF_COLS]
    uk.to_parquet(RAW / "supplier_beauty_uk.parquet", index=False)
    print("supplier_beauty_uk.parquet", uk.shape)


if __name__ == "__main__":
    main()
