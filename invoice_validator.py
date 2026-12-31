"""Decide whether an extracted invoice matches the vendor and purchase order records.

Gemini reads the PDF. This module only compares those extracted fields with the
CSV files in the data folder. It does not invent missing values.

Decision rules:
- Rejected: a confirmed duplicate, a vendor that is not approved, or a purchase
  order that is missing, closed, or assigned to a different vendor.
- Pending Review: missing or insufficient-confidence data, unreconciled invoice
  totals, mismatched line items or payment details, or an invoice that would
  exceed the remaining purchase order allowance, including its configured
  tolerance.
- Approved: every required check passed.
A hard failure overrides every other result.
"""

import csv
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
VENDORS_PATH = DATA_DIR / "vendors.csv"
PURCHASE_ORDERS_PATH = DATA_DIR / "purchase_orders.csv"
HISTORY_PATH = DATA_DIR / "invoice_history.json"

VENDOR_COLUMNS = (
    "vendor_id",
    "vendor_name",
    "email",
    "bank_account",
    "ifsc_code",
    "status",
)
PURCHASE_ORDER_COLUMNS = (
    "po_number",
    "vendor_id",
    "description",
    "quantity",
    "unit_price",
    "amount",
    "tax_rate",
    "tolerance_percent",
    "status",
)

DECISION_APPROVED = "Approved"
DECISION_REJECTED = "Rejected"
DECISION_REVIEW = "Pending Review"


def validate_invoice(invoice, file_name, file_sha256):
    """Validate one extracted invoice and store the decision once per file.

    Refreshing the page and running extraction again on the same file replaces
    the existing history row. It does not add a second charge against the PO.
    """
    try:
        return _validate_invoice(invoice, file_name, file_sha256)
    except Exception:
        checks = [
            _check(
                "Validation",
                "uncertain",
                "Validation could not be completed because of an unexpected error.",
            )
        ]
        return _result(checks, recorded=False)


def _validate_invoice(invoice, file_name, file_sha256):
    file_name = str(file_name or "").strip() or "Unknown file"
    file_sha256 = str(file_sha256 or "").strip()

    try:
        vendors = _load_vendors()
        purchase_orders = _load_purchase_orders()
    except (OSError, ValueError) as exc:
        checks = [_check("Master data", "uncertain", str(exc))]
        return _result(checks, recorded=False)

    history, history_error = _load_history()
    if history_error:
        checks = [_check("Invoice history", "uncertain", history_error)]
        return _result(checks, recorded=False)

    if not file_sha256:
        checks = [
            _check(
                "Invoice file",
                "uncertain",
                "The uploaded file could not be identified, so it was not recorded.",
            )
        ]
        return _result(checks, recorded=False)

    if not isinstance(invoice, dict):
        checks = [
            _check(
                "Extracted invoice",
                "uncertain",
                "The extracted invoice was missing or was not in the expected format.",
            )
        ]
        decision = _decide(checks)
        _save_record(
            history,
            _history_record(
                file_name=file_name,
                file_sha256=file_sha256,
                invoice_number=None,
                vendor=None,
                po=None,
                amount=None,
                decision=decision,
                reasons=_reasons(checks),
                checks=checks,
                processed_at=_existing_time(history, file_sha256),
            ),
        )
        return _result(checks, recorded=True)

    vendor_result, vendor = _check_vendor(invoice, vendors)
    po_result, purchase_order = _check_purchase_order(invoice, purchase_orders, vendor)
    amount_result, amount = _check_amount(
        invoice, purchase_order, history, file_sha256
    )
    reconciliation_result = _check_reconciliation(invoice)
    line_items_result = _check_line_items(invoice, purchase_order)
    processed_at = _existing_time(history, file_sha256)

    checks = [
        _check_conflicts(invoice),
        vendor_result,
        po_result,
        amount_result,
        reconciliation_result,
        line_items_result,
        _check_bank_account(invoice, vendor),
        _check_ifsc(invoice, vendor),
        _check_duplicate(invoice, vendor, history, file_sha256),
        _check_balance(purchase_order, amount, history, file_sha256),
    ]
    decision = _decide(checks)
    invoice_number, _, _ = _read_field(invoice, "invoice_number")
    _save_record(
        history,
        _history_record(
            file_name=file_name,
            file_sha256=file_sha256,
            invoice_number=invoice_number,
            vendor=vendor,
            po=purchase_order,
            amount=amount,
            decision=decision,
            reasons=_reasons(checks),
            checks=checks,
            processed_at=processed_at,
        ),
    )
    return _result(checks, recorded=True)


def _check(name, outcome, detail, hard_failure=False):
    return {
        "name": name,
        "outcome": outcome,
        "detail": detail,
        "hard_failure": bool(hard_failure) and outcome == "fail",
    }


def _result(checks, recorded):
    decision = _decide(checks)
    return {
        "decision": decision,
        "reasons": _reasons(checks),
        "checks": checks,
        "recorded": recorded,
    }


def _decide(checks):
    if any(item["hard_failure"] for item in checks):
        return DECISION_REJECTED
    if any(item["outcome"] != "pass" for item in checks):
        return DECISION_REVIEW
    return DECISION_APPROVED


def _reasons(checks):
    return [item["detail"] for item in checks if item["outcome"] != "pass"]


def _read_field(invoice, key):
    """Return (value, confidence, usable). Low confidence is never usable."""
    if not isinstance(invoice, dict):
        return None, "low", False

    field = invoice.get(key)
    if not isinstance(field, dict):
        return None, "low", False

    confidence = str(field.get("confidence") or "").strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "low"

    value = field.get("value")
    if isinstance(value, str):
        value = value.strip() or None
    if value is None:
        return None, "low", False
    return value, confidence, confidence != "low"


def _read_financial_field(invoice, key):
    """Financial fields must be present and explicitly high confidence."""
    value, confidence, usable = _read_field(invoice, key)
    if not usable or confidence != "high":
        return None, False
    return value, True


def _check_conflicts(invoice):
    if invoice.get("has_conflicts") is True:
        return _check(
            "Conflicts",
            "uncertain",
            "The extraction found conflicting values, so those details were not accepted as a match.",
        )
    if invoice.get("has_conflicts") is False:
        return _check(
            "Conflicts",
            "pass",
            "The extraction did not report conflicting values.",
        )
    return _check(
        "Conflicts",
        "uncertain",
        "The extraction did not say whether the invoice contained conflicting values.",
    )


def _check_vendor(invoice, vendors):
    vendor_id, _, id_usable = _read_field(invoice, "vendor_id")
    vendor_name, _, name_usable = _read_field(invoice, "vendor_name")

    if not id_usable and not name_usable:
        return (
            _check(
                "Vendor",
                "uncertain",
                "The vendor name and vendor ID are missing or low confidence, so no vendor was matched.",
            ),
            None,
        )

    id_matches = []
    if id_usable:
        wanted_id = str(vendor_id).casefold()
        id_matches = [
            vendor for vendor in vendors if vendor["vendor_id"].casefold() == wanted_id
        ]

    name_matches = []
    if name_usable:
        wanted_name = _normalize_name(vendor_name)
        name_matches = [
            vendor
            for vendor in vendors
            if _normalize_name(vendor["vendor_name"]) == wanted_name
        ]

    if id_usable and len(id_matches) > 1:
        return (
            _check(
                "Vendor",
                "uncertain",
                f"Vendor ID {vendor_id} appears more than once in the vendor file.",
            ),
            None,
        )

    if name_usable and len(name_matches) > 1:
        return (
            _check(
                "Vendor",
                "uncertain",
                f"More than one vendor is named {vendor_name}.",
            ),
            None,
        )

    if id_usable and id_matches and name_usable and name_matches:
        if id_matches[0]["vendor_id"] != name_matches[0]["vendor_id"]:
            return (
                _check(
                    "Vendor",
                    "uncertain",
                    "The vendor ID and vendor name point to different vendor records.",
                ),
                None,
            )

    if id_usable and id_matches:
        if name_usable and not name_matches:
            return (
                _check(
                    "Vendor",
                    "uncertain",
                    f"Vendor ID {vendor_id} was found, but the vendor name does not match that record.",
                ),
                None,
            )
        return _vendor_status(id_matches[0])

    if id_usable and not id_matches:
        if name_usable and len(name_matches) == 1:
            return (
                _check(
                    "Vendor",
                    "uncertain",
                    f"Vendor ID {vendor_id} is not in the vendor list, while the vendor name matches {name_matches[0]['vendor_name']}.",
                ),
                None,
            )
        return (
            _check(
                "Vendor",
                "fail",
                f"Vendor ID {vendor_id} is not in the vendor list.",
                hard_failure=True,
            ),
            None,
        )

    if name_matches:
        return _vendor_status(name_matches[0])

    return (
        _check(
            "Vendor",
            "fail",
            f"{vendor_name} is not an approved vendor in the vendor list.",
            hard_failure=True,
        ),
        None,
    )


def _vendor_status(vendor):
    status = vendor["status"] or "blank"
    if status.casefold() == "approved":
        return (
            _check(
                "Vendor",
                "pass",
                f"{vendor['vendor_name']} ({vendor['vendor_id']}) is an approved vendor.",
            ),
            vendor,
        )
    return (
        _check(
            "Vendor",
            "fail",
            f"{vendor['vendor_name']} ({vendor['vendor_id']}) is not approved. The vendor status is {status}.",
            hard_failure=True,
        ),
        vendor,
    )


def _check_purchase_order(invoice, purchase_orders, vendor):
    po_number, _, usable = _read_field(invoice, "po_number")
    if not usable:
        return (
            _check(
                "Purchase order",
                "uncertain",
                "The purchase order number is missing or low confidence, so no purchase order was matched.",
            ),
            None,
        )

    wanted = _normalize_code(po_number)
    matches = [
        purchase_order
        for purchase_order in purchase_orders
        if _normalize_code(purchase_order["po_number"]) == wanted
    ]
    if len(matches) > 1:
        return (
            _check(
                "Purchase order",
                "uncertain",
                f"Purchase order {po_number} appears more than once in the purchase order file.",
            ),
            None,
        )
    if not matches:
        return (
            _check(
                "Purchase order",
                "fail",
                f"Purchase order {po_number} was not found.",
                hard_failure=True,
            ),
            None,
        )

    purchase_order = matches[0]
    status = purchase_order["status"] or "blank"
    label = purchase_order["po_number"]
    if status.casefold() != "open":
        return (
            _check(
                "Purchase order",
                "fail",
                f"Purchase order {label} is {status}, not open.",
                hard_failure=True,
            ),
            None,
        )

    if vendor is None:
        return (
            _check(
                "Purchase order",
                "uncertain",
                f"Purchase order {label} is open, but the invoice vendor was not confirmed, so the order was not accepted.",
            ),
            None,
        )

    if vendor["vendor_id"].casefold() != purchase_order["vendor_id"].casefold():
        return (
            _check(
                "Purchase order",
                "fail",
                f"Purchase order {label} belongs to {purchase_order['vendor_id']}, not {vendor['vendor_id']}.",
                hard_failure=True,
            ),
            None,
        )

    return (
        _check(
            "Purchase order",
            "pass",
            f"Purchase order {label} is open and belongs to {vendor['vendor_name']}.",
        ),
        purchase_order,
    )


def _check_amount(invoice, purchase_order, history, file_sha256):
    raw_total, usable = _read_financial_field(invoice, "total_amount")
    amount = _parse_decimal(raw_total) if usable else None
    if not usable or amount is None:
        return (
            _check(
                "Amount",
                "uncertain",
                "The invoice total is missing, not high confidence, or not a usable number, so it was not compared.",
            ),
            None,
        )
    amount = _currency(amount)
    if amount <= 0:
        return (
            _check(
                "Amount",
                "fail",
                f"The invoice total {_format_money(amount)} must be greater than zero; the invoice requires review.",
            ),
            amount if amount == 0 else None,
        )
    if purchase_order is None:
        return (
            _check(
                "Amount",
                "uncertain",
                "The invoice total was read, but there is no confirmed open purchase order to compare it with.",
            ),
            amount,
        )

    expected, allowed, problem = _expected_total(purchase_order)
    if problem:
        return _check("Amount", "uncertain", problem), amount

    consumed, problem = _previously_billed_amount(
        purchase_order, history, file_sha256
    )
    if problem:
        return _check("Amount", "uncertain", problem), amount

    ceiling = _currency(expected + allowed)
    remaining = _currency(ceiling - consumed)
    shown_tolerance = _format_number(purchase_order["tolerance_percent"])
    if _currency(amount) <= _currency(remaining):
        return (
            _check(
                "Amount",
                "pass",
                (
                    f"Invoice total {_format_money(amount)} fits the remaining purchase order "
                    f"allowance of {_format_money(remaining)}. The {shown_tolerance}% tolerance "
                    f"sets the cumulative limit at {_format_money(ceiling)}."
                ),
            ),
            amount,
        )

    return (
        _check(
            "Amount",
            "fail",
            (
                f"Invoice total {_format_money(amount)} exceeds the remaining purchase order "
                f"allowance of {_format_money(max(remaining, Decimal('0')))}. The "
                f"{shown_tolerance}% tolerance sets the cumulative limit at {_format_money(ceiling)}."
            ),
        ),
        amount,
    )


def _check_reconciliation(invoice):
    values = {}
    for field_name in ("subtotal", "tax_amount", "total_amount"):
        raw_value, usable = _read_financial_field(invoice, field_name)
        amount = _parse_decimal(raw_value) if usable else None
        if amount is None:
            return _check(
                "GST reconciliation",
                "uncertain",
                f"The {field_name.replace('_', ' ')} is missing, not high confidence, or not a usable number, so GST reconciliation could not be completed.",
            )
        values[field_name] = amount

    subtotal_plus_tax = _currency(values["subtotal"] + values["tax_amount"])
    total = _currency(values["total_amount"])
    if subtotal_plus_tax != total:
        return _check(
            "GST reconciliation",
            "fail",
            (
                f"Subtotal plus tax ({_format_money(subtotal_plus_tax)}) does not match "
                f"the invoice total ({_format_money(total)}) to two decimal places."
            ),
        )
    return _check(
        "GST reconciliation",
        "pass",
        "Subtotal plus tax matches the invoice total to two decimal places.",
    )


def _check_line_items(invoice, purchase_order):
    if purchase_order is None:
        return _check(
            "Line items",
            "uncertain",
            "Line items were not compared because there is no confirmed open purchase order.",
        )

    line_items = invoice.get("line_items")
    if not isinstance(line_items, list) or not line_items:
        return _check(
            "Line items",
            "uncertain",
            "Invoice line items are missing, empty, or not a list, so they could not be compared with the purchase order.",
        )

    po_quantity = _parse_decimal(purchase_order.get("quantity"))
    po_unit_price = _parse_decimal(purchase_order.get("unit_price"))
    po_amount = _parse_decimal(purchase_order.get("amount"))
    po_tax_rate = _parse_decimal(purchase_order.get("tax_rate"))
    if any(value is None for value in (po_quantity, po_unit_price, po_amount, po_tax_rate)):
        return _check(
            "Line items",
            "uncertain",
            "The purchase order is missing a usable quantity, unit price, amount, or tax rate.",
        )

    quantity_total = Decimal("0")
    line_amount_total = Decimal("0")
    for index, item in enumerate(line_items, start=1):
        if not isinstance(item, dict):
            return _check(
                "Line items",
                "uncertain",
                f"Invoice line item {index} is not in the expected format.",
            )

        raw_quantity, quantity_usable = _read_financial_field(item, "quantity")
        raw_unit_price, price_usable = _read_financial_field(item, "unit_price")
        quantity = _parse_decimal(raw_quantity) if quantity_usable else None
        unit_price = _parse_decimal(raw_unit_price) if price_usable else None
        if quantity is None or unit_price is None:
            return _check(
                "Line items",
                "uncertain",
                f"Invoice line item {index} quantity or unit price is missing, not high confidence, or not a usable number.",
            )
        if quantity <= 0:
            return _check(
                "Line items",
                "fail",
                f"Invoice line item {index} quantity must be greater than zero.",
            )
        if _currency(unit_price) != _currency(po_unit_price):
            return _check(
                "Line items",
                "fail",
                f"Invoice line item {index} unit price does not match the purchase order.",
            )
        quantity_total += quantity
        calculated_line_total = _currency(quantity * unit_price)

        raw_tax_rate, tax_confidence, tax_usable = _read_field(item, "tax_rate")
        if tax_usable:
            tax_rate = _parse_decimal(raw_tax_rate)
            if tax_confidence != "high" or tax_rate is None:
                return _check(
                    "Line items",
                    "uncertain",
                    f"Invoice line item {index} tax rate is not high confidence or not a usable number.",
                )
            if tax_rate != po_tax_rate:
                return _check(
                    "Line items",
                    "fail",
                    f"Invoice line item {index} tax rate does not match the purchase order.",
                )
        elif item.get("tax_rate") is not None and not (
            isinstance(item.get("tax_rate"), dict)
            and item["tax_rate"].get("value") is None
        ):
            return _check(
                "Line items",
                "uncertain",
                f"Invoice line item {index} tax rate is not in the expected format.",
            )

        raw_line_total, line_confidence, line_usable = _read_field(item, "line_total")
        if line_usable:
            line_total = _parse_decimal(raw_line_total)
            if line_confidence != "high" or line_total is None:
                return _check(
                    "Line items",
                    "uncertain",
                    f"Invoice line item {index} line total is not high confidence or not a usable number.",
                )
            if _currency(line_total) != calculated_line_total:
                return _check(
                    "Line items",
                    "fail",
                    f"Invoice line item {index} line total does not match quantity multiplied by unit price.",
                )
            line_amount_total += _currency(line_total)
        else:
            if item.get("line_total") is not None and not (
                isinstance(item.get("line_total"), dict)
                and item["line_total"].get("value") is None
            ):
                return _check(
                    "Line items",
                    "uncertain",
                    f"Invoice line item {index} line total is not in the expected format.",
                )
            line_amount_total += calculated_line_total

    if quantity_total != po_quantity:
        return _check(
            "Line items",
            "fail",
            "Invoice line item quantities do not match the purchase order quantity.",
        )
    if _currency(line_amount_total) != _currency(po_amount):
        return _check(
            "Line items",
            "fail",
            "Invoice line item totals do not match the purchase order amount.",
        )
    return _check(
        "Line items",
        "pass",
        "Invoice line item quantities, unit prices, available line totals, and available tax rates match the purchase order.",
    )


def _check_bank_account(invoice, vendor):
    return _check_payment_detail(
        invoice,
        vendor,
        field_name="bank_account",
        check_name="Bank account",
        normalizer=_normalize_account,
        empty_detail="The bank account could not be compared because one of the values has no digits.",
    )


def _check_ifsc(invoice, vendor):
    return _check_payment_detail(
        invoice,
        vendor,
        field_name="ifsc_code",
        check_name="IFSC code",
        normalizer=_normalize_ifsc,
        empty_detail="The IFSC code could not be compared because one of the values is blank.",
    )


def _check_payment_detail(invoice, vendor, field_name, check_name, normalizer, empty_detail):
    if vendor is None:
        return _check(
            check_name,
            "uncertain",
            f"The {check_name.lower()} was not checked because the vendor was not confirmed.",
        )

    raw_value, _, usable = _read_field(invoice, field_name)
    if not usable:
        return _check(
            check_name,
            "uncertain",
            f"The {check_name.lower()} is missing or low confidence, so it was not treated as a match.",
        )

    invoice_value = normalizer(raw_value)
    master_value = normalizer(vendor[field_name])
    if not invoice_value or not master_value:
        return _check(check_name, "uncertain", empty_detail)
    if invoice_value != master_value:
        return _check(
            check_name,
            "fail",
            f"The {check_name.lower()} on the invoice does not match the vendor record for {vendor['vendor_name']}.",
        )
    return _check(
        check_name,
        "pass",
        f"The {check_name.lower()} matches the vendor record for {vendor['vendor_name']}.",
    )


def _check_duplicate(invoice, vendor, history, file_sha256):
    invoice_number, _, usable = _read_field(invoice, "invoice_number")
    if not usable:
        return _check(
            "Duplicate invoice",
            "uncertain",
            "The invoice number is missing or low confidence, so a duplicate check could not be completed.",
        )

    normalized = _normalize_code(invoice_number)
    if not normalized:
        return _check(
            "Duplicate invoice",
            "uncertain",
            "The invoice number could not be normalised, so a duplicate check could not be completed.",
        )

    if vendor is None:
        return _check(
            "Duplicate invoice",
            "uncertain",
            "The invoice number was read, but the vendor was not confirmed, so it was not accepted as unique.",
        )

    earlier = [
        row
        for row in history
        if row.get("file_sha256") != file_sha256
        and row.get("invoice_number_normalized") == normalized
        and str(row.get("vendor_id") or "").casefold() == vendor["vendor_id"].casefold()
    ]
    if earlier:
        previous = earlier[0]
        return _check(
            "Duplicate invoice",
            "fail",
            (
                f"Invoice number {invoice_number} matches {previous.get('file_name') or 'an earlier invoice'} "
                f"already recorded for {vendor['vendor_name']}."
            ),
            hard_failure=True,
        )

    return _check(
        "Duplicate invoice",
        "pass",
        f"Invoice number {invoice_number} has not been recorded for {vendor['vendor_name']}.",
    )


def _check_balance(purchase_order, amount, history, file_sha256):
    if purchase_order is None or amount is None:
        return _check(
            "Purchase order balance",
            "uncertain",
            "The remaining balance was not calculated because the purchase order or invoice total is not confirmed.",
        )

    expected, allowed, problem = _expected_total(purchase_order)
    if problem:
        return _check("Purchase order balance", "uncertain", problem)

    consumed, problem = _previously_billed_amount(
        purchase_order, history, file_sha256
    )
    if problem:
        return _check("Purchase order balance", "uncertain", problem)

    ceiling = expected + allowed
    ceiling = _currency(ceiling)
    remaining = _currency(ceiling - consumed)
    total_after = consumed + amount
    if _currency(amount) > remaining:
        return _check(
            "Purchase order balance",
            "fail",
            (
                f"This invoice would bring the total billed against {purchase_order['po_number']} to "
                f"{_format_money(_currency(total_after))}, above the allowed total of {_format_money(ceiling)}. "
                f"The remaining allowance is {_format_money(max(remaining, Decimal('0')))}."
            ),
        )

    return _check(
        "Purchase order balance",
        "pass",
        (
            f"Earlier invoices use {_format_money(consumed)} of {purchase_order['po_number']}. "
            f"The remaining allowance after this invoice is {_format_money(_currency(remaining - amount))}."
        ),
    )


def _previously_billed_amount(purchase_order, history, file_sha256):
    consumed = Decimal("0")
    normalized_po = _normalize_code(purchase_order["po_number"])
    for row in history:
        if row.get("file_sha256") == file_sha256:
            continue
        if row.get("po_number_normalized") != normalized_po:
            continue
        if row.get("decision") == DECISION_REJECTED:
            continue
        row_amount = _parse_decimal(row.get("amount"))
        if row_amount is None:
            return (
                None,
                f"An earlier invoice on {purchase_order['po_number']} has no usable amount, "
                "so the remaining balance could not be confirmed.",
            )
        consumed += _currency(row_amount)

    return _currency(consumed), None


def _expected_total(purchase_order):
    """Return (expected total, allowed difference, problem).

    The CSV amount is the pre-tax order total. The expected invoice total adds
    the purchase order tax rate. Tolerance is a percent of that expected total.
    """
    if (
        purchase_order["amount"] is None
        or purchase_order["tax_rate"] is None
        or purchase_order["tolerance_percent"] is None
    ):
        return (
            None,
            None,
            f"Purchase order {purchase_order['po_number']} is missing an amount, tax rate, or tolerance.",
        )
    if purchase_order["tax_rate"] < 0 or purchase_order["tolerance_percent"] < 0:
        return (
            None,
            None,
            f"Purchase order {purchase_order['po_number']} has a negative tax rate or tolerance.",
        )

    expected = purchase_order["amount"] * (
        Decimal("1") + purchase_order["tax_rate"] / Decimal("100")
    )
    allowed = expected * purchase_order["tolerance_percent"] / Decimal("100")
    return expected, allowed, None


def _load_vendors():
    rows = _load_csv(VENDORS_PATH, VENDOR_COLUMNS)
    vendors = []
    for line_number, row in rows:
        if not row["vendor_id"] or not row["vendor_name"]:
            raise ValueError(
                f"vendors.csv row {line_number} is missing a vendor ID or vendor name."
            )
        vendors.append(row)
    if not vendors:
        raise ValueError("vendors.csv does not contain any vendors.")
    return vendors


def _load_purchase_orders():
    rows = _load_csv(PURCHASE_ORDERS_PATH, PURCHASE_ORDER_COLUMNS)
    purchase_orders = []
    for line_number, row in rows:
        if not row["po_number"] or not row["vendor_id"]:
            raise ValueError(
                f"purchase_orders.csv row {line_number} is missing a PO number or vendor ID."
            )
        purchase_orders.append(
            {
                **row,
                "quantity": _optional_decimal(row["quantity"]),
                "unit_price": _optional_decimal(row["unit_price"]),
                "amount": _required_decimal(row["amount"], "amount", line_number),
                "tax_rate": _required_decimal(row["tax_rate"], "tax_rate", line_number),
                "tolerance_percent": _required_decimal(
                    row["tolerance_percent"], "tolerance_percent", line_number
                ),
            }
        )
    if not purchase_orders:
        raise ValueError("purchase_orders.csv does not contain any purchase orders.")
    return purchase_orders


def _required_decimal(raw_value, column_name, line_number):
    parsed = _parse_decimal(raw_value)
    if parsed is None:
        raise ValueError(
            f"purchase_orders.csv row {line_number} has an invalid {column_name}."
        )
    return parsed


def _optional_decimal(raw_value):
    return _parse_decimal(raw_value)


def _load_csv(path, columns):
    if not path.exists():
        raise ValueError(f"{path.name} was not found in the data folder.")

    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            fieldnames = reader.fieldnames or []
            available = {name.strip() for name in fieldnames if name}
            missing = [column for column in columns if column not in available]
            if missing:
                raise ValueError(
                    f"{path.name} is missing these columns: {', '.join(missing)}."
                )

            rows = []
            for line_number, raw_row in enumerate(reader, start=2):
                row = {
                    column: str(raw_row.get(column) or "").strip()
                    for column in columns
                }
                if any(row.values()):
                    rows.append((line_number, row))
            return rows
    except UnicodeError as exc:
        raise ValueError(f"{path.name} could not be read as text.") from exc
    except csv.Error as exc:
        raise ValueError(f"{path.name} could not be read.") from exc


def _load_history():
    if not HISTORY_PATH.exists():
        return [], None

    try:
        raw_text = HISTORY_PATH.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return [], "The invoice history file could not be read, so it was left unchanged."

    if not raw_text.strip():
        return [], None

    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        return [], "The invoice history file is not valid JSON, so it was left unchanged."

    invoices = payload.get("invoices") if isinstance(payload, dict) else None
    if not isinstance(invoices, list):
        return [], "The invoice history file has an unexpected format, so it was left unchanged."

    readable = []
    skipped = 0
    for item in invoices:
        if isinstance(item, dict) and item.get("file_sha256"):
            readable.append(item)
        else:
            skipped += 1
    if skipped:
        return [], "The invoice history file contains unreadable entries, so it was left unchanged."
    return readable, None


def _existing_time(history, file_sha256):
    for row in history:
        if row.get("file_sha256") == file_sha256 and isinstance(row.get("processed_at"), str):
            return row["processed_at"]
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _history_record(
    file_name,
    file_sha256,
    invoice_number,
    vendor,
    po,
    amount,
    decision,
    reasons,
    checks,
    processed_at,
):
    normalized_invoice = _normalize_code(invoice_number) if invoice_number else None
    return {
        "file_sha256": file_sha256,
        "file_name": file_name,
        "invoice_number": None if invoice_number is None else str(invoice_number),
        "invoice_number_normalized": normalized_invoice or None,
        "vendor_id": None if vendor is None else vendor["vendor_id"],
        "vendor_name": None if vendor is None else vendor["vendor_name"],
        "po_number": None if po is None else po["po_number"],
        "po_number_normalized": None if po is None else _normalize_code(po["po_number"]),
        "amount": None if amount is None else format(_currency(amount), "f"),
        "decision": decision,
        "reasons": reasons,
        "checks": checks,
        "processed_at": processed_at,
    }


def _save_record(history, record):
    kept = [row for row in history if row.get("file_sha256") != record["file_sha256"]]
    kept.append(record)
    kept.sort(key=lambda row: str(row.get("processed_at") or ""))
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = HISTORY_PATH.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps({"invoices": kept}, indent=2),
        encoding="utf-8",
    )
    temporary_path.replace(HISTORY_PATH)


def _normalize_code(value):
    """Make INV-0042 and INV0042 the same code. Leading zeros are kept."""
    return re.sub(r"[\s\-_\/]+", "", str(value)).upper()


def _normalize_name(value):
    text = re.sub(r"[^a-z0-9]+", " ", str(value).casefold())
    return " ".join(text.split())


def _normalize_account(value):
    return re.sub(r"\D", "", str(value))


def _normalize_ifsc(value):
    return re.sub(r"[^A-Za-z0-9]", "", str(value)).upper()


def _parse_decimal(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, (int, float)):
        try:
            parsed = Decimal(str(value))
            return parsed if parsed.is_finite() else None
        except InvalidOperation:
            return None

    text = str(value).strip().replace(",", "")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", text):
        return None
    try:
        parsed = Decimal(text)
        return parsed if parsed.is_finite() else None
    except InvalidOperation:
        return None


def _format_money(value):
    return f"{_currency(value):,}"


def _currency(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _format_number(value):
    quantized = _currency(value)
    if quantized == quantized.to_integral():
        return str(quantized.to_integral())
    return format(quantized, "f")
