# Requirements: Willow & Wick Gifts

*The client is fictional. The data and the problems found in it are real.*

## Goal

Move two years of orders and the product catalogue into Base.com, add a new beauty range from a supplier feed, and go live without losing or double-counting any sales.

## Current situation

- Orders are exported once a year into a spreadsheet.
- Postage, bank charges and stock corrections are entered as if they were products.
- Staff type product names by hand, so 596 SKUs have more than one name.

## In scope

| # | Requirement | Accepted when |
|---|---|---|
| R1 | Load all orders from both yearly files | Every source row has a recorded outcome |
| R2 | Count each invoice once | Sales value matches the source for every month |
| R3 | One record for each product | No two SKUs differ only by upper and lower case |
| R4 | Keep fees and postage out of the catalogue | Charges are in their own table |
| R5 | Only accept supplier products with a valid barcode, name and brand | Rejected rows are listed with a reason |
| R6 | Repeatable load | A second run gives the same result, and a failed run changes nothing |
| R7 | Staff can check the result without technical help | The review app covers every issue |

## Out of scope

Customer names and addresses (not in the export), product photos, and live stock levels (count these on go-live day).

## Questions for the client

1. 11,812 lines repeat another line on the same invoice (£54,228). Are they real repeat sales? We loaded them for now.
2. 227,214 rows have no customer ID (£2,569,367). Is guest checkout expected?
3. Which countries should "European Community", "West Indies" and "Unspecified" be?
4. Are the listed prices with or without VAT? Base.com expects prices that include it.
5. The beauty products have no prices. Who will supply them? They stay as drafts until then.
