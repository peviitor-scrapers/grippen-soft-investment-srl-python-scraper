"""Offline tests for the resilient 9to5.ro helper."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import nine_to_five  # noqa: E402


HTML = (
    '<html><body>'
    '<a href="https://www.9to5.ro/loc-de-munca/job-unu/">Job 1</a>'
    '<a href="https://www.9to5.ro/loc-de-munca/job-doi/">Job 2</a>'
    '<a href="https://www.9to5.ro/loc-de-munca/job-unu/">Job 1 again</a>'
    '</body></html>'
)


class TestFetchRows(unittest.TestCase):
    def test_rest_json(self):
        original = nine_to_five.get_text
        nine_to_five.get_text = lambda url, **kw: '[{"link": "u", "status": "publish"}]'
        try:
            rows = nine_to_five.fetch_rows("TEST", "https://example.test/api", pause=0)
            self.assertEqual(rows, [{"link": "u", "status": "publish"}])
        finally:
            nine_to_five.get_text = original

    def test_html_fallback_after_retries(self):
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if "wp-json" in url:
                return "<html>503 Cloudflare</html>"
            return HTML

        original = nine_to_five.get_text
        nine_to_five.get_text = fake_get
        try:
            rows = nine_to_five.fetch_rows("TEST", "https://example.test/api", pause=0)
            self.assertEqual([r["link"] for r in rows], [
                "https://www.9to5.ro/loc-de-munca/job-unu/",
                "https://www.9to5.ro/loc-de-munca/job-doi/",
            ])
            self.assertEqual(len(calls), 4)  # 3 REST + 1 HTML
            self.assertIn("?s=TEST", calls[-1])
        finally:
            nine_to_five.get_text = original

    def test_blocked_source_does_not_crash_workflow(self):
        """403 pe REST și pe HTML -> listă goală, nu excepție."""
        def fake_get(url, **kwargs):
            raise nine_to_five.urllib.error.HTTPError(url, 403, "Forbidden", {}, None)

        original = nine_to_five.get_text
        nine_to_five.get_text = fake_get
        try:
            with patch.object(nine_to_five.time, "sleep"):
                rows = nine_to_five.fetch_rows("TEST", "https://example.test/api", pause=0)
            self.assertEqual(rows, [])
        finally:
            nine_to_five.get_text = original

    def test_job_urls_only_publish(self):
        rows = [
            {"link": "a", "status": "publish"},
            {"link": "b", "status": "expired"},
        ]
        original = nine_to_five.fetch_rows
        nine_to_five.fetch_rows = lambda *a, **kw: rows
        try:
            self.assertEqual(nine_to_five.fetch_job_urls("TEST"), ["a"])
        finally:
            nine_to_five.fetch_rows = original


if __name__ == "__main__":
    unittest.main()
