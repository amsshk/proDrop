import unittest

from prodrop.order_payload import (
    OrderLine,
    OrderPayloadError,
    ShippingAddress,
    build_cj_order_payload,
    logistic_name_from_quote,
    merge_lines,
    normalise_country_code,
)


def dubai_address(**overrides):
    values = {
        "customer_name": "Fatima Hassan",
        "country_code": "AE",
        "address_line1": "Office 1204, Burj Gate Tower",
        "city": "Dubai",
        "phone": "+971500000000",
        "province": "Dubai",
        "postcode": "00000",
    }
    values.update(overrides)
    return ShippingAddress(**values)


class TestMergeLines(unittest.TestCase):
    def test_repeated_variant_is_merged_into_one_line(self):
        merged = merge_lines([
            OrderLine("VID-1", 1),
            OrderLine("VID-2", 3),
            OrderLine("VID-1", 2),
        ])
        self.assertEqual(
            [(line.vid, line.quantity) for line in merged],
            [("VID-1", 3), ("VID-2", 3)],
        )

    def test_zero_or_negative_quantity_is_rejected(self):
        with self.assertRaises(OrderPayloadError):
            merge_lines([OrderLine("VID-1", 0)])
        with self.assertRaises(OrderPayloadError):
            merge_lines([OrderLine("VID-1", -2)])

    def test_missing_variant_id_is_rejected(self):
        with self.assertRaises(OrderPayloadError):
            merge_lines([OrderLine("  ", 1)])


class TestCountryCode(unittest.TestCase):
    def test_lowercase_erpnext_code_is_upcased(self):
        self.assertEqual(normalise_country_code("ae"), "AE")

    def test_three_letter_code_is_rejected(self):
        with self.assertRaises(OrderPayloadError):
            normalise_country_code("UAE")

    def test_blank_code_is_rejected(self):
        with self.assertRaises(OrderPayloadError):
            normalise_country_code("")


class TestBuildPayload(unittest.TestCase):
    def test_payload_carries_the_required_cj_fields(self):
        payload = build_cj_order_payload(
            order_number="SAL-ORD-2026-00042",
            address=dubai_address(),
            lines=[OrderLine("VID-1", 2)],
            logistic_name="CJPacket Ordinary",
        )

        self.assertEqual(payload["orderNumber"], "SAL-ORD-2026-00042")
        self.assertEqual(payload["shippingCountryCode"], "AE")
        self.assertEqual(payload["shippingCity"], "Dubai")
        self.assertEqual(payload["shippingCustomerName"], "Fatima Hassan")
        self.assertEqual(payload["logisticName"], "CJPacket Ordinary")
        self.assertEqual(payload["fromCountryCode"], "CN")
        self.assertEqual(payload["products"], [{"vid": "VID-1", "quantity": 2}])

    def test_order_number_is_the_sales_order_name(self):
        # CJ rejects a repeated orderNumber, which is the second guard against
        # placing the same Sales Order twice.
        payload = build_cj_order_payload(
            order_number="SAL-ORD-2026-00042",
            address=dubai_address(),
            lines=[OrderLine("VID-1", 1)],
            logistic_name="CJPacket Ordinary",
        )
        self.assertEqual(payload["orderNumber"], "SAL-ORD-2026-00042")

    def test_blank_optional_fields_are_left_out(self):
        payload = build_cj_order_payload(
            order_number="SO-1",
            address=dubai_address(province="", postcode="", address_line2="", email=""),
            lines=[OrderLine("VID-1", 1)],
            logistic_name="CJPacket Ordinary",
        )
        for field in ("shippingProvince", "shippingZip", "shippingAddress2", "email", "remark"):
            self.assertNotIn(field, payload)

    def test_optional_fields_are_included_when_present(self):
        payload = build_cj_order_payload(
            order_number="SO-1",
            address=dubai_address(email="buyer@example.com", address_line2="Floor 12"),
            lines=[OrderLine("VID-1", 1)],
            logistic_name="CJPacket Ordinary",
            remark="ProDrop SO-1",
        )
        self.assertEqual(payload["email"], "buyer@example.com")
        self.assertEqual(payload["shippingAddress2"], "Floor 12")
        self.assertEqual(payload["shippingProvince"], "Dubai")
        self.assertEqual(payload["remark"], "ProDrop SO-1")

    def test_order_with_no_mapped_lines_is_rejected(self):
        with self.assertRaises(OrderPayloadError):
            build_cj_order_payload(
                order_number="SO-1",
                address=dubai_address(),
                lines=[],
                logistic_name="CJPacket Ordinary",
            )

    def test_missing_customer_details_are_rejected(self):
        for overrides in ({"customer_name": ""}, {"phone": ""}, {"address_line1": ""}, {"city": ""}):
            with self.subTest(**overrides):
                with self.assertRaises(OrderPayloadError):
                    build_cj_order_payload(
                        order_number="SO-1",
                        address=dubai_address(**overrides),
                        lines=[OrderLine("VID-1", 1)],
                        logistic_name="CJPacket Ordinary",
                    )

    def test_missing_logistics_method_is_rejected(self):
        with self.assertRaises(OrderPayloadError):
            build_cj_order_payload(
                order_number="SO-1",
                address=dubai_address(),
                lines=[OrderLine("VID-1", 1)],
                logistic_name="",
            )

    def test_duplicate_sales_order_rows_become_one_product_entry(self):
        payload = build_cj_order_payload(
            order_number="SO-1",
            address=dubai_address(),
            lines=[OrderLine("VID-9", 1), OrderLine("VID-9", 4)],
            logistic_name="CJPacket Ordinary",
        )
        self.assertEqual(payload["products"], [{"vid": "VID-9", "quantity": 5}])


class TestLogisticName(unittest.TestCase):
    def test_direct_field_is_preferred(self):
        row = {"logisticName": "CJPacket Ordinary", "option": {"enName": "Other"}}
        self.assertEqual(logistic_name_from_quote(row), "CJPacket Ordinary")

    def test_nested_option_name_is_the_fallback(self):
        self.assertEqual(logistic_name_from_quote({"option": {"enName": "CJ Packet"}}), "CJ Packet")

    def test_no_name_returns_none(self):
        self.assertIsNone(logistic_name_from_quote({}))
        self.assertIsNone(logistic_name_from_quote({"logisticName": "   "}))


if __name__ == "__main__":
    unittest.main()
