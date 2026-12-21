from __future__ import annotations

from contextlib import redirect_stderr
from datetime import date, timedelta
from io import StringIO
import hashlib
import json
import unittest
from unittest.mock import Mock

import requests

from a4c_common.ufip import (
    UFIP_CUSTOM_URL,
    _fetch_validated_contract_page,
    _log_ufip_http_response,
    fetch_rotterdam_gazole,
)


FORM = """<html><title>UFIP :: Période personnalisée</title>
Cotations Rotterdam (€ /litre) Source : Thomson-Reuters (moyennes mobiles sur 5 jours)
<input name="ufp_token" value="TOKEN_DO_NOT_LOG">
<input name="cotations[gazole]">
</html>"""
CHALLENGE = """<html><title>One moment, please...</title>
Please wait while your request is being verified...
<script src="/cdn-cgi/challenge-platform/private"></script>
SECRET_BODY_DO_NOT_LOG</html>"""


def reply(body, *, status=200, url=UFIP_CUSTOM_URL, headers=None):
    response = requests.Response()
    response.status_code = status
    response.url = url
    response._content = body.encode("utf-8") if isinstance(body, str) else body
    response.encoding = "utf-8"
    response.elapsed = timedelta(milliseconds=125)
    response.headers.update({"Content-Type": "text/html; charset=utf-8"})
    response.headers.update(headers or {})
    return response


def records(output):
    return [
        json.loads(line.removeprefix("UFIP_HTTP_DIAGNOSTIC "))
        for line in output.getvalue().splitlines()
        if line.startswith("UFIP_HTTP_DIAGNOSTIC ")
    ]


class UfipHttpDiagnosticTests(unittest.TestCase):
    def test_challenge_200_then_valid_form_records_both_without_extra_requests(self):
        session = Mock()
        challenge = reply(CHALLENGE, headers={
            "CF-Mitigated": "challenge", "Server": "cloudflare", "CF-Ray": "RAY_DO_NOT_LOG",
            "Set-Cookie": "COOKIE_DO_NOT_LOG",
        })
        valid = reply(FORM)
        session.get.side_effect = [challenge, valid]
        output = StringIO()
        with redirect_stderr(output):
            self.assertIs(_fetch_validated_contract_page(session), valid)
        self.assertEqual(session.get.call_count, 2)
        session.post.assert_not_called()
        first, retry = records(output)
        self.assertEqual(first["stage"], "form_initial")
        self.assertEqual(first["http_status"], 200)
        self.assertEqual(first["elapsed_ms"], 125)
        self.assertTrue(first["cf_mitigated_challenge"])
        self.assertTrue(first["html"]["challenge_text"])
        self.assertTrue(first["html"]["cloudflare_challenge_markup"])
        self.assertEqual(first["html"]["title_kind"], "challenge")
        self.assertFalse(first["html"]["rotterdam_label"])
        self.assertEqual(retry["stage"], "form_browser_header_retry")
        self.assertTrue(retry["html"]["rotterdam_label"])
        self.assertTrue(retry["html"]["eur_per_litre_label"])
        self.assertTrue(retry["html"]["thomson_reuters_label"])
        self.assertTrue(retry["html"]["five_day_average_label"])
        self.assertTrue(retry["html"]["gazole_field_present"])
        self.assertTrue(retry["html"]["token_value_present"])
        for secret in ("TOKEN_DO_NOT_LOG", "SECRET_BODY_DO_NOT_LOG", "RAY_DO_NOT_LOG", "COOKIE_DO_NOT_LOG"):
            self.assertNotIn(secret, output.getvalue())

    def test_http_failure_is_reported_before_raise_for_status(self):
        session = Mock()
        session.get.return_value = reply(CHALLENGE, status=403)
        output = StringIO()
        with redirect_stderr(output), self.assertRaises(requests.HTTPError):
            _fetch_validated_contract_page(session)
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(records(output)[0]["http_status"], 403)

    def test_redirect_metadata_is_redacted_and_body_is_only_fingerprinted(self):
        response = reply(
            FORM,
            url="https://valeurs.ufip.fr/datas/custom?token=QUERY_DO_NOT_LOG#FRAGMENT_DO_NOT_LOG",
            headers={"Set-Cookie": "COOKIE_DO_NOT_LOG"},
        )
        response.history = [
            reply("", status=302, url="https://USER_DO_NOT_LOG:PASS_DO_NOT_LOG@valeurs.ufip.fr/cdn-cgi/PATH_DO_NOT_LOG"),
            reply("", status=302, url="https://HOST_DO_NOT_LOG.example/path"),
        ]
        output = StringIO()
        with redirect_stderr(output):
            _log_ufip_http_response(response, "form_initial")
        row = records(output)[0]
        self.assertEqual(row["final_url"], UFIP_CUSTOM_URL)
        self.assertEqual(row["redirect_count"], 2)
        self.assertEqual(row["redirects"], [
            {"status": 302, "url": "https://valeurs.ufip.fr/cdn-cgi/[redacted]"},
            {"status": 302, "url": "[other origin]"},
        ])
        self.assertEqual(row["body_sha256"], hashlib.sha256(response.content).hexdigest())
        self.assertEqual(row["body_bytes"], len(response.content))
        self.assertNotIn("DO_NOT_LOG", output.getvalue())

    def test_two_challenges_preserve_existing_fail_closed_error(self):
        session = Mock()
        session.get.side_effect = [reply(CHALLENGE), reply(CHALLENGE)]
        output = StringIO()
        with redirect_stderr(output), self.assertRaisesRegex(
            RuntimeError, "UFIP source contract unavailable after browser-header retry"
        ):
            _fetch_validated_contract_page(session)
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(len(records(output)), 2)

    def test_export_post_refusal_still_fails_xlsx_validation(self):
        session = Mock()
        session.headers = {}
        session.get.return_value = reply(FORM)
        session.post.return_value = reply(CHALLENGE)
        output = StringIO()
        with redirect_stderr(output), self.assertRaisesRegex(ValueError, "not an XLSX ZIP container"):
            fetch_rotterdam_gazole(date(2026, 12, 1), date(2026, 12, 21), session=session)
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(session.post.call_count, 1)
        first, export = records(output)
        self.assertEqual(export["stage"], "export_post")
        self.assertFalse(export["zip_signature"])
        self.assertTrue(export["html"]["challenge_text"])
        self.assertNotIn("DO_NOT_LOG", output.getvalue())

    def test_binary_export_diagnostic_does_not_decode_or_print_body(self):
        response = reply(b"PKSECRET_BINARY_DO_NOT_LOG", headers={
            "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        })
        output = StringIO()
        with redirect_stderr(output):
            _log_ufip_http_response(response, "export_post")
        row = records(output)[0]
        self.assertTrue(row["zip_signature"])
        self.assertNotIn("html", row)
        self.assertNotIn("DO_NOT_LOG", output.getvalue())

    def test_diagnostic_error_does_not_change_successful_validation(self):
        response = reply(FORM, url="https://[broken")
        session = Mock()
        session.get.return_value = response
        output = StringIO()
        with redirect_stderr(output):
            self.assertIs(_fetch_validated_contract_page(session), response)
        self.assertEqual(session.get.call_count, 1)
        self.assertIn("UFIP_HTTP_DIAGNOSTIC unavailable", output.getvalue())
        self.assertNotIn("broken", output.getvalue())


if __name__ == "__main__":
    unittest.main()
