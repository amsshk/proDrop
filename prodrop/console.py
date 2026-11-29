"""One read-only summary of this product, for the EzDevSoft admin console.

The contract every EzDevSoft product implements is deliberately small, so the
console can draw any of them without knowing what the product does:

    {
      "product": "proDrop",
      "generated_at": "2026-11-29T07:40:00",
      "status": "ok" | "attention" | "off",
      "headline": "short sentence a human reads first",
      "metrics": [{"key", "label", "value", "unit"}],
      "attention": [{"label", "count"}]
    }

Rules this file keeps to:

- Read only. Nothing here writes, places orders, changes prices or calls CJ.
- Admin only. System Manager, like the rest of proDrop.
- No knowledge of any other product. The console does the joining, not proDrop.
"""

import frappe
from frappe.utils import add_days, now_datetime

PRODUCT = "proDrop"


def _count(doctype, filters=None):
    try:
        return frappe.db.count(doctype, filters or {})
    except Exception:
        return 0


def _metric(key, label, value, unit="count"):
    return {"key": key, "label": label, "value": value, "unit": unit}


@frappe.whitelist()
def summary():
    """Summary of proDrop for the admin console. Authenticate as a System Manager."""
    frappe.only_for("System Manager")

    thirty_days_ago = add_days(now_datetime(), -30)

    cj_enabled = bool(frappe.db.get_single_value("CJ Settings", "enabled"))
    auto_orders = bool(frappe.db.get_single_value("CJ Settings", "auto_place_supplier_orders"))

    mapped_products = _count("ProDrop Product Map", {"enabled": 1})
    placed_30d = _count(
        "ProDrop Supplier Order",
        {"status": "Placed Unpaid", "placed_at": [">=", thirty_days_ago]},
    )
    failed = _count("ProDrop Supplier Order", {"status": "Failed"})
    unpaid = _count("ProDrop Supplier Order", {"status": "Placed Unpaid", "cj_order_status": ["in", ["CREATED", "UNPAID"]]})
    pending_recommendations = _count("ProDrop Recommendation", {"status": "Pending"})
    pending_prices = _count("ProDrop Price Approval", {"status": "Pending"})

    attention = []
    if failed:
        attention.append({"label": "Supplier orders failed", "count": failed})
    if unpaid:
        attention.append({"label": "CJ orders awaiting payment", "count": unpaid})
    if pending_prices:
        attention.append({"label": "Prices awaiting approval", "count": pending_prices})
    if pending_recommendations:
        attention.append({"label": "Recommendations awaiting review", "count": pending_recommendations})

    if not cj_enabled:
        status = "off"
        headline = "CJ integration is switched off."
    elif attention:
        status = "attention"
        headline = f"{len(attention)} thing(s) need you."
    else:
        status = "ok"
        headline = f"{mapped_products} product(s) mapped, nothing waiting."

    return {
        "product": PRODUCT,
        "generated_at": now_datetime().isoformat(),
        "status": status,
        "headline": headline,
        "metrics": [
            _metric("mapped_products", "Products mapped to CJ", mapped_products),
            _metric("supplier_orders_30d", "Supplier orders placed (30 days)", placed_30d),
            _metric("orders_awaiting_payment", "CJ orders awaiting payment", unpaid),
            _metric("failed_supplier_orders", "Failed supplier orders", failed),
            _metric("pending_price_approvals", "Prices awaiting approval", pending_prices),
            _metric("pending_recommendations", "Recommendations awaiting review", pending_recommendations),
            _metric("automatic_placement", "Automatic order placement", "on" if auto_orders else "off", "state"),
        ],
        "attention": attention,
    }
