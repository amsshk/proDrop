"""Sales Order to CJ supplier order.

Three rules shape this file:

1. Placing the supplier order must never break the Sales Order. The work runs in a
   background job after the submit has committed.
2. The same Sales Order must never produce two CJ orders. ProDrop Supplier Order is
   named after the Sales Order, so the database refuses a second row, and CJ also
   rejects a repeated orderNumber.
3. Nothing is paid automatically. CJ creates the order unpaid and does not ship
   until someone pays it.
"""

import json

import frappe
from frappe.utils import flt, now_datetime

from prodrop.order_payload import (
    OrderLine,
    OrderPayloadError,
    ShippingAddress,
    build_cj_order_payload,
    logistic_name_from_quote,
)
from prodrop.suppliers.cj import CJClient, CJError
from prodrop.suppliers.cj_freight import build_tip_request

FREIGHT_PATH = "/logistic/freightCalculateTip"

PLACING = "Placing"
PLACED = "Placed Unpaid"
FAILED = "Failed"


def _settings():
    return frappe.get_cached_doc("CJ Settings")


def _client(settings=None) -> CJClient:
    settings = settings or _settings()
    api_key = settings.get_password("api_key")
    if not api_key:
        frappe.throw("CJ API Key is missing in CJ Settings.")
    platform_token = settings.get_password("platform_token", raise_exception=False) or None
    return CJClient(api_key, platform_token)


def on_sales_order_submit(doc, method=None):
    """Hooked to Sales Order on_submit. Does nothing unless switched on in CJ Settings."""
    settings = _settings()
    if not settings.enabled or not settings.get("auto_place_supplier_orders"):
        return
    if not _mapped_lines(doc, strict=False):
        return

    frappe.enqueue(
        "prodrop.orders.place_supplier_order",
        queue="long",
        enqueue_after_commit=True,
        sales_order=doc.name,
    )


def _mapped_lines(sales_order_doc, strict=True) -> list[OrderLine]:
    """Sales Order items turned into CJ lines, via ProDrop Product Map."""
    lines, unmapped = [], []
    for item in sales_order_doc.items:
        row = frappe.db.get_value(
            "ProDrop Product Map",
            {"item_code": item.item_code, "enabled": 1},
            ["cj_vid"],
            as_dict=True,
        )
        if not row:
            unmapped.append(item.item_code)
            continue
        lines.append(OrderLine(vid=row.cj_vid, quantity=int(flt(item.qty) or 0)))

    if unmapped and strict:
        frappe.throw(
            "These items are not mapped to a CJ variant: " + ", ".join(sorted(set(unmapped)))
        )
    return lines


def _country_code(country_name: str) -> str:
    code = frappe.db.get_value("Country", country_name, "code")
    if not code:
        frappe.throw(
            f"Country {country_name!r} has no ISO code in ERPNext. "
            "Set it on the Country record before placing supplier orders."
        )
    return str(code).upper()


def _address_for(sales_order_doc) -> ShippingAddress:
    address_name = sales_order_doc.get("shipping_address_name") or sales_order_doc.get("customer_address")
    if not address_name:
        frappe.throw("The Sales Order has no shipping address.")

    address = frappe.get_doc("Address", address_name)
    return ShippingAddress(
        customer_name=sales_order_doc.get("customer_name") or sales_order_doc.get("customer"),
        country_code=_country_code(address.country),
        address_line1=address.address_line1,
        address_line2=address.get("address_line2") or "",
        city=address.city,
        province=address.get("state") or "",
        postcode=address.get("pincode") or "",
        phone=address.get("phone") or sales_order_doc.get("contact_mobile") or "",
        email=address.get("email_id") or sales_order_doc.get("contact_email") or "",
    )


def _total_weight_g(lines: list[OrderLine]) -> float:
    total = 0.0
    for line in lines:
        weight = flt(frappe.db.get_value("ProDrop Product Map", {"cj_vid": line.vid}, "weight_g"))
        total += (weight or 50.0) * line.quantity
    return total or 50.0


def _logistics(client, settings, lines: list[OrderLine], destination: str) -> tuple[str, float]:
    """Return (logistic_name, quoted_shipping_usd).

    The configured name wins, so order placement stays predictable. A quote is only
    requested to discover a name when none is configured, and its cost is recorded
    for reference: CJ's own order total is what you actually pay.
    """
    configured = (settings.get("default_logistic_name") or "").strip()
    quoted_cost = 0.0

    try:
        body = build_tip_request(
            lines[0].vid,
            weight_g=_total_weight_g(lines),
            dest_country=destination,
            quantity=lines[0].quantity,
            src_country=(settings.get("from_country_code") or "CN"),
        )
        rows = client._request("POST", FREIGHT_PATH, json=body) or []
        if rows:
            quoted_cost = flt(rows[0].get("totalPostageFee") or rows[0].get("discountFee") or 0)
            if not configured:
                configured = logistic_name_from_quote(rows[0]) or ""
    except Exception:
        frappe.log_error(frappe.get_traceback(), "proDrop logistics lookup")

    if not configured:
        frappe.throw(
            "No logistics method available. Set Default Logistics Method in CJ Settings "
            "to the name CJ shows for this route."
        )
    return configured, quoted_cost


def _reserve(sales_order: str):
    """Claim the right to place this order, or return None if it is already claimed.

    The unique name is the lock. A Failed row may be retried; anything else is left alone.
    """
    try:
        doc = frappe.get_doc({
            "doctype": "ProDrop Supplier Order",
            "sales_order": sales_order,
            "status": PLACING,
            "attempts": 1,
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()
        return doc
    except frappe.DuplicateEntryError:
        frappe.db.rollback()
        existing = frappe.get_doc("ProDrop Supplier Order", sales_order)
        if existing.status != FAILED or existing.cj_order_id:
            return None
        existing.status = PLACING
        existing.attempts = (existing.attempts or 0) + 1
        existing.save(ignore_permissions=True)
        frappe.db.commit()
        return existing


def place_supplier_order(sales_order: str):
    """Place one CJ order for a submitted Sales Order. Safe to call twice."""
    record = _reserve(sales_order)
    if record is None:
        return {"sales_order": sales_order, "skipped": "A supplier order already exists."}

    try:
        settings = _settings()
        if not settings.enabled:
            raise CJError("CJ integration is disabled in CJ Settings.")

        sales_order_doc = frappe.get_doc("Sales Order", sales_order)
        if sales_order_doc.docstatus != 1:
            raise CJError("The Sales Order is not submitted.")

        lines = _mapped_lines(sales_order_doc)
        address = _address_for(sales_order_doc)
        client = _client(settings)
        logistic_name, quoted_shipping = _logistics(client, settings, lines, address.country_code)

        payload = build_cj_order_payload(
            order_number=sales_order,
            address=address,
            lines=lines,
            logistic_name=logistic_name,
            from_country_code=(settings.get("from_country_code") or "CN"),
            remark=f"ProDrop {sales_order}",
        )

        record.db_set("request_payload", json.dumps(payload, indent=1), update_modified=False)
        record.db_set("logistic_name", logistic_name, update_modified=False)
        frappe.db.commit()

        cj_order_id = client.place_order(payload)
        if not cj_order_id:
            raise CJError("CJ accepted the request but returned no order id.")

        supplier_cost = sum(
            flt(frappe.db.get_value("ProDrop Product Map", {"cj_vid": line.vid}, "supplier_cost_usd"))
            * line.quantity
            for line in lines
        )

        record.status = PLACED
        record.cj_order_id = cj_order_id
        record.cj_order_status = "CREATED"
        record.placed_at = now_datetime()
        record.shipping_cost_usd = quoted_shipping
        record.supplier_cost_usd = supplier_cost
        record.last_error = None
        record.save(ignore_permissions=True)
        frappe.db.commit()

        return {"sales_order": sales_order, "cj_order_id": cj_order_id, "status": PLACED}

    except Exception as exception:
        frappe.db.rollback()
        message = str(exception)
        if isinstance(exception, OrderPayloadError):
            message = f"Order data incomplete: {message}"
        frappe.db.set_value(
            "ProDrop Supplier Order",
            sales_order,
            {"status": FAILED, "last_error": message[:500]},
            update_modified=False,
        )
        frappe.db.commit()
        frappe.log_error(frappe.get_traceback(), f"proDrop supplier order {sales_order}")
        return {"sales_order": sales_order, "status": FAILED, "error": message}


@frappe.whitelist()
def retry_supplier_order(sales_order):
    """Retry a failed supplier order by hand. Does nothing if one was already placed."""
    frappe.only_for("System Manager")
    return place_supplier_order(str(sales_order))


@frappe.whitelist()
def place_supplier_order_now(sales_order):
    """Place the supplier order for a Sales Order on demand, without the hook."""
    frappe.only_for("System Manager")
    return place_supplier_order(str(sales_order))


def sync_supplier_order_status():
    """Refresh CJ status and tracking for orders that are not finished. Read-only at CJ."""
    settings = _settings()
    if not settings.enabled:
        return 0

    open_orders = frappe.get_all(
        "ProDrop Supplier Order",
        filters={"status": PLACED, "cj_order_id": ["!=", ""]},
        fields=["name", "cj_order_id"],
        limit=100,
    )
    if not open_orders:
        return 0

    client = _client(settings)
    updated = 0
    for row in open_orders:
        try:
            detail = client.get_order(row.cj_order_id) or {}
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"proDrop status sync {row.name}")
            continue

        values = {}
        status = detail.get("orderStatus") or detail.get("status")
        if status:
            values["cj_order_status"] = str(status)
        tracking = detail.get("trackNumber") or detail.get("trackingNumber")
        if tracking:
            values["tracking_number"] = str(tracking)
        if values:
            frappe.db.set_value("ProDrop Supplier Order", row.name, values, update_modified=False)
            updated += 1

    frappe.db.commit()
    return updated
