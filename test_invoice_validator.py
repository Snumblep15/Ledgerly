import json
import tempfile
import unittest
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from unittest.mock import patch

import invoice_validator


class InvoiceValidatorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.history_path = Path(self.temp_dir.name) / "invoice_history.json"
        self.history_path_patch = patch.object(
            invoice_validator, "HISTORY_PATH", self.history_path
        )
        self.history_path_patch.start()

    def tearDown(self):
        self.history_path_patch.stop()
        self.temp_dir.cleanup()

    def validate(self, invoice, file_id):
        return invoice_validator.validate_invoice(
            invoice,
            file_name=f"{file_id}.pdf",
            file_sha256=file_id * 64,
        )

    def make_invoice(
        self,
        invoice_number="INV-1002-01",
        po_number="PO-1002",
        total=50976,
        vendor_id="V001",
        vendor_name="Harbor Office Supply",
    ):
        if total is None:
            subtotal = None
            tax_amount = None
        else:
            total_decimal = Decimal(str(total))
            subtotal = (total_decimal / Decimal("1.18")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            tax_amount = total_decimal - subtotal

        values = {
            "vendor_id": vendor_id,
            "vendor_name": vendor_name,
            "invoice_number": invoice_number,
            "po_number": po_number,
            "subtotal": subtotal,
            "tax_amount": tax_amount,
            "total_amount": total,
            "bank_account": "110000100001",
            "ifsc_code": "FCTN0001001",
        }
        invoice = {
            key: {"value": value, "confidence": "high"}
            for key, value in values.items()
        }
        invoice["line_items"] = [
            {
                "quantity": {"value": 8, "confidence": "high"},
                "unit_price": {"value": 5400, "confidence": "high"},
                "line_total": {"value": 43200, "confidence": "high"},
                "tax_rate": {"value": 18, "confidence": "high"},
            }
        ]
        invoice["has_conflicts"] = False
        return invoice

    def check(self, result, name):
        return next(item for item in result["checks"] if item["name"] == name)

    def stored_record(self):
        history = json.loads(self.history_path.read_text(encoding="utf-8"))
        return history["invoices"][0]

    def test_approved_history_persists_successful_validation_checks(self):
        result = self.validate(self.make_invoice(), "approved-checks")
        record = self.stored_record()

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(record["checks"], result["checks"])
        self.assertEqual(record["reasons"], [])
        self.assertTrue(all(check["outcome"] == "pass" for check in record["checks"]))

    def test_pending_history_persists_exception_reasons_and_checks(self):
        invoice = self.make_invoice()
        invoice["bank_account"]["value"] = "999999"

        result = self.validate(invoice, "pending-checks")
        record = self.stored_record()

        self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(record["checks"], result["checks"])
        self.assertEqual(record["reasons"], result["reasons"])
        self.assertTrue(record["reasons"])

    def test_rejected_history_persists_exception_reasons_and_checks(self):
        vendors = [dict(vendor) for vendor in invoice_validator._load_vendors()]
        vendors[0]["status"] = "inactive"
        with patch.object(invoice_validator, "_load_vendors", return_value=vendors):
            result = self.validate(self.make_invoice(), "rejected-checks")

        record = self.stored_record()
        self.assertEqual(result["decision"], invoice_validator.DECISION_REJECTED)
        self.assertEqual(record["checks"], result["checks"])
        self.assertEqual(record["reasons"], result["reasons"])
        self.assertTrue(record["reasons"])

    def test_approved_vendor_and_valid_po(self):
        result = self.validate(self.make_invoice(), "a")

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)
        self.assertTrue(result["recorded"])

    def test_unapproved_vendor_is_rejected(self):
        vendors = [dict(vendor) for vendor in invoice_validator._load_vendors()]
        vendors[0]["status"] = "inactive"
        with patch.object(invoice_validator, "_load_vendors", return_value=vendors):
            result = self.validate(self.make_invoice(), "b")

        self.assertEqual(result["decision"], invoice_validator.DECISION_REJECTED)
        self.assertEqual(self.check(result, "Vendor")["outcome"], "fail")

    def test_po_belonging_to_different_vendor_is_rejected(self):
        invoice = self.make_invoice(po_number="PO-1003")

        result = self.validate(invoice, "c")

        self.assertEqual(result["decision"], invoice_validator.DECISION_REJECTED)
        self.assertEqual(self.check(result, "Purchase order")["outcome"], "fail")

    def test_amount_within_tolerance_is_approved(self):
        result = self.validate(self.make_invoice(total=51995), "d")

        self.assertEqual(result["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(self.check(result, "Amount")["outcome"], "pass")

    def test_amount_over_cumulative_limit_is_not_approved(self):
        result = self.validate(self.make_invoice(total=51996), "e")

        self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(self.check(result, "Amount")["outcome"], "fail")

    def test_bank_account_mismatch_requires_review(self):
        invoice = self.make_invoice()
        invoice["bank_account"]["value"] = "999999"

        result = self.validate(invoice, "f")

        self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(self.check(result, "Bank account")["outcome"], "fail")

    def test_ifsc_mismatch_requires_review(self):
        invoice = self.make_invoice()
        invoice["ifsc_code"]["value"] = "OTHER000001"

        result = self.validate(invoice, "g")

        self.assertEqual(result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(self.check(result, "IFSC code")["outcome"], "fail")

    def test_duplicate_invoice_number_ignores_formatting(self):
        first = self.validate(
            self.make_invoice(invoice_number="INV-0042"), "h"
        )
        second = self.validate(
            self.make_invoice(invoice_number="INV0042", total=1), "i"
        )

        self.assertEqual(first["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(second["decision"], invoice_validator.DECISION_REJECTED)
        self.assertEqual(self.check(second, "Duplicate invoice")["outcome"], "fail")

    def test_two_legitimate_partial_invoices_are_approved(self):
        first = self.validate(
            self.make_invoice(invoice_number="PART-1", total=20000), "j"
        )
        second = self.validate(
            self.make_invoice(invoice_number="PART-2", total=30976), "k"
        )

        self.assertEqual(first["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(second["decision"], invoice_validator.DECISION_APPROVED)
        self.assertIn("remaining", self.check(second, "Amount")["detail"])

    def test_cumulative_invoices_cannot_exceed_po_allowance(self):
        first = self.validate(
            self.make_invoice(invoice_number="OVER-1", total=30000), "l"
        )
        second = self.validate(
            self.make_invoice(invoice_number="OVER-2", total=22000), "m"
        )

        self.assertEqual(first["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(second["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(
            self.check(second, "Purchase order balance")["outcome"], "fail"
        )

    def test_reprocessing_same_pdf_does_not_count_amount_twice(self):
        invoice_a = self.make_invoice(invoice_number="REPROCESS-1", total=30000)
        first = self.validate(invoice_a, "n")
        reprocessed = self.validate(invoice_a, "n")
        second = self.validate(
            self.make_invoice(invoice_number="REPROCESS-2", total=20976), "o"
        )

        self.assertEqual(first["decision"], invoice_validator.DECISION_APPROVED)
        self.assertEqual(
            reprocessed["decision"], invoice_validator.DECISION_APPROVED
        )
        self.assertEqual(second["decision"], invoice_validator.DECISION_APPROVED)
        history = json.loads(self.history_path.read_text(encoding="utf-8"))
        self.assertEqual(len(history["invoices"]), 2)
        self.assertEqual(
            sum(Decimal(row["amount"]) for row in history["invoices"]),
            Decimal("50976.00"),
        )

    def test_missing_or_low_confidence_fields_require_review(self):
        missing_invoice_number = self.make_invoice()
        missing_invoice_number.pop("invoice_number")
        low_confidence_total = self.make_invoice(invoice_number="LOW-TOTAL")
        low_confidence_total["total_amount"]["confidence"] = "low"

        missing_result = self.validate(missing_invoice_number, "p")
        low_confidence_result = self.validate(low_confidence_total, "q")

        self.assertEqual(missing_result["decision"], invoice_validator.DECISION_REVIEW)
        self.assertEqual(
            self.check(missing_result, "Duplicate invoice")["outcome"], "uncertain"
        )
        self.assertEqual(
            low_confidence_result["decision"], invoice_validator.DECISION_REVIEW
        )
        self.assertEqual(self.check(low_confidence_result, "Amount")["outcome"], "uncertain")


if __name__ == "__main__":
    unittest.main()
