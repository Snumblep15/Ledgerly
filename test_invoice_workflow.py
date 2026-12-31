import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import invoice_validator
import invoice_workflow


class FakeUpload:
    name = "known-sample.pdf"


def field(value, confidence="high"):
    return {"value": value, "confidence": confidence}


def valid_invoice():
    return {
        "vendor_name": field("Harbor Office Supply"),
        "vendor_id": field("V001"),
        "invoice_number": field("DEMO-REPROCESS-01"),
        "invoice_date": field("2026-12-01"),
        "due_date": field("2026-12-31"),
        "po_number": field("PO-1002"),
        "currency": field("INR"),
        "bank_account": field("110000100001"),
        "ifsc_code": field("FCTN0001001"),
        "subtotal": field(43200),
        "tax_amount": field(7776),
        "total_amount": field(50976),
        "line_items": [
            {
                "description": field("Ergonomic office chairs"),
                "quantity": field(8),
                "unit_price": field(5400),
                "tax_rate": field(18),
                "line_total": field(43200),
            }
        ],
        "has_conflicts": False,
        "extraction_warnings": [],
    }


class InvoiceWorkflowTests(unittest.TestCase):
    def test_cached_demo_extraction_still_runs_through_validator(self):
        extraction = {
            "ok": True,
            "invoice": valid_invoice(),
            "source": "demo",
            "message": "DEMO FALLBACK — CACHED EXTRACTION, NOT LIVE AI",
        }
        validation = {"decision": "Pending Review", "recorded": True}
        with patch.object(
            invoice_workflow,
            "extract_invoice",
            return_value=extraction,
        ) as extract, patch.object(
            invoice_workflow,
            "validate_invoice",
            return_value=validation,
        ) as validate:
            returned_extraction, returned_validation = (
                invoice_workflow.process_uploaded_invoice(
                    FakeUpload(),
                    file_sha256="exact-sample-sha256",
                )
            )

        self.assertEqual(returned_extraction["source"], "demo")
        self.assertIs(returned_validation, validation)
        extract.assert_called_once()
        validate.assert_called_once_with(
            extraction["invoice"],
            file_name="known-sample.pdf",
            file_sha256="exact-sample-sha256",
        )

    def test_reprocessing_same_file_keeps_one_history_row(self):
        invoice = valid_invoice()
        extraction = {"ok": True, "invoice": invoice, "source": "gemini"}
        fake_upload = FakeUpload()
        file_sha256 = hashlib.sha256(b"%PDF-1.7 exact invoice").hexdigest()

        with tempfile.TemporaryDirectory() as temp_dir:
            history_path = Path(temp_dir) / "invoice_history.json"
            with patch.object(invoice_validator, "HISTORY_PATH", history_path):
                with patch.object(
                    invoice_workflow,
                    "extract_invoice",
                    return_value=extraction,
                ) as extract:
                    first = invoice_workflow.process_uploaded_invoice(
                        fake_upload,
                        file_sha256=file_sha256,
                    )
                    second = invoice_workflow.process_uploaded_invoice(
                        fake_upload,
                        file_sha256=file_sha256,
                    )

            self.assertTrue(first[1]["recorded"])
            self.assertTrue(second[1]["recorded"])
            self.assertEqual(extract.call_count, 2)
            with history_path.open("r", encoding="utf-8") as history_file:
                history = json.load(history_file)
            self.assertEqual(len(history["invoices"]), 1)
            self.assertEqual(history["invoices"][0]["file_sha256"], file_sha256)


if __name__ == "__main__":
    unittest.main()
