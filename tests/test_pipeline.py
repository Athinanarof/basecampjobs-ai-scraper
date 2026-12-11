"""Run with: python -m unittest discover tests

The whole nightly run (function_app._run) with every external service faked, see
fake_services.py.

Tests marked expectedFailure describe known problems: they state the right behavior, which
the code doesn't have yet. Once a problem is fixed its test is reported as an "unexpected
success" and the suite fails until the mark is removed.
"""
import logging
import unittest

from fake_services import FakeServices

BOARD = "https://example.com/careers"
JOBS = [f"https://example.com/jobs/{n}" for n in range(1, 9)]


class PipelineTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)  # the failures below are on purpose
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_new_jobs_are_published_once(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.run_night()
        self.assertEqual(services.published, JOBS[:2])
        services.run_night()
        self.assertEqual(services.published, JOBS[:2])
        self.assertEqual(services.scraped, JOBS[:2])  # no credits spent again

    def test_jobs_over_the_limit_wait_for_the_next_night(self):
        services = FakeServices({BOARD: JOBS})
        services.run_night()
        self.assertEqual(services.published, JOBS[:5])
        services.run_night()
        self.assertEqual(services.published, JOBS)

    def test_jobs_already_in_basecamp_are_not_scraped(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.in_basecamp.add(JOBS[0])
        services.run_night()
        self.assertEqual(services.scraped, [JOBS[1]])
        self.assertEqual(services.published, [JOBS[1]])

    def test_nothing_is_scraped_when_basecamp_is_down(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.basecamp_down = True
        services.run_night()
        self.assertEqual(services.scraped, [])
        self.assertEqual(services.published, [])

    def test_jobs_outside_the_outdoor_industry_are_not_published(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.not_outdoor.add(JOBS[0])
        services.run_night()
        self.assertEqual(services.published, [JOBS[1]])

    def test_job_without_an_ai_answer_is_retried(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.ai_skips.add(JOBS[0])
        services.run_night()
        self.assertEqual(services.published, [JOBS[1]])
        services.ai_skips.clear()
        services.run_night()
        self.assertEqual(services.published, [JOBS[1], JOBS[0]])

    def test_dead_page_is_not_published(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.dead_pages.add(JOBS[0])
        services.run_night()
        self.assertEqual(services.published, [JOBS[1]])

    @unittest.expectedFailure
    def test_jobs_are_retried_when_the_publish_login_fails(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.publish_login_fails = True
        services.run_night()
        services.publish_login_fails = False
        services.run_night()
        self.assertEqual(services.published, JOBS[:2])

    @unittest.expectedFailure
    def test_job_basecamp_rejects_is_retried(self):
        services = FakeServices({BOARD: JOBS[:2]})
        services.publish_errors.add(JOBS[1])
        services.run_night()
        services.publish_errors.clear()
        services.run_night()
        self.assertEqual(services.published, JOBS[:2])

    @unittest.expectedFailure
    def test_dead_pages_do_not_block_the_jobs_after_them(self):
        services = FakeServices({BOARD: JOBS})
        services.dead_pages.update(JOBS[:5])
        services.run_night()
        services.run_night()
        self.assertEqual(services.published, JOBS[5:])


if __name__ == "__main__":
    unittest.main()
