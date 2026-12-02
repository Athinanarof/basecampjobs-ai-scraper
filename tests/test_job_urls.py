"""Run with: python -m unittest discover tests

Which discovered links count as job pages.
"""
import unittest

from scraper.firecrawl import _filter_job_urls

# Real links from Outside's careers page.
OUTSIDE_LINKS = [
    "https://www.outsideinc.com/openings/#content",
    "https://my.greenhouse.io/users/sign_in?job_board=outside&source=job_alert_board",
    "https://www.outsideinc.com/openings?gh_jid=5439072008",
    "https://www.outsideinc.com/openings?gh_jid=5425061008",
    "https://www.outsideinc.com/openings?gh_jid=5386498008",
    "https://www.outsideinc.com/openings?gh_jid=5430740008",
    "https://www.outsideinc.com/careers",
]


class JobUrlFilterTest(unittest.TestCase):
    def test_job_id_parameter_is_a_job(self):
        self.assertEqual(_filter_job_urls(OUTSIDE_LINKS), [
            "https://www.outsideinc.com/openings?gh_jid=5439072008",
            "https://www.outsideinc.com/openings?gh_jid=5425061008",
            "https://www.outsideinc.com/openings?gh_jid=5386498008",
            "https://www.outsideinc.com/openings?gh_jid=5430740008",
        ])

    def test_job_word_without_an_id_is_not_a_job(self):
        self.assertEqual(_filter_job_urls([
            "https://my.greenhouse.io/users/sign_in?job_board=outside&source=job_alert_board",
            "https://example.com/careers?jobtype=fulltime",
        ]), [])

    def test_login_pages_are_not_jobs(self):
        self.assertEqual(_filter_job_urls([
            "https://careers-rei.icims.com/jobs/login",
            "https://internal-rei.icims.com/jobs/login",
        ]), [])

    def test_job_filter_parameters_are_not_job_ids(self):
        board = ("https://vfc.wd5.myworkdayjobs.com/vfc_careers?q=The+North+Face+"
                 "&jobFamilyGroup=fac9552bb6d910c0b5b01fa078b1a7bf&workerSubType=fac9552bb6d910c0b25bda0707d1fe7c")
        self.assertEqual(_filter_job_urls([board]), [])
        self.assertEqual(_filter_job_urls(["https://example.com/careers?jobId=4821"]),
                         ["https://example.com/careers?jobId=4821"])

    def test_path_patterns_still_work(self):
        self.assertEqual(_filter_job_urls([
            "https://www.rei.jobs/jobs/30788/job",
            "https://vfc.wd5.myworkdayjobs.com/vfc_careers/job/EMEA--BEL--Antwerp/Manager_R-20260611-0007-1",
            "https://vfc.wd5.myworkdayjobs.com/vfc_careers/job/X/Title_R-1/apply",  # bare apply CTA
            "https://www.rei.jobs/sitemap.xml",
        ]), [
            "https://www.rei.jobs/jobs/30788/job",
            "https://vfc.wd5.myworkdayjobs.com/vfc_careers/job/EMEA--BEL--Antwerp/Manager_R-20260611-0007-1",
        ])


if __name__ == "__main__":
    unittest.main()
