# Data mapping

## Orders (`orders_2009_2010`, `orders_2010_2011`)

| Client column | Target field | Change made |
|---|---|---|
| Invoice | `orders.order_no` | Spaces removed. A leading "C" means a credit note |
| StockCode | `order_lines.sku` | Upper case. Codes such as POST or AMAZONFEE go to `charges` |
| Description | `products.name` | Extra spaces removed. The most used name is kept |
| Quantity | `order_lines.qty` | Negative for returns |
| InvoiceDate | `orders.order_date` | Earliest time on the invoice |
| Price | `order_lines.unit_price` | None. Product price is the median of its last 20 sales |
| Customer ID | `customers.customer_id` | Blank becomes a guest order |
| Country | `orders.country_code` | Converted to a two-letter code, such as EIRE to IE |

## Supplier products (`supplier_beauty_uk`)

| Supplier column | Target field | Change made |
|---|---|---|
| code | `products.ean` | Check digit tested. The SKU becomes `BTY-` plus the barcode |
| product_name | `products.name` | Extra spaces removed |
| brands_tags | `products.brand` | First brand only, such as `xx:childs-farm` to Childs Farm |
| quantity | `products.pack_size` | This is pack size, **not stock** |
| categories_en | `products.category` | First category only |

## Base.com fields

`output/base_products.jsonl` holds one `addInventoryProduct` request for each product that is ready. Nothing is sent.

| Our field | Base.com field |
|---|---|
| `sku` | `sku` (up to 50 characters) |
| `ean` | `ean` (up to 32 characters) |
| `name` | `text_fields.name` |
| `price` | `prices`, by price group ID |
| 20% UK VAT (to confirm) | `tax_rate` |

Before sending, replace the placeholder catalogue ID and price group ID (both 0) with the client's own.
