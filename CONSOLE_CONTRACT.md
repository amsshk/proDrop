# EzDevSoft admin console contract

One endpoint per product. The console reads; it never writes. Products never call
each other.

## The endpoint

Each product exposes a single read-only summary, reachable only by an
administrator of that product:

| Product     | Endpoint |
|-------------|----------|
| proDrop     | `GET /api/method/prodrop.console.summary` |
| ProAds      | to add |
| EzTrack     | to add |
| 888 Clinic  | to add |

## The response

```json
{
  "product": "proDrop",
  "generated_at": "2026-11-29T07:40:00",
  "status": "ok",
  "headline": "12 product(s) mapped, nothing waiting.",
  "metrics": [
    {"key": "supplier_orders_30d", "label": "Supplier orders placed (30 days)", "value": 12, "unit": "count"}
  ],
  "attention": [
    {"label": "Supplier orders failed", "count": 2}
  ]
}
```

- `status` is `ok`, `attention` or `off`. `off` means the product is installed but
  switched off, which is not a fault.
- `headline` is one sentence a person reads first.
- `metrics` is a flat list. The console draws whatever arrives, so a product can
  add a metric without the console being changed.
- `attention` is only what needs a human. Empty is the good case.

## Rules

1. **Read only.** The endpoint changes nothing. No writes, no third-party calls.
2. **Admin only.** Each product authenticates with its own administrator
   credentials. No shared login, no shared secret, no shared database.
3. **No cross-product knowledge.** A product reports on itself and nothing else.
   The console does the joining.
4. **Failure is local.** If one product is down or slow, its tile shows that and
   the others still render. The console is never on a product's critical path.
5. **Nothing client-facing.** The console is for the operator only.

## Adding a product

Implement the endpoint, return the shape above, require an admin credential, and
add the URL to the console. Nothing else in the product changes.
