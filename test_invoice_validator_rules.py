import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import invoice_validator


class InvoiceValidatorRuleTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.history_patch = patch.object(
            invoice_validator,
            "HISTORY_PATH",
            Path(self.temp_dir.name) / "invoice_history.json",
        )
        self.history_patch.start()
        self.file_number = 0

    def tearDown(self):
        self.history_patch.stop()
        self.temp_dir.cleanup()

    def field(self, value, confidence="high"):
        return {"value": value, "confidence": confidence}

    def make_invoice(self):
        self.file_number += 1
        invoice = {
            "vendor_id": self.field("V001"),
            "vendor_name": self.field("Harbor Office Supply"),
            "invoice_number": self.field(f"NEW-{self.file_number}"),
            "po_number": self.field("PO-1002"),
            "subtotal": self.field(43200),
            "tax_amount": self.field(7776),
            "total_amount": self.field(50976),
            "bank_account": self.field("110000100001"),
            "ifsc_code": self.field("FCTN0001001"),
            "line_items": [
                {
                    "quantity": self.field(8),
                    "unit_price": self.field(5400),
                    "line_total": self.field(43200),
                    "tax_rate": self.field(18),
                }
            ],
            "has_conflicts": False,
        }
        return invoice

    def validate(self, invoice):
        self.file_number += 1
        file_id = f"rule-{self.file_number}"
        return invoice_validator.validate_invoice(
            invoice, f"{file_id}.pdf", file_id * 64
        )

    def check(self, result, name):
        return next(check for check in result["checks"] if check["name"] == name)

    def test_well_reconciled_invoice_with_matching_line_item_is_approved(self):
        result = self.validate(self.make_invoice())

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(self.check(result, "GST reconciliation")["outcome"], "pass")
        self.assertEqual(self.check(result, "Line items")["outcome"], "pass")

    def test_zero_and_negative_totals_require_review_with_reason(self):
        for total in (0, -1):
            with self.subTest(total=total):
                invoice = self.make_invoice()
                invoice["total_amount"] = self.field(total)
                invoice["subtotal"] = self.field(total - 7776)
                result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                amount_check = self.check(result, "Amount")
                self.assertEqual(amount_check["outcome"], "fail")
                self.assertIn("greater than zero", amount_check["detail"])

    def test_negative_total_cannot_reduce_a_later_po_balance(self):
        negative_invoice = self.make_invoice()
        negative_invoice["total_amount"] = self.field(-1)
        negative_invoice["subtotal"] = self.field(-7777)
        first_result = self.validate(negative_invoice)
        next_result = self.validate(self.make_invoice())

        self.assertEqual(first_result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(next_result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(
            self.check(next_result, "Purchase order balance")["outcome"], "uncertain"
        )

    def test_gst_reconciliation_accepts_amounts_that_round_to_same_cent(self):
        invoice = self.make_invoice()
        invoice["subtotal"] = self.field(Decimal("43200.004"))
        invoice["tax_amount"] = self.field(Decimal("7775.996"))

        result = self.validate(invoice)

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(self.check(result, "GST reconciliation")["outcome"], "pass")

    def test_gst_reconciliation_rejects_one_cent_difference(self):
        invoice = self.make_invoice()
        invoice["tax_amount"] = self.field(Decimal("7775.99"))

        result = self.validate(invoice)

        self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(self.check(result, "GST reconciliation")["outcome"], "fail")

    def test_missing_or_medium_confidence_gst_fields_require_review(self):
        cases = (
            ("missing subtotal", "subtotal", "missing"),
            ("missing tax amount", "tax_amount", "missing"),
            ("medium subtotal", "subtotal", Decimal("43200")),
            ("medium tax amount", "tax_amount", Decimal("7776")),
        )
        for label, field_name, value in cases:
            with self.subTest(case=label):
                invoice = self.make_invoice()
                if value == "missing":
                    invoice.pop(field_name)
                else:
                    invoice[field_name] = self.field(value, confidence="medium")

                result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                self.assertEqual(
                    self.check(result, "GST reconciliation")["outcome"], "uncertain"
                )

    def test_medium_confidence_total_cannot_be_approved(self):
        invoice = self.make_invoice()
        invoice["total_amount"] = self.field(50976, confidence="medium")

        result = self.validate(invoice)

        self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(self.check(result, "Amount")["outcome"], "uncertain")
        self.assertEqual(
            self.check(result, "GST reconciliation")["outcome"], "uncertain"
        )

    def test_line_item_mismatches_require_review(self):
        mutations = {
            "quantity": (9, None),
            "unit_price": (None, 5401),
            "line_total": (None, 43200.01),
            "tax_rate": (None, 18.01),
        }
        for label, (quantity, value) in mutations.items():
            with self.subTest(field=label):
                invoice = self.make_invoice()
                item = invoice["line_items"][0]
                if label == "quantity":
                    item["quantity"] = self.field(quantity)
                elif label == "unit_price":
                    item["unit_price"] = self.field(value)
                else:
                    item[label] = self.field(value)

                result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                self.assertEqual(self.check(result, "Line items")["outcome"], "fail")

    def test_line_item_currency_comparison_rounds_to_two_decimal_places(self):
        invoice = self.make_invoice()
        item = invoice["line_items"][0]
        item["unit_price"] = self.field(Decimal("5400.0004"))
        item["line_total"] = self.field(Decimal("43200.004"))

        result = self.validate(invoice)

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)

    def test_missing_optional_tax_rate_and_line_total_are_allowed(self):
        invoice = self.make_invoice()
        invoice["line_items"][0].pop("tax_rate")
        invoice["line_items"][0].pop("line_total")

        result = self.validate(invoice)

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)

    def test_multiple_matching_invoice_lines_aggregate_to_po_quantity_and_amount(self):
        invoice = self.make_invoice()
        invoice["line_items"] = [
            {
                "quantity": self.field(3),
                "unit_price": self.field(5400),
                "line_total": self.field(16200),
                "tax_rate": self.field(18),
            },
            {
                "quantity": self.field(5),
                "unit_price": self.field(5400),
                "line_total": self.field(27000),
                "tax_rate": self.field(18),
            },
        ]

        result = self.validate(invoice)

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(self.check(result, "Line items")["outcome"], "pass")

    def test_missing_required_line_values_and_malformed_structures_require_review(self):
        cases = (
            [],
            "not a list",
            [{"unit_price": self.field(5400)}],
            [{"quantity": self.field("not numeric"), "unit_price": self.field(5400)}],
            [{"quantity": self.field(8), "unit_price": self.field(5400)}, None],
        )
        for line_items in cases:
            with self.subTest(line_items=line_items):
                invoice = self.make_invoice()
                invoice["line_items"] = line_items

                result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                self.assertEqual(
                    self.check(result, "Line items")["outcome"], "uncertain"
                )

    def test_medium_confidence_line_item_values_require_review(self):
        for key in ("quantity", "unit_price", "tax_rate", "line_total"):
            with self.subTest(field=key):
                invoice = self.make_invoice()
                item = invoice["line_items"][0]
                item[key] = self.field(item[key]["value"], confidence="medium")

                result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                self.assertEqual(
                    self.check(result, "Line items")["outcome"], "uncertain"
                )

    def test_missing_purchase_order_quantity_or_unit_price_requires_review(self):
        for key in ("quantity", "unit_price"):
            with self.subTest(field=key):
                invoice = self.make_invoice()
                purchase_orders = [
                    dict(row) for row in invoice_validator._load_purchase_orders()
                ]
                next(row for row in purchase_orders if row["po_number"] == "PO-1002")[
                    key
                ] = None
                with patch.object(
                    invoice_validator,
                    "_load_purchase_orders",
                    return_value=purchase_orders,
                ):
                    result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                self.assertEqual(
                    self.check(result, "Line items")["outcome"], "uncertain"
                )

    def test_non_finite_and_malformed_financial_values_require_review(self):
        for value in (Decimal("NaN"), "12oops"):
            with self.subTest(value=value):
                invoice = self.make_invoice()
                invoice["subtotal"] = self.field(value)

                result = self.validate(invoice)

                self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
                self.assertEqual(
                    self.check(result, "GST reconciliation")["outcome"], "uncertain"
                )


if __name__ == "__main__":
    unittest.main()
