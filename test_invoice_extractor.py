import hashlib
import unittest
from unittest.mock import patch

from google.genai import errors

import invoice_extractor


class FakeUpload:
    def __init__(self, data=b"%PDF-1.7\ninvoice"):
        self._data = data

    def getvalue(self):
        return self._data


def valid_payload():
    payload = {}
    for field in invoice_extractor.TEXT_FIELDS:
        payload[field] = {"value": f"sample-{field}", "confidence": "high"}
    for field in invoice_extractor.NUMBER_FIELDS:
        payload[field] = {"value": 100, "confidence": "high"}
    payload.update(
        {
            "line_items": [],
            "has_conflicts": False,
            "extraction_warnings": [],
        }
    )
    return payload


def service_error(code=503, message="The service is temporarily unavailable."):
    status = {
        429: "RESOURCE_EXHAUSTED",
        500: "INTERNAL",
        502: "BAD_GATEWAY",
        503: "UNAVAILABLE",
        504: "DEADLINE_EXCEEDED",
    }.get(code, "UNAVAILABLE")
    return errors.ServerError(
        code,
        {"error": {"code": code, "status": status, "message": message}},
    )


class InvoiceExtractorRetryTests(unittest.TestCase):
    def setUp(self):
        self.upload = FakeUpload()
        self.progress = []
        self.key_patch = patch.object(
            invoice_extractor,
            "_read_api_key",
            return_value=("test-api-key-never-displayed", None),
        )
        self.key_patch.start()
        self.sleep_patch = patch.object(invoice_extractor.time, "sleep")
        self.sleep = self.sleep_patch.start()
        self.random_patch = patch.object(
            invoice_extractor.random, "uniform", return_value=1.0
        )
        self.random_patch.start()

    def tearDown(self):
        self.random_patch.stop()
        self.sleep_patch.stop()
        self.key_patch.stop()

    def run_with_responses(self, responses):
        with patch("google.genai.Client") as client_factory:
            generate = client_factory.return_value.models.generate_content
            generate.side_effect = responses
            result = invoice_extractor.extract_invoice(
                self.upload,
                progress_callback=self.progress.append,
            )
        return result, generate.call_args_list

    def response(self):
        return type("Response", (), {"parsed": valid_payload(), "text": None})()

    def test_primary_model_succeeds_immediately(self):
        result, calls = self.run_with_responses([self.response()])

        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "gemini")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs["model"], invoice_extractor.PRIMARY_MODEL)

    def test_primary_retries_temporary_error_then_succeeds(self):
        result, calls = self.run_with_responses(
            [service_error(503), self.response()]
        )

        self.assertTrue(result["ok"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            [call.kwargs["model"] for call in calls],
            [invoice_extractor.PRIMARY_MODEL] * 2,
        )
        self.sleep.assert_called_once()
        self.assertTrue(any("Retrying automatically" in item for item in self.progress))

    def test_network_timeout_is_retried(self):
        result, calls = self.run_with_responses(
            [TimeoutError("network timeout"), self.response()]
        )

        self.assertTrue(result["ok"])
        self.assertEqual(len(calls), 2)
        self.assertTrue(any("connection timed out" in item for item in self.progress))

    def test_transient_http_status_codes_are_retried(self):
        for code in (408, 500, 502, 504, 529):
            with self.subTest(code=code):
                self.sleep.reset_mock()
                result, calls = self.run_with_responses(
                    [service_error(code), self.response()]
                )
                self.assertTrue(result["ok"])
                self.assertEqual(len(calls), 2)
                self.sleep.assert_called_once()

    def test_rate_limit_retries_but_quota_error_does_not(self):
        rate_limit = errors.ServerError(
            429,
            {
                "error": {
                    "code": 429,
                    "status": "RESOURCE_EXHAUSTED",
                    "message": "Too many requests; retry shortly.",
                }
            },
        )
        result, calls = self.run_with_responses([rate_limit, self.response()])
        self.assertTrue(result["ok"])
        self.assertEqual(len(calls), 2)

        quota = errors.ServerError(
            429,
            {
                "error": {
                    "code": 429,
                    "status": "RESOURCE_EXHAUSTED",
                    "message": "Quota exceeded for this project.",
                }
            },
        )
        result, calls = self.run_with_responses([quota])
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_category"], "quota")
        self.assertEqual(len(calls), 1)
        self.sleep.assert_called_once()

    def test_unsupported_model_is_not_retried(self):
        unsupported = errors.ClientError(
            404,
            {
                "error": {
                    "code": 404,
                    "status": "NOT_FOUND",
                    "message": "The requested model was not found.",
                }
            },
        )
        result, calls = self.run_with_responses([unsupported])

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_category"], "unsupported_model")
        self.assertEqual(len(calls), 1)
        self.sleep.assert_not_called()

    def test_fallback_succeeds_after_primary_retries_are_exhausted(self):
        result, calls = self.run_with_responses(
            [service_error(503) for _ in range(invoice_extractor.MAX_ATTEMPTS_PER_MODEL)]
            + [self.response()]
        )

        self.assertTrue(result["ok"])
        self.assertEqual(
            [call.kwargs["model"] for call in calls],
            [invoice_extractor.PRIMARY_MODEL]
            * invoice_extractor.MAX_ATTEMPTS_PER_MODEL
            + [invoice_extractor.FALLBACK_MODEL],
        )
        self.assertTrue(any(invoice_extractor.FALLBACK_MODEL in item for item in self.progress))

    def test_both_models_fail_with_clear_temporary_error(self):
        responses = [
            service_error(503)
            for _ in range(invoice_extractor.MAX_ATTEMPTS_PER_MODEL * 2)
        ]
        result, calls = self.run_with_responses(responses)

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_category"], "temporary")
        self.assertIn("both the primary and fallback models", result["error"])
        self.assertEqual(len(calls), invoice_extractor.MAX_ATTEMPTS_PER_MODEL * 2)
        self.assertNotIn("test-api-key-never-displayed", result["error"])

    def test_invalid_api_key_is_not_retried_or_fallen_back(self):
        auth_error = errors.ClientError(
            401,
            {
                "error": {
                    "code": 401,
                    "status": "UNAUTHENTICATED",
                    "message": "API key not valid",
                }
            },
        )
        result, calls = self.run_with_responses([auth_error])

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_category"], "invalid_api_key")
        self.assertEqual(len(calls), 1)
        self.sleep.assert_not_called()

    def test_unknown_pdf_never_uses_cached_demo_extraction(self):
        known_hash = hashlib.sha256(b"%PDF-1.7\nknown sample").hexdigest()
        with patch.dict(
            invoice_extractor.DEMO_EXTRACTIONS,
            {known_hash: valid_payload()},
            clear=True,
        ):
            responses = [
                service_error(503)
                for _ in range(invoice_extractor.MAX_ATTEMPTS_PER_MODEL * 2)
            ]
            result, _ = self.run_with_responses(responses)

        self.assertFalse(result["ok"])
        self.assertIsNone(result["source"])

    def test_exact_hash_can_use_cached_demo_extraction_after_model_outage(self):
        digest = hashlib.sha256(self.upload.getvalue()).hexdigest()
        cached_invoice = valid_payload()
        with patch.dict(
            invoice_extractor.DEMO_EXTRACTIONS,
            {digest: cached_invoice},
            clear=True,
        ):
            responses = [
                service_error(503)
                for _ in range(invoice_extractor.MAX_ATTEMPTS_PER_MODEL * 2)
            ]
            result, _ = self.run_with_responses(responses)

        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "demo")
        self.assertEqual(result["invoice"], cached_invoice)
        self.assertEqual(
            result["message"],
            "DEMO FALLBACK — CACHED EXTRACTION, NOT LIVE AI",
        )


if __name__ == "__main__":
    unittest.main()
