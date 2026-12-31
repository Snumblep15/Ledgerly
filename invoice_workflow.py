from invoice_extractor import extract_invoice
from invoice_validator import validate_invoice


def process_uploaded_invoice(uploaded_file, file_sha256, progress_callback=None):
    """Extract once, then validate every successful result exactly once."""
    extraction = extract_invoice(
        uploaded_file,
        progress_callback=progress_callback,
    )
    validation = None
    if extraction.get("ok"):
        validation = validate_invoice(
            extraction.get("invoice"),
            file_name=uploaded_file.name,
            file_sha256=file_sha256,
        )
    return extraction, validation
