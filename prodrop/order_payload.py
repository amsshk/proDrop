"""Builds the CJ order payload. Pure Python: no frappe, no network, so it is unit tested.

Field names follow CJ's Create Order V2 docs (developers.cjdropshipping.com).
Confirm them on your first live call; CJ renames fields from time to time.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ShippingAddress:
    customer_name: str
    country_code: str  # ISO 3166-1 alpha-2, e.g. "AE"
    address_line1: str
    city: str
    phone: str
    province: str = ""
    address_line2: str = ""
    postcode: str = ""
    email: str = ""


@dataclass(frozen=True)
class OrderLine:
    vid: str
    quantity: int


class OrderPayloadError(ValueError):
    """The order cannot be sent to CJ. The message is shown to the operator."""


def merge_lines(lines: list[OrderLine]) -> list[OrderLine]:
    """Combine lines that share a variant id, keeping first-seen order.

    Two Sales Order rows for the same variant must become one CJ product entry,
    otherwise CJ can treat them as separate items on the same order.
    """
    totals: dict[str, int] = {}
    for line in lines:
        vid = (line.vid or "").strip()
        if not vid:
            raise OrderPayloadError("A line has no CJ variant id.")
        quantity = int(line.quantity)
        if quantity <= 0:
            raise OrderPayloadError(f"Quantity for variant {vid} must be greater than 0.")
        totals[vid] = totals.get(vid, 0) + quantity
    return [OrderLine(vid=vid, quantity=quantity) for vid, quantity in totals.items()]


def _require(value: Optional[str], label: str) -> str:
    text = (value or "").strip()
    if not text:
        raise OrderPayloadError(f"{label} is required to place a CJ order.")
    return text


def normalise_country_code(code: Optional[str]) -> str:
    """CJ expects a two-letter uppercase country code."""
    text = _require(code, "Shipping country code")
    text = text.strip().upper()
    if len(text) != 2 or not text.isalpha():
        raise OrderPayloadError(
            f"Shipping country code must be two letters, got {text!r}. "
            "Set the ISO code on the Country record in ERPNext."
        )
    return text


def build_cj_order_payload(order_number: str, address: ShippingAddress,
                           lines: list[OrderLine], logistic_name: str,
                           from_country_code: str = "CN",
                           remark: str = "") -> dict:
    """Payload for /shopping/order/createOrderV2.

    order_number is the Sales Order name. CJ rejects a repeated orderNumber, which
    is a second layer of protection against placing the same order twice.
    """
    if not lines:
        raise OrderPayloadError("The order has no items mapped to CJ variants.")

    payload = {
        "orderNumber": _require(order_number, "Order number"),
        "shippingCustomerName": _require(address.customer_name, "Customer name"),
        "shippingCountryCode": normalise_country_code(address.country_code),
        "shippingAddress": _require(address.address_line1, "Shipping address"),
        "shippingCity": _require(address.city, "Shipping city"),
        "shippingPhone": _require(address.phone, "Shipping phone"),
        "fromCountryCode": normalise_country_code(from_country_code),
        "logisticName": _require(logistic_name, "Logistics method"),
        "products": [{"vid": line.vid, "quantity": line.quantity} for line in merge_lines(lines)],
    }

    optional = {
        "shippingProvince": address.province,
        "shippingAddress2": address.address_line2,
        "shippingZip": address.postcode,
        "email": address.email,
        "remark": remark,
    }
    for key, value in optional.items():
        text = (value or "").strip()
        if text:
            payload[key] = text

    return payload


def logistic_name_from_quote(quote_row: dict) -> Optional[str]:
    """Logistics name for an order, read from a freight quote row.

    CJ has used both logisticName and option.enName in freight responses, so check
    both. Returns None when neither is present, and the caller falls back to the
    name configured in CJ Settings.
    """
    direct = (quote_row.get("logisticName") or "").strip()
    if direct:
        return direct
    nested = ((quote_row.get("option") or {}).get("enName") or "").strip()
    return nested or None
