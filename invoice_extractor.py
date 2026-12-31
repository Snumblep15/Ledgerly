"""Read invoice fields from an uploaded PDF using Gemini.

The API key is read from Streamlit secrets only when extract_invoice() runs.
This module does not calculate missing amounts and does not approve invoices.
"""

import copy
import hashlib
import json
import random
import re
import time

PRIMARY_MODEL = "gemini-3.8-flash"
FALLBACK_MODEL = "gemini-3.6-flash"
MAX_PDF_BYTES = 20 * 1024 * 1024
PLACEHOLDER_API_KEY = "PASTE_YOUR_API_KEY_HERE"
MAX_ATTEMPTS_PER_MODEL = 3
INITIAL_RETRY_DELAY_SECONDS = 1.0
MAX_RETRY_DELAY_SECONDS = 4.0
RETRYABLE_HTTP_STATUS_CODES = (408, 429, 500, 502, 503, 504, 529)
RETRYABLE_FAILURE_CATEGORIES = {"temporary", "rate_limit", "network"}

# Exact SHA-256 keys are required. This stays empty until verified sample
# extraction data is supplied; filenames and partial audit records are not enough.
DEMO_EXTRACTIONS = {}

MISSING_KEY_MESSAGE = (
    "Gemini API key not found. Open .streamlit/secrets.toml, replace "
    "PASTE_YOUR_API_KEY_HERE with your own key, save the file, and restart the app."
)

CONFIDENCE_LEVELS = {"high", "medium", "low"}

TEXT_FIELDS = (
    "vendor_name",
    "vendor_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "po_number",
    "currency",
    "bank_account",
    "ifsc_code",
)

NUMBER_FIELDS = (
    "subtotal",
    "tax_amount",
    "total_amount",
)

LINE_ITEM_FIELDS = (
    "description",
    "quantity",
    "unit_price",
    "tax_rate",
    "line_total",
)

NULLABLE_STRING = {"anyOf": [{"type": "string"}, {"type": "null"}]}
NULLABLE_NUMBER = {"anyOf": [{"type": "number"}, {"type": "null"}]}


def _valued_field(value_schema, description):
    """One extracted field: the printed value, plus how clear it was."""
    return {
        "type": "object",
        "description": description,
        "properties": {
            "value": value_schema,
            "confidence": {
                "type": "string",
                "enum": ["high", "medium", "low"],
            },
        },
        "required": ["value", "confidence"],
    }


INVOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "vendor_name": _valued_field(
            NULLABLE_STRING, "Supplier name printed on the invoice."
        ),
        "vendor_id": _valued_field(
            NULLABLE_STRING,
            "Supplier ID only when that ID is printed. Otherwise null.",
        ),
        "invoice_number": _valued_field(
            NULLABLE_STRING, "Invoice number copied exactly as printed."
        ),
        "invoice_date": _valued_field(
            NULLABLE_STRING, "Invoice date copied as printed."
        ),
        "due_date": _valued_field(
            NULLABLE_STRING, "Payment due date copied as printed."
        ),
        "po_number": _valued_field(
            NULLABLE_STRING, "Purchase order number copied exactly as printed."
        ),
        "currency": _valued_field(
            NULLABLE_STRING, "Currency code or symbol printed on the invoice."
        ),
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": _valued_field(NULLABLE_STRING, "Line description."),
                    "quantity": _valued_field(NULLABLE_NUMBER, "Line quantity."),
                    "unit_price": _valued_field(NULLABLE_NUMBER, "Price for one unit."),
                    "tax_rate": _valued_field(
                        NULLABLE_NUMBER, "Tax percent printed on the line."
                    ),
                    "line_total": _valued_field(NULLABLE_NUMBER, "Line total as printed."),
                },
                "required": list(LINE_ITEM_FIELDS),
            },
        },
        "subtotal": _valued_field(
            NULLABLE_NUMBER, "Amount before tax. Do not calculate it."
        ),
        "tax_amount": _valued_field(
            NULLABLE_NUMBER, "Tax amount only. Do not calculate it."
        ),
        "total_amount": _valued_field(
            NULLABLE_NUMBER, "Final amount due. Do not calculate it."
        ),
        "bank_account": _valued_field(
            NULLABLE_STRING, "Supplier bank account printed on the invoice."
        ),
        "ifsc_code": _valued_field(
            NULLABLE_STRING, "IFSC code printed on the invoice."
        ),
        "has_conflicts": {
            "type": "boolean",
            "description": "True when the invoice shows conflicting values.",
        },
        "extraction_warnings": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Missing, unreadable, or ambiguous items.",
        },
    },
    "required": [
        *TEXT_FIELDS,
        *NUMBER_FIELDS,
        "line_items",
        "has_conflicts",
        "extraction_warnings",
    ],
}

EXTRACTION_PROMPT = """
Extract the fields of this supplier invoice for an accounts payable review.

Use only text that is visible in the PDF.
If a value is missing, unreadable, or not explicit, set that field's value to null and its confidence to low.
Do not guess, and do not fill a gap from general knowledge.
Set vendor_id only when an ID is explicitly printed. Otherwise leave it null.
Copy invoice_number and po_number exactly as printed, including letters, zeros, and hyphens.
Copy dates as printed. Do not reformat them.
subtotal is the amount before tax, tax_amount is the tax only, and total_amount is the final amount due.
Do not calculate a missing subtotal, tax amount, line total, or final total from the other figures.
Return a number without currency symbols or thousands separators only when that number is printed.
If two printed values conflict, set the affected value to null, set confidence to low, set has_conflicts to true, and describe the conflict in extraction_warnings.
Use confidence high when the value is clearly printed, medium when it is readable but uncertain, and low when it is missing or conflicting.
Add one short extraction_warnings entry for every missing, unreadable, or ambiguous field.
Use an empty line_items list when the invoice has no line rows. Do not invent rows.
"""


def extract_invoice(uploaded_file, progress_callback=None):
    """Extract and normalize one PDF using Gemini with bounded transient retries."""
    try:
        pdf_bytes = _read_pdf_bytes(uploaded_file)
    except ValueError as exc:
        return _failure(str(exc), "invalid_pdf")

    api_key, key_error = _read_api_key()
    if key_error:
        return _failure(key_error, "invalid_api_key")

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return _failure(
            "The google-genai package is not installed. "
            "Install the packages in requirements.txt, then restart the app.",
            "configuration",
        )

    try:
        # Disable SDK-internal retries so the visible loop handles all retries.
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(
                    attempts=1,
                    http_status_codes=list(RETRYABLE_HTTP_STATUS_CODES),
                )
            ),
        )
    except Exception as exc:
        category, _ = _classify_error(exc)
        return _failure(
            _user_error_message(category, PRIMARY_MODEL, exc, api_key),
            category,
        )

    contents = [
        EXTRACTION_PROMPT,
        types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
    ]
    config = types.GenerateContentConfig(
        temperature=0,
        response_mime_type="application/json",
        response_json_schema=INVOICE_SCHEMA,
        max_output_tokens=8192,
    )

    response, primary_failure = _generate_with_retries(
        client,
        PRIMARY_MODEL,
        contents,
        config,
        progress_callback,
    )
    fallback_failure = None
    if (
        response is None
        and primary_failure["category"] in RETRYABLE_FAILURE_CATEGORIES
    ):
        _notify(
            progress_callback,
            f"{PRIMARY_MODEL} is still unavailable. Trying fallback model {FALLBACK_MODEL}.",
        )
        response, fallback_failure = _generate_with_retries(
            client,
            FALLBACK_MODEL,
            contents,
            config,
            progress_callback,
        )

    if response is None:
        if (
            fallback_failure
            and primary_failure["category"] in RETRYABLE_FAILURE_CATEGORIES
            and fallback_failure["category"] in RETRYABLE_FAILURE_CATEGORIES
        ):
            pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
            try:
                demo_invoice = _cached_demo_invoice(pdf_sha256)
            except ValueError as exc:
                return _failure(
                    f"The cached demo extraction for this exact PDF is invalid: {exc}",
                    "invalid_demo_cache",
                )
            if demo_invoice is not None:
                _notify(
                    progress_callback,
                    "Using exact-match cached demo extraction; sending it through normal validation.",
                )
                return {
                    "ok": True,
                    "error": None,
                    "invoice": demo_invoice,
                    "source": "demo",
                    "message": "DEMO FALLBACK — CACHED EXTRACTION, NOT LIVE AI",
                }

        failure = fallback_failure or primary_failure
        return _failure(
            _final_model_error(primary_failure, fallback_failure, api_key),
            failure["category"],
        )

    payload, parse_error = _parse_model_json(response)
    if parse_error:
        return _failure(parse_error, "invalid_response")

    try:
        invoice = _normalize_invoice(payload)
    except ValueError as exc:
        return _failure(str(exc), "invalid_response")

    return {"ok": True, "error": None, "invoice": invoice, "source": "gemini"}


def _failure(message, category="unexpected"):
    return {
        "ok": False,
        "error": message,
        "error_category": category,
        "invoice": None,
        "source": None,
    }


def _notify(progress_callback, message):
    if progress_callback is not None:
        progress_callback(message)


def _generate_with_retries(client, model, contents, config, progress_callback):
    for attempt in range(1, MAX_ATTEMPTS_PER_MODEL + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
            return response, None
        except Exception as exc:
            category, retryable = _classify_error(exc)
            if not retryable or attempt == MAX_ATTEMPTS_PER_MODEL:
                return None, {"category": category, "exception": exc}

            retry_messages = {
                "temporary": "Gemini is temporarily busy. Retrying automatically",
                "rate_limit": "Gemini is rate-limiting requests. Retrying automatically",
                "network": "Gemini connection timed out. Retrying automatically",
            }
            message = retry_messages.get(
                category,
                "Gemini request failed temporarily. Retrying automatically",
            )
            _notify(
                progress_callback,
                f"{message} (attempt {attempt + 1} of {MAX_ATTEMPTS_PER_MODEL}).",
            )
            delay = min(
                INITIAL_RETRY_DELAY_SECONDS * (2 ** (attempt - 1)),
                MAX_RETRY_DELAY_SECONDS,
            )
            delay *= random.uniform(1.0, 1.25)
            time.sleep(min(delay, MAX_RETRY_DELAY_SECONDS))

    raise RuntimeError("Gemini retry loop exited without a response or error.")


def _classify_error(exc):
    """Return (category, retryable) without exposing exception details."""
    message = str(getattr(exc, "message", None) or exc).casefold()
    status = str(getattr(exc, "status", "") or "").upper()
    code = getattr(exc, "code", None)

    if _is_network_error(exc):
        return "network", True
    if (
        code == 401
        or status == "UNAUTHENTICATED"
        or any(
            phrase in message
            for phrase in ("api key not valid", "invalid api key", "api_key_invalid")
        )
    ):
        return "invalid_api_key", False
    if (
        code == 404
        or status == "NOT_FOUND"
        or (
            "model" in message
            and any(
                phrase in message
                for phrase in ("not found", "unsupported", "not supported")
            )
        )
    ):
        return "unsupported_model", False
    if code == 429 and any(phrase in message for phrase in ("quota", "billing")):
        return "quota", False
    if code in RETRYABLE_HTTP_STATUS_CODES:
        return ("rate_limit" if code == 429 else "temporary"), True
    if code == 400:
        if "pdf" in message and any(
            phrase in message
            for phrase in (
                "invalid",
                "unreadable",
                "corrupt",
                "unsupported",
                "parse",
                "could not read",
            )
        ):
            return "invalid_pdf", False
        return "invalid_request", False
    if code == 403 or status == "PERMISSION_DENIED":
        return "invalid_api_key", False
    return "unexpected", False


def _is_network_error(exc):
    network_error_names = {
        "ConnectError",
        "ConnectTimeout",
        "PoolTimeout",
        "ReadTimeout",
        "Timeout",
        "TimeoutError",
        "TimeoutException",
        "TransportError",
        "WriteTimeout",
    }
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    return any(
        exception_type.__name__ in network_error_names
        for exception_type in type(exc).__mro__
    )


def _cached_demo_invoice(pdf_sha256):
    cached_payload = DEMO_EXTRACTIONS.get(pdf_sha256)
    if not isinstance(cached_payload, dict):
        return None
    return _normalize_invoice(copy.deepcopy(cached_payload))


def _user_error_message(category, model, exc=None, api_key=None):
    if category == "invalid_api_key":
        return (
            "Gemini rejected the API key or its permissions. Check GEMINI_API_KEY "
            "in .streamlit/secrets.toml, confirm the Gemini API is enabled, and "
            "verify the key can use the configured model."
        )
    if category == "quota":
        return (
            "The Gemini API quota or billing limit has been reached. Check the "
            "project's quota and billing status before retrying."
        )
    if category == "rate_limit":
        return (
            f"Gemini rate limits were reached for {model} after automatic retries. "
            "Wait briefly, then choose Retry extraction."
        )
    if category == "temporary":
        return (
            f"Gemini is temporarily overloaded on {model}. Automatic retries were "
            "exhausted; try again in a few minutes."
        )
    if category == "network":
        return (
            "The connection to Gemini timed out after automatic retries. Check the "
            "network connection, then choose Retry extraction."
        )
    if category == "unsupported_model":
        return (
            f"Gemini does not support model {model} for this request. Check the "
            "configured model name and its API availability."
        )
    if category == "invalid_pdf":
        if exc is not None and isinstance(exc, ValueError):
            return str(exc)
        return "Gemini could not read this PDF. Check that it is a valid, readable invoice PDF."
    if category == "invalid_request":
        return (
            "Gemini rejected the extraction request. Check that the PDF is readable "
            "and the configured model supports structured output."
        )
    if category == "configuration":
        return (
            "Gemini extraction could not be configured. Check the installed "
            "google-genai package and application settings."
        )
    if exc is not None:
        safe_detail = _public_error_text(exc, api_key)
        if safe_detail:
            return f"An unexpected Gemini error occurred. Try again. Details: {safe_detail}"
    return "An unexpected error occurred during invoice extraction. Try again."


def _final_model_error(primary_failure, fallback_failure, api_key):
    if fallback_failure is None:
        return _user_error_message(
            primary_failure["category"],
            PRIMARY_MODEL,
            primary_failure["exception"],
            api_key,
        )
    if (
        primary_failure["category"] in RETRYABLE_FAILURE_CATEGORIES
        and fallback_failure["category"] in RETRYABLE_FAILURE_CATEGORIES
    ):
        if fallback_failure["category"] == "quota":
            return _user_error_message("quota", FALLBACK_MODEL)
        if fallback_failure["category"] == "rate_limit":
            return _user_error_message("rate_limit", FALLBACK_MODEL)
        return (
            "Gemini is temporarily unavailable. Automatic retries on both the "
            "primary and fallback models were exhausted. Wait briefly, then choose "
            "Retry extraction."
        )

    return (
        f"The primary model {PRIMARY_MODEL} was unavailable. "
        + _user_error_message(
            fallback_failure["category"],
            FALLBACK_MODEL,
            fallback_failure["exception"],
            api_key,
        )
    )


def _read_pdf_bytes(uploaded_file):
    if uploaded_file is None:
        raise ValueError("No PDF was uploaded.")

    try:
        pdf_bytes = uploaded_file.getvalue()
    except Exception as exc:
        raise ValueError("The uploaded file could not be read.") from exc

    if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
        raise ValueError("The uploaded PDF is empty.")

    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ValueError(
            "This PDF is larger than 20 MB. Choose a smaller invoice file."
        )

    if not pdf_bytes[:1024].lstrip().startswith(b"%PDF"):
        raise ValueError(
            "This file does not look like a valid PDF. Upload a PDF invoice."
        )

    return pdf_bytes


def _read_api_key():
    """Return (key, error_message). The key is never included in the message."""
    try:
        import streamlit as st
        from streamlit.errors import StreamlitSecretNotFoundError
    except ImportError:
        return None, "Streamlit is not installed, so the API key cannot be read."

    try:
        raw_key = st.secrets["GEMINI_API_KEY"]
    except (KeyError, StreamlitSecretNotFoundError, Exception):
        return None, MISSING_KEY_MESSAGE

    key = str(raw_key).strip() if raw_key is not None else ""
    if not key or key == PLACEHOLDER_API_KEY:
        return None, MISSING_KEY_MESSAGE

    return key, None


def _public_error_text(exc, api_key):
    text = getattr(exc, "message", None) or str(exc)
    text = " ".join(text.split())
    if api_key and api_key in text:
        text = text.replace(api_key, "[hidden]")
    if not text:
        text = "No details were returned."
    return text[:400]


def _parse_model_json(response):
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, dict):
        return parsed, None

    raw_text = getattr(response, "text", None)
    if raw_text is None or not str(raw_text).strip():
        return None, "Gemini returned an empty response. Try the extraction again."

    text = str(raw_text).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None, (
            "Gemini returned a response that was not valid JSON. "
            "Try the extraction again."
        )

    return payload, None


def _normalize_invoice(payload):
    if not isinstance(payload, dict):
        raise ValueError("Gemini returned JSON, but it was not an invoice object.")

    warnings = []
    raw_warnings = payload.get("extraction_warnings")
    if isinstance(raw_warnings, list):
        for item in raw_warnings:
            if isinstance(item, str) and item.strip():
                warnings.append(item.strip())
    else:
        warnings.append("The extraction did not include a warning list.")

    invoice = {}
    for field_name in TEXT_FIELDS:
        invoice[field_name] = _normalize_field(
            payload.get(field_name),
            field_name,
            kind="text",
            warnings=warnings,
        )
    for field_name in NUMBER_FIELDS:
        invoice[field_name] = _normalize_field(
            payload.get(field_name),
            field_name,
            kind="number",
            warnings=warnings,
        )

    invoice["line_items"] = _normalize_line_items(payload.get("line_items"), warnings)
    invoice["has_conflicts"] = _normalize_conflicts(payload.get("has_conflicts"), warnings)
    invoice["extraction_warnings"] = _unique_warnings(warnings)
    return invoice


def _normalize_field(raw_field, field_name, kind, warnings):
    label = field_name.replace("_", " ")

    if not isinstance(raw_field, dict):
        warnings.append(f"{label} was missing from the extraction response.")
        return {"value": None, "confidence": "low"}

    value, problem = _clean_value(raw_field.get("value"), kind)
    confidence = _clean_confidence(raw_field.get("confidence"), problem)
    if value is None:
        confidence = "low"

    if problem == "invalid":
        warnings.append(f"{label} could not be read as a {kind} value.")
    elif problem == "converted":
        warnings.append(
            f"{label} was returned as a number, so the original printed formatting may be lost."
        )
    elif value is None and not _warnings_mention(warnings, field_name):
        warnings.append(f"{label} was missing or unreadable.")

    return {"value": value, "confidence": confidence}


def _clean_value(value, kind):
    if value is None:
        return None, None

    if kind == "text":
        if isinstance(value, str):
            cleaned = value.strip()
            return (cleaned or None), None
        if isinstance(value, bool):
            return None, "invalid"
        if isinstance(value, (int, float)):
            return str(value), "converted"
        return None, "invalid"

    if isinstance(value, bool):
        return None, "invalid"
    if isinstance(value, (int, float)):
        return value, None
    if isinstance(value, str) and re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", value.strip()):
        stripped = value.strip()
        if "." in stripped:
            return float(stripped), None
        return int(stripped), None
    return None, "invalid"


def _clean_confidence(raw_confidence, problem):
    if problem:
        return "low"
    if isinstance(raw_confidence, str):
        confidence = raw_confidence.strip().lower()
        if confidence in CONFIDENCE_LEVELS:
            return confidence
    return "low"


def _normalize_line_items(raw_items, warnings):
    if raw_items is None:
        warnings.append("No line items were included in the extraction response.")
        return []
    if not isinstance(raw_items, list):
        warnings.append("Line items were not returned as a list.")
        return []

    line_items = []
    for index, raw_item in enumerate(raw_items, start=1):
        if not isinstance(raw_item, dict):
            warnings.append(f"Line item {index} was skipped because it was not readable.")
            continue
        line_items.append(
            {
                "description": _normalize_field(
                    raw_item.get("description"),
                    f"line item {index} description",
                    kind="text",
                    warnings=warnings,
                ),
                "quantity": _normalize_field(
                    raw_item.get("quantity"),
                    f"line item {index} quantity",
                    kind="number",
                    warnings=warnings,
                ),
                "unit_price": _normalize_field(
                    raw_item.get("unit_price"),
                    f"line item {index} unit price",
                    kind="number",
                    warnings=warnings,
                ),
                "tax_rate": _normalize_field(
                    raw_item.get("tax_rate"),
                    f"line item {index} tax rate",
                    kind="number",
                    warnings=warnings,
                ),
                "line_total": _normalize_field(
                    raw_item.get("line_total"),
                    f"line item {index} line total",
                    kind="number",
                    warnings=warnings,
                ),
            }
        )
    return line_items


def _normalize_conflicts(raw_flag, warnings):
    conflict_words = ("conflict", "ambiguous", "disagree", "mismatch")
    mentioned = any(
        word in warning.lower()
        for warning in warnings
        for word in conflict_words
    )
    if not isinstance(raw_flag, bool):
        warnings.append("The response did not include a flag for unclear values.")
        return mentioned
    return raw_flag or mentioned


def _warnings_mention(warnings, field_name):
    needles = {field_name.lower(), field_name.replace("_", " ").lower()}
    return any(
        any(needle in warning.lower() for needle in needles)
        for warning in warnings
    )


def _unique_warnings(warnings):
    unique = []
    seen = set()
    for warning in warnings:
        if warning not in seen:
            seen.add(warning)
            unique.append(warning)
    return unique
