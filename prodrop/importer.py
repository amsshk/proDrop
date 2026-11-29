"""Imports a CJ variant into ERPNext as an Item, and records the CJ mapping.

This is the step that was missing: the catalogue could search CJ and the pricing
engine could approve a price, but nothing created the Item that both rely on.

Items are created as non-stock. proDrop never holds inventory, so ERPNext should
not expect stock levels for these products.
"""

import frappe
from frappe.utils import flt, now_datetime

from prodrop.catalogue import _get_cj_client

DEFAULT_ITEM_GROUP = "Products"


def _pick(row: dict, *names):
    """First non-empty value among several possible CJ field names."""
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def _find_variant(client, pid: str, vid: str) -> dict:
    variants = client.list_variants(pid) or []
    for variant in variants:
        if str(_pick(variant, "vid", "variantId") or "") == str(vid):
            return variant
    frappe.throw(f"CJ variant {vid} was not found on product {pid}.")


def _item_group(item_group=None) -> str:
    if item_group and frappe.db.exists("Item Group", item_group):
        return item_group
    if frappe.db.exists("Item Group", DEFAULT_ITEM_GROUP):
        return DEFAULT_ITEM_GROUP
    group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    if not group:
        frappe.throw("No Item Group exists. Create one before importing products.")
    return group


@frappe.whitelist()
def import_cj_product(pid, vid, item_group=None, item_code=None, request_price=0, category=None):
    """Create (or reuse) an ERPNext Item for one CJ variant and map it.

    Does not set a selling price. Pass request_price=1 to raise a ProDrop Price
    Approval instead, so pricing still goes through review.
    """
    frappe.only_for("System Manager")

    pid = str(pid or "").strip()
    vid = str(vid or "").strip()
    if not pid or not vid:
        frappe.throw("Both a CJ product id and variant id are required.")

    existing_map = frappe.db.get_value(
        "ProDrop Product Map", {"cj_vid": vid}, ["name", "item_code"], as_dict=True
    )
    if existing_map:
        return {
            "item_code": existing_map.item_code,
            "product_map": existing_map.name,
            "created": False,
            "message": f"CJ variant {vid} is already mapped to Item {existing_map.item_code}.",
        }

    client = _get_cj_client()
    variant = _find_variant(client, pid, vid)

    cost_usd = flt(_pick(variant, "variantSellPrice", "variantSugSellPrice") or 0)
    sku = _pick(variant, "variantSku", "variantStandard")
    name = _pick(variant, "variantNameEn", "variantName", "variantKey") or f"CJ {vid}"
    weight = flt(_pick(variant, "variantWeight", "variantVolume") or 0) or 50.0

    code = str(item_code or sku or f"CJ-{vid}").strip()[:140]

    if frappe.db.exists("Item", code):
        item_name = code
    else:
        item = frappe.get_doc({
            "doctype": "Item",
            "item_code": code,
            "item_name": str(name)[:140],
            "description": str(name),
            "item_group": _item_group(item_group),
            "stock_uom": "Nos",
            "is_stock_item": 0,
            "is_purchase_item": 1,
            "is_sales_item": 1,
            "include_item_in_manufacturing": 0,
        })
        item.insert()
        item_name = item.name

    product_map = frappe.get_doc({
        "doctype": "ProDrop Product Map",
        "item_code": item_name,
        "cj_pid": pid,
        "cj_vid": vid,
        "variant_name": str(name)[:140],
        "cj_sku": str(sku)[:140] if sku else None,
        "supplier_cost_usd": cost_usd,
        "weight_g": weight,
        "enabled": 1,
        "last_synced": now_datetime(),
    })
    product_map.insert()

    result = {
        "item_code": item_name,
        "product_map": product_map.name,
        "supplier_cost_usd": cost_usd,
        "created": True,
    }

    if int(request_price or 0):
        from prodrop.pricing import request_price_approval

        result["price_approval"] = request_price_approval(
            supplier_cost=cost_usd,
            product_name=str(name)[:140],
            cj_product_id=pid,
            cj_variant_id=vid,
            category=category,
            item_code=item_name,
        )

    return result


@frappe.whitelist()
def refresh_supplier_cost(product_map):
    """Re-read the CJ variant price for one mapped product. Changes no selling price."""
    frappe.only_for("System Manager")

    doc = frappe.get_doc("ProDrop Product Map", product_map)
    variant = _find_variant(_get_cj_client(), doc.cj_pid, doc.cj_vid)
    cost_usd = flt(_pick(variant, "variantSellPrice", "variantSugSellPrice") or 0)

    previous = flt(doc.supplier_cost_usd)
    doc.supplier_cost_usd = cost_usd
    doc.last_synced = now_datetime()
    doc.save()

    return {
        "product_map": doc.name,
        "previous_cost_usd": previous,
        "supplier_cost_usd": cost_usd,
        "changed": round(previous, 4) != round(cost_usd, 4),
    }
