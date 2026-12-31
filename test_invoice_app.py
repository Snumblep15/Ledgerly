import html
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import invoice_workflow


class InvoiceAppReliabilityTests(unittest.TestCase):
    def test_overview_shows_brand_hero_and_process_action(self):
        app = AppTest.from_file("app.py")
        app.query_params["page"] = "overview"
        app.run(timeout=30)

        rendered = "\n".join(item.value for item in app.markdown)
        self.assertIn("INTELLIGENT ACCOUNTS PAYABLE", rendered)
        self.assertIn("LEDGERLY", rendered)
        self.assertIn("Invoice operations, simplified.", rendered)

        hero_action = next(
            button for button in app.button if button.label == "Process an invoice"
        )
        hero_action.click().run(timeout=30)
        self.assertEqual(app.query_params["page"], "process")
        self.assertFalse(app.exception)

    def test_processing_breakdown_action_uses_internal_navigation(self):
        app = AppTest.from_file("app.py")
        app.query_params["page"] = "overview"
        app.run(timeout=30)

        breakdown_action = next(
            button
            for button in app.button
            if button.key == "ledgerly_breakdown_process"
        )
        breakdown_action.click().run(timeout=30)

        self.assertEqual(app.query_params["page"], "process")
        self.assertFalse(app.exception)

    def test_master_data_page_renders_read_only_csv_values(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_root = Path(temporary_directory)
            data_directory = temporary_root / "data"
            data_directory.mkdir()
            vendors_path = data_directory / "vendors.csv"
            purchase_orders_path = data_directory / "purchase_orders.csv"
            vendors_csv = (
                "vendor_id,vendor_name,email,bank_account,ifsc_code,status\n"
                "V900,Demo Vendor,ap@example.test,123456789012,TEST0000900,approved\n"
            )
            purchase_orders_csv = (
                "po_number,vendor_id,description,quantity,unit_price,amount,"
                "tax_rate,tolerance_percent,status\n"
                "PO-900,V900,Demo materials,2,50,100,18,0,open\n"
            )
            vendors_path.write_text(vendors_csv, encoding="utf-8")
            purchase_orders_path.write_text(purchase_orders_csv, encoding="utf-8")
            temporary_app = temporary_root / "app.py"
            shutil.copyfile(Path(__file__).resolve().parent / "app.py", temporary_app)

            app = AppTest.from_file(str(temporary_app))
            app.query_params["page"] = "master_data"
            app.run(timeout=30)

            rendered = "\n".join(item.value for item in app.markdown)
            self.assertFalse(app.exception)
            self.assertIn("Vendor directory", rendered)
            self.assertIn("Purchase order register", rendered)
            self.assertIn("Demo Vendor", rendered)
            self.assertIn("PO-900", rendered)
            self.assertIn("100", rendered)
            self.assertIn("Vendors in master data", rendered)
            self.assertIn("Open purchase orders", rendered)
            self.assertNotIn("123456789012", rendered)
            self.assertNotIn("TEST0000900", rendered)
            self.assertEqual(vendors_path.read_text(encoding="utf-8"), vendors_csv)
            self.assertEqual(
                purchase_orders_path.read_text(encoding="utf-8"),
                purchase_orders_csv,
            )

    def test_clear_history_requires_confirmation_and_preserves_json_structure(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_root = Path(temporary_directory)
            data_directory = temporary_root / "data"
            data_directory.mkdir()
            history_path = data_directory / "invoice_history.json"
            original_history = {
                "invoices": [
                    {
                        "invoice_number": "TEST-001",
                        "vendor_name": "Test Vendor",
                        "decision": "Approved",
                        "reasons": [],
                    }
                ]
            }
            history_path.write_text(
                json.dumps(original_history),
                encoding="utf-8",
            )
            temporary_app = temporary_root / "app.py"
            shutil.copyfile(Path(__file__).resolve().parent / "app.py", temporary_app)

            app = AppTest.from_file(str(temporary_app))
            app.query_params["page"] = "history"
            app.run(timeout=30)

            def click_button(label):
                button = next(item for item in app.button if item.label == label)
                button.click().run(timeout=30)

            click_button("Clear Invoice History")
            self.assertEqual(
                json.loads(history_path.read_text(encoding="utf-8")),
                original_history,
            )
            self.assertTrue(
                any(
                    item.value
                    == "Are you sure? This will permanently clear all invoice history."
                    for item in app.warning
                )
            )

            click_button("Cancel")
            self.assertEqual(
                json.loads(history_path.read_text(encoding="utf-8")),
                original_history,
            )

            click_button("Clear Invoice History")
            click_button("Confirm clear")
            self.assertEqual(
                json.loads(history_path.read_text(encoding="utf-8")),
                {"invoices": []},
            )
            self.assertTrue(
                any(item.value == "Invoice history cleared." for item in app.success)
            )

    def test_retry_is_manual_and_demo_result_is_clearly_labeled(self):
        processing_calls = []

        def process_invoice(uploaded_file, file_sha256, progress_callback=None):
            processing_calls.append(file_sha256)
            if progress_callback:
                progress_callback(
                    "Gemini is temporarily busy. Retrying automatically."
                )
            if len(processing_calls) == 1:
                return {
                    "ok": False,
                    "error": "Gemini is temporarily unavailable.",
                    "error_category": "temporary",
                    "invoice": None,
                }, None
            return {
                "ok": True,
                "error": None,
                "invoice": {},
                "source": "demo",
                "message": "DEMO FALLBACK — CACHED EXTRACTION, NOT LIVE AI",
            }, {
                "decision": "Pending Review",
                "reasons": ["Review the cached demo result."],
                "checks": [],
                "recorded": True,
            }

        with patch.object(
            invoice_workflow,
            "process_uploaded_invoice",
            side_effect=process_invoice,
        ):
            app = AppTest.from_file("app.py")
            app.query_params["page"] = "process"
            app.run(timeout=30)
            app.file_uploader[0].set_value(
                ("known-sample.pdf", b"%PDF-1.7\nsample", "application/pdf")
            ).run(timeout=30)

            app.button[0].click().run(timeout=30)
            self.assertEqual(app.button[0].label, "Retry extraction")
            self.assertEqual(len(processing_calls), 1)

            app.run(timeout=30)
            self.assertEqual(
                len(processing_calls),
                1,
                "A normal Streamlit rerun must not repeat Gemini processing.",
            )

            app.button[0].click().run(timeout=30)
            self.assertEqual(len(processing_calls), 2)
            self.assertTrue(
                any(
                    "DEMO FALLBACK — CACHED EXTRACTION, NOT LIVE AI" in item.value
                    for item in app.warning
                )
            )
            self.assertFalse(app.exception)

    def test_history_displays_outcome_specific_summaries_from_stored_data(self):
        records = [
            {
                "invoice_number": "APP-001",
                "vendor_name": "Approved Vendor",
                "po_number": "PO-1001",
                "amount": "118.00",
                "decision": "Approved",
                "file_name": "approved.pdf",
                "processed_at": "2026-01-01T10:00:00+00:00",
                "reasons": [],
                "checks": [
                    {
                        "name": "Vendor",
                        "outcome": "pass",
                        "detail": "Vendor is registered and approved.",
                    },
                    {
                        "name": "Purchase order",
                        "outcome": "pass",
                        "detail": "Purchase order matched.",
                    },
                ],
            },
            {
                "invoice_number": "REV-001",
                "vendor_name": "Review Vendor",
                "po_number": "PO-1002",
                "amount": "236.00",
                "decision": "Pending Review",
                "file_name": "review.pdf",
                "processed_at": "2026-01-02T10:00:00+00:00",
                "reasons": [
                    "The bank account on the invoice does not match the vendor record."
                ],
                "checks": [],
            },
            {
                "invoice_number": "REJ-001",
                "vendor_name": "Rejected Vendor",
                "po_number": "PO-1003",
                "amount": "354.00",
                "decision": "Rejected",
                "file_name": "rejected.pdf",
                "processed_at": "2026-01-03T10:00:00+00:00",
                "reasons": [
                    "Invoice total exceeds the remaining purchase order allowance.",
                    "Invoice line item unit price does not match the purchase order.",
                ],
                "checks": [],
            },
            {
                "invoice_number": "OLD-001",
                "vendor_name": "Legacy Vendor",
                "po_number": "PO-1004",
                "amount": "472.00",
                "decision": "Approved",
                "file_name": "legacy.pdf",
                "processed_at": "2026-01-04T10:00:00+00:00",
                "reasons": [],
            },
        ]

        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_root = Path(temporary_directory)
            data_directory = temporary_root / "data"
            data_directory.mkdir()
            history_path = data_directory / "invoice_history.json"
            history_path.write_text(
                json.dumps({"invoices": records}, indent=2),
                encoding="utf-8",
            )
            temporary_app = temporary_root / "app.py"
            shutil.copyfile(Path(__file__).resolve().parent / "app.py", temporary_app)

            app = AppTest.from_file(str(temporary_app))
            app.query_params["page"] = "history"
            app.run(timeout=30)

            rendered = "\n".join(item.value for item in app.markdown)
            summary_cards = re.findall(
                r'<section class="ledgerly-history-decision-card .*?</section>',
                rendered,
                flags=re.DOTALL,
            )
            displayed_details = re.findall(
                r'<div class="ledgerly-history-decision-item">.*?<span>(.*?)</span></div>',
                rendered,
                flags=re.DOTALL,
            )
            stored_details = {
                html.escape(reason)
                for record in records
                for reason in (record.get("reasons") or [])
                if isinstance(reason, str)
            }
            stored_details.update(
                html.escape(detail)
                for record in records
                for check in (record.get("checks") or [])
                if isinstance(check, dict)
                for detail in (check.get("detail") or check.get("name"),)
                if isinstance(detail, str)
            )

            self.assertEqual(len(summary_cards), len(records))
            self.assertTrue(displayed_details)
            self.assertLessEqual(len(displayed_details), len(records) * 3)
            self.assertTrue(set(displayed_details).issubset(stored_details))
            summaries = {
                "Approved": "Approval Checks",
                "Pending Review": "Issues Requiring Attention",
                "Rejected": "Rejection Reasons",
            }
            for decision, title in summaries.items():
                self.assertIn(title, rendered)
                style = {
                    "Approved": "approved",
                    "Pending Review": "review",
                    "Rejected": "rejected",
                }[decision]
                self.assertIn(
                    f'class="ledgerly-history-decision-card {style}"',
                    rendered,
                )

            selected_details = set(displayed_details)
            self.assertIn(
                html.escape(records[1]["reasons"][0]),
                selected_details,
            )
            self.assertIn(
                html.escape(records[2]["reasons"][0]),
                selected_details,
            )
            self.assertIn("Decision details unavailable", rendered)
            self.assertEqual(
                json.loads(history_path.read_text(encoding="utf-8"))["invoices"],
                records,
            )


if __name__ == "__main__":
    unittest.main()
