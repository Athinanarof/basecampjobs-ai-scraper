"""Run with: python -m unittest discover tests

A run ends with a warning listing the sources whose page gave no job URLs (fix their URL
in companies.json by hand) and an error listing those where Firecrawl failed (retry).
Uses a fake Firecrawl client (no credits) and skips the pauses.
"""
import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scraper import firecrawl

PAGES = {
    # A careers page whose only job link is the "Search jobs" button to another site.
    "https://www.yeti.com/yeti-careers.html": ["https://yeticoolers.wd5.myworkdayjobs.com/YETI"],
    # The board links to itself; that link isn't a job.
    "https://rei.jobs/jobs": ["https://www.rei.jobs/jobs/", "https://www.rei.jobs/jobs/30788/job"],
}
RATE_LIMITED = "https://www.outsideinc.com/openings/"


class FakeClient:
    def map_url(self, url, **kwargs):
        raise AssertionError("discovery must use the rendered board, not map")

    def scrape_url(self, url, **kwargs):
        if url == RATE_LIMITED:
            raise RuntimeError("Rate Limit Exceeded")
        return SimpleNamespace(links=PAGES[url])


@patch.dict(os.environ, {"FIRECRAWL_JOBS_PER_COMPANY": "0"})
@patch("scraper.firecrawl.time.sleep")
@patch("scraper.firecrawl.filter_new", side_effect=lambda urls: urls)
@patch("scraper.firecrawl._get_client", return_value=FakeClient())
class DiscoverySummaryTest(unittest.TestCase):
    def _run(self):
        companies = [{"name": "YETI", "url": "https://www.yeti.com/yeti-careers.html"},
                     {"name": "REI Careers", "url": "https://rei.jobs/jobs"},
                     {"name": "Outside, Inc", "url": RATE_LIMITED}]
        with self.assertLogs(level="WARNING") as logs:
            asyncio.run(firecrawl.scrape_all(companies, set()))
        return logs.records

    def _summary(self, records, text):
        [record] = [r for r in records if text in r.getMessage()]
        return record

    def test_sources_without_job_urls_are_a_warning(self, *_):
        record = self._summary(self._run(), "Sources with no job URLs found")
        self.assertEqual(record.levelname, "WARNING")
        self.assertTrue(record.getMessage().endswith(": YETI"))

    def test_failed_sources_are_an_error_listed_apart(self, *_):
        record = self._summary(self._run(), "Sources where discovery failed")
        self.assertEqual(record.levelname, "ERROR")
        self.assertTrue(record.getMessage().endswith(": Outside, Inc"))

    def test_board_url_is_not_a_job(self, *_):
        companies = [{"name": "REI Careers", "url": "https://rei.jobs/jobs"}]
        with self.assertLogs(level="INFO") as logs:
            asyncio.run(firecrawl.scrape_all(companies, set()))
        self.assertIn("REI Careers: 1 job URLs found", "\n".join(logs.output))

    def test_pause_after_every_firecrawl_request(self, _client, _filter_new, sleep):
        self._run()
        self.assertEqual(sleep.call_count, 3)
        sleep.assert_called_with(firecrawl.FIRECRAWL_PAUSE_SECONDS)


if __name__ == "__main__":
    unittest.main()
