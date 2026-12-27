# Data migration and validation tool

Moves a retailer's order history and a supplier's product feed into a clean database, and proves nothing was lost.

## Results on the real files

- **1,067,371 order rows** checked, and each one has a recorded outcome.
- **£377,488.45 of sales** would have been counted twice. The two yearly files share 1,088 invoices.
- **14 of 14** reconciliation checks pass, on both SQLite and PostgreSQL 16.
- **1,065 of 2,852** supplier products were held back for missing names, missing brands or invalid barcodes.
- **174 codes** appeared in both upper and lower case, which would have created duplicate products.

## Set up

You need Python 3.12. In PowerShell:

```powershell
git clone https://github.com/Akshat-Singh-Kshatriya/ecommerce-data-migration.git
cd ecommerce-data-migration
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Run it

```powershell
python migrate.py suggest
python migrate.py approve --by "Your name"
python migrate.py run
streamlit run app.py
```

For PostgreSQL, add `--db "postgresql+psycopg://user@host/database"` to the `run` command. Use an empty database: each run replaces everything in the migration tables.

Tests: `python -m pytest`

## How it works

1. **Map columns.** The tool suggests which client column matches each target field, using both the column name and its values. The supplier's `quantity` column holds pack sizes such as "100 ml", so matching on names alone would load it as stock. Someone must approve the mapping before anything runs.
2. **Clean.** Each row becomes an order line, a charge, a stock adjustment, a file overlap, or a quarantined row with a reason.
3. **Load.** All tables load in one transaction. If anything fails, the previous data stays as it was.
4. **Reconcile.** Row counts, units and values are compared with the raw files, in total and for each of 25 months.
5. **Review.** The app lists the decisions only the client can make.

## Finding duplicate products

A model flags products that look like the same item under two SKUs. It learns from the client's own history, where one SKU was often typed with different names. On products it had not seen, 90.6% of the pairs it flagged were correct, and it found 49.2% of the known matches. Plain text similarity was 43.7% correct at the same level.

It misses about half, so it makes a review list and never merges anything itself. The test had four non-matches for every match; with more non-matches, fewer flagged pairs would be correct.

## Client documents

The client, "Willow & Wick Gifts", is a made-up name for the anonymous retailer in the data.

[Requirements](docs/1_requirements.md) · [Data mapping](docs/2_data_mapping.md) · [Test checklist](docs/3_test_checklist.md) · [Go-live and rollback plan](docs/4_go_live_plan.md) · [User guide](docs/5_user_guide.md) · [Training video script](docs/6_training_video_script.md)

## Data

| Data | Contents | Licence |
|---|---|---|
| [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), UCI | Every transaction of a UK online gift retailer, December 2009 to December 2011 | CC BY 4.0 |
| [Open Beauty Facts](https://world.openbeautyfacts.org/data) | UK beauty products with brands and barcodes | Open Database License (ODbL) |

The raw files are included. To download them again, run `python data/get_data.py`. `supplier_beauty_uk.parquet` and the files made from it stay under the ODbL.

Citation: Chen, D. (2019). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D

Related projects: [multi-channel-stock-sync](https://github.com/Akshat-Singh-Kshatriya/multi-channel-stock-sync) · [demand-forecast-reorder-planner](https://github.com/Akshat-Singh-Kshatriya/demand-forecast-reorder-planner)
