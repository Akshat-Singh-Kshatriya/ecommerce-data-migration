# Test checklist

## System tests (run 27 December 2026)

| # | Test | Expected | Actual | Result |
|---|---|---|---|---|
| 1 | Every source row has an outcome | 1,067,371 | 1,067,371 | Pass |
| 2 | Source value equals loaded, overlap and quarantined value | £19,287,250.57 | £19,287,250.57 | Pass |
| 3 | Order lines loaded | 1,033,123 | 1,033,123 | Pass |
| 4 | Order line value | £18,981,261.52 | £18,981,261.52 | Pass |
| 5 | Charges value | £75,911.18 | £75,911.18 | Pass |
| 6 | Orders loaded | 48,358 | 48,358 | Pass |
| 7 | Customers loaded | 5,940 | 5,940 | Pass |
| 8 | Products loaded | 6,526 | 6,526 | Pass |
| 9 | Months where the value matches | 25 | 25 | Pass |
| 10 | Order lines without a product | 0 | 0 | Pass |
| 11 | Overlap value, recalculated separately from the raw files | £377,488.45 | £377,488.45 | Pass |
| 12 | A failed load leaves the previous data in place | Unchanged | Unchanged | Pass |
| 13 | Same checks on PostgreSQL 16 | 14 of 14 | 14 of 14 | Pass |
| 14 | Automated tests | 29 pass | 29 pass | Pass |

All 14 reconciliation checks are in `output/reconciliation.csv`.

## Client acceptance tests

For the client to complete. These have not been carried out.

| # | Test | Result | Checked by | Date |
|---|---|---|---|---|
| A | Look up 10 best sellers and confirm the name and price | | | |
| B | Compare 5 invoices with the old system | | | |
| C | Compare one month's sales with the accounts | | | |
| D | Decide on each pair in "Possible duplicates" | | | |
| E | Answer the 5 questions in the requirements | | | |
