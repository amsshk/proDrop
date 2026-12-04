# proDrop

Automated dropshipping for ERPNext, built as a Frappe app.

Part of the EzDevSoft stack: it sits next to the PROXC brand app (`proxc`), ProAds (ads) and EzTrack (delivery tracking).

## Status

Working today:

- `prodrop/trends.py` — product scoring, with tests.
- `prodrop/catalogue.py` — read-only CJ product, variant and stock lookups.
- `prodrop/pricing.py` — cost-plus pricing with a Price Approval step before any Item Price changes.
- `prodrop/analysis.py`, `prodrop/profit.py` — landed cost and margin checks that create Pending recommendations only.
- `prodrop/importer.py` — imports a CJ variant as a non-stock ERPNext Item and records the mapping.
- `prodrop/orders.py` — places the CJ order for a submitted Sales Order, once per Sales Order.

Not wired yet: `prodrop/tasks.py` stock sync and trend refresh are still placeholders, and their schedules stay off.

Two things are deliberately manual: paying CJ (orders are created unpaid, and CJ does not ship until paid) and approving every price and recommendation.

## Order flow

1. Find a product with `catalogue.search_products`.
2. Import it with `importer.import_cj_product(pid, vid)`. This creates the Item and a ProDrop Product Map row. Pass `request_price=1` to raise a Price Approval at the same time.
3. Approve the price. Only then does an Item Price exist.
4. A submitted Sales Order triggers `orders.on_sales_order_submit`, which queues the CJ order in the background.
5. ProDrop Supplier Order records the CJ order id, the payload that was sent, and CJ's status.
6. Pay the order in CJ. It ships after that.

Nothing in step 4 happens until **Place CJ orders when a Sales Order is submitted** is ticked in CJ Settings. Until then, place orders by hand with `orders.place_supplier_order_now`.

### Placing the same order twice

Two guards, both needed:

- ProDrop Supplier Order is named after the Sales Order, so the database refuses a second row.
- CJ rejects a repeated `orderNumber`, which is the Sales Order name.

A row that ends in `Failed` can be retried with `orders.retry_supplier_order`. A row that already carries a CJ order id is never retried.

## Install

```bash
bench get-app https://github.com/amsshk/proDrop.git
bench --site your-site install-app prodrop
```

Requires ERPNext on Frappe v16.

Then in CJ Settings: paste the API key, set **Default Logistics Method** to the name CJ shows for your route (for example `CJPacket Ordinary`), and leave automatic placement off until a manual order has worked end to end.

## Tests

The pure modules need no bench:

```bash
python -m unittest discover -s tests -t .
```

Covered: trend scoring, profit and margin rules, freight quote parsing, CJ order payload building.

## License

MIT
