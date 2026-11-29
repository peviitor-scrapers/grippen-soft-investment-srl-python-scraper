import io
import json
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scraper  # noqa: E402

JOB_URL = "https://www.9to5.ro/loc-de-munca/vanzator-114/"


def job_page(employer="GRIPPEN SOFT INVESTMENT SRL", posted=None, valid_through=None,
             title="Vânzator", locality="Voluntari"):
    posted = posted or date.today().isoformat()
    valid = f', "validThrough": "{valid_through}"' if valid_through else ""
    return f"""<!doctype html><html><body>
<script type="application/ld+json">
{{"@context":"https://schema.org","@type":"JobPosting","title":"{title}",
 "url":"{JOB_URL}","datePosted":"{posted}"{valid},
 "hiringOrganization":{{"@type":"Organization","name":"{employer}"}},
 "jobLocation":{{"@type":"Place","address":{{"@type":"PostalAddress",
 "addressLocality":"{locality}","addressRegion":"Ilfov","addressCountry":"RO"}}}}}}
</script>
</body></html>"""


def listing(link=JOB_URL):
    return {"id": 14110, "link": link, "title": {"rendered": "Vânzator"}}


class TestParseJob(unittest.TestCase):
    def test_fields(self):
        parsed = scraper.parse_job(scraper.find_jobposting(job_page()))
        self.assertEqual(parsed["title"], "Vânzator")
        self.assertEqual(parsed["employer"], "GRIPPEN SOFT INVESTMENT SRL")
        self.assertEqual(parsed["locality"], "Voluntari")
        self.assertEqual(parsed["posted"], date.today().isoformat())
        self.assertEqual(parsed["url"], JOB_URL)

    def test_graph_container(self):
        page = ('<script type="application/ld+json">{"@graph":['
                '{"@type":"WebSite"},{"@type":"JobPosting","title":"X","url":"u"}]}'
                '</script>')
        self.assertEqual(scraper.find_jobposting(page)["title"], "X")

    def test_fallback_url(self):
        parsed = scraper.parse_job(scraper.find_jobposting(job_page().replace(
            f'"url":"{JOB_URL}"', '"url":null')), JOB_URL)
        self.assertEqual(parsed["url"], JOB_URL)

    def test_iso_datetime_posted_is_truncated(self):
        parsed = scraper.parse_job(scraper.find_jobposting(job_page(
            posted="2026-11-13T19:16:12+02:00")))
        self.assertEqual(parsed["posted"], "2026-11-13")


class TestValidation(unittest.TestCase):
    def test_target_only_grippen(self):
        self.assertTrue(scraper.is_target_job(scraper.parse_job(
            scraper.find_jobposting(job_page()))))
        self.assertTrue(scraper.is_target_job(scraper.parse_job(
            scraper.find_jobposting(job_page(employer="SC GRIPPEN SOFT INVESTMENT SRL")))))
        self.assertFalse(scraper.is_target_job(scraper.parse_job(
            scraper.find_jobposting(job_page(employer="ALTA FIRMA SRL")))))

    def test_localitate_normata(self):
        self.assertEqual(scraper.normalize_locality("MUNICIPIUL VOLUNTARI"), "Voluntari")
        self.assertEqual(scraper.normalize_locality("Voluntari, Ilfov"), "Voluntari")

    def test_fresh_180_days(self):
        today = date(2026, 11, 28)
        self.assertTrue(scraper.is_fresh({"posted": "2026-11-13"}, today))
        self.assertFalse(scraper.is_fresh(
            {"posted": (today - timedelta(days=181)).isoformat()}, today))
        self.assertFalse(scraper.is_fresh({"posted": ""}, today))

    def test_expired(self):
        self.assertFalse(scraper.is_fresh(
            {"posted": date.today().isoformat(),
             "valid_through": (date.today() - timedelta(days=1)).isoformat()}))
        self.assertTrue(scraper.is_fresh(
            {"posted": "2026-11-13", "valid_through": "2026-12-13"},
            date(2026, 11, 28)))


class TestBuildJob(unittest.TestCase):
    def test_fields(self):
        built = scraper.build_job(scraper.parse_job(scraper.find_jobposting(job_page())))
        self.assertEqual(built["company"], "GRIPPEN SOFT INVESTMENT SRL")
        self.assertEqual(built["cif"], "26978480")
        self.assertEqual(built["location"], ["Voluntari"])
        self.assertEqual(built["status"], "scraped")
        self.assertRegex(built["date"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_no_personal_data(self):
        built = scraper.build_job(scraper.parse_job(scraper.find_jobposting(job_page())))
        for key in ("email", "phone", "cv", "person", "contact"):
            self.assertNotIn(key, built)


class TestRobustSource(unittest.TestCase):
    def test_anti_duplicate_endpoint_uses_cif(self):
        self.assertIn("cif=26978480", scraper.PEVIITOR_SEARCH_URL)

    def test_non_json_response_falls_back_to_html(self):
        html_page = ('<a href="https://www.9to5.ro/loc-de-munca/job/"'
                     '>Job</a>')

        def fake_get(url, **kwargs):
            return "<html>Cloudflare</html>" if "wp-json" in url else html_page

        with patch.object(scraper.nine_to_five, "get_text", side_effect=fake_get), \
                patch.object(scraper.nine_to_five.time, "sleep"):
            rows = scraper.wp_jobs()
        self.assertEqual(rows, [{"link": "https://www.9to5.ro/loc-de-munca/job/",
                                 "status": "publish"}])

    def test_existing_urls_404_means_empty(self):
        err = urllib.error.HTTPError(scraper.PEVIITOR_SEARCH_URL, 404, "Not Found", {}, None)
        with patch.object(scraper, "fetch_text", side_effect=err):
            self.assertEqual(scraper.existing_urls(), set())

    def test_existing_urls_reads_docs(self):
        payload = {"response": {"docs": [{"url": JOB_URL}, {"url": "https://alt.example/job"}]}}
        with patch.object(scraper, "fetch_text", return_value=json.dumps(payload)):
            self.assertEqual(scraper.existing_urls(), {JOB_URL, "https://alt.example/job"})


class TestMain(unittest.TestCase):
    def run_main(self, argv, existing=None):
        out = io.StringIO()
        with patch.object(scraper, "wp_jobs", return_value=[listing()]), \
             patch.object(scraper, "fetch_text", return_value=job_page()), \
             patch.object(scraper, "existing_urls", return_value=existing or set()), \
             patch.object(scraper, "upload", return_value='{"count":1}') as upload_mock, \
             patch.object(sys, "argv", ["scraper.py"] + argv), \
             redirect_stdout(out):
            scraper.main()
        return out.getvalue(), upload_mock

    def test_dry_run_does_not_upload(self):
        output, upload_mock = self.run_main([])
        self.assertIn("DRY RUN", output)
        upload_mock.assert_not_called()
        payload = json.loads(output.split("JSON pentru peviitor:\n", 1)[1].split("\nDRY RUN", 1)[0])
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["location"], ["Voluntari"])

    def test_upload_sends_only_target_jobs(self):
        output, upload_mock = self.run_main(["--upload"])
        self.assertIn("Uploading...", output)
        upload_mock.assert_called_once()
        self.assertEqual(len(upload_mock.call_args[0][0]), 1)

    def test_existing_job_is_not_uploaded_again(self):
        output, upload_mock = self.run_main(["--upload"], existing={JOB_URL})
        self.assertIn("Deja în peviitor (nu se reîncarcă): 1", output)
        self.assertIn("No valid jobs - nothing to upload.", output)
        upload_mock.assert_not_called()


class TestFetchText(unittest.TestCase):
    def test_403_is_retried_with_longer_pause(self):
        class FakeResponse(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        forbidden = urllib.error.HTTPError(scraper.API_URL, 403, "Forbidden", {}, None)
        with patch.object(scraper.urllib.request, "urlopen",
                          side_effect=[forbidden, forbidden, FakeResponse(b"[]")]) as urlopen, \
             patch.object(scraper.time, "sleep") as sleep:
            self.assertEqual(scraper.fetch_text(scraper.API_URL), "[]")
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [15, 30])

    def test_404_is_not_retried(self):
        missing = urllib.error.HTTPError(scraper.API_URL, 404, "Not Found", {}, None)
        with patch.object(scraper.urllib.request, "urlopen", side_effect=missing) as urlopen:
            with self.assertRaises(urllib.error.HTTPError):
                scraper.fetch_text(scraper.API_URL)
        self.assertEqual(urlopen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
