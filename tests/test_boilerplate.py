"""Run with: python -m unittest discover tests

Boilerplate sections (Similar Jobs, About Us, equal-opportunity and diversity statements)
are cut from the description, and Workday's error page is rejected as a posting.
"""
import json
import os
import unittest

from scraper.firecrawl import _invalid_posting_reason, _is_invalid_posting, _strip_boilerplate_sections
from scraper.payload import build_payload
from scraper.salary import extract_salary

GOLDEN = os.path.join(os.path.dirname(__file__), "golden", "golden_set.json")
EASTPAK_ID = "7a01fed6ebc1"

# Real Workday error page body (VF "Similar Jobs" link, scraped 2026-12-01), titled "Sign In".
WORKDAY_ERROR_PAGE = """![](https://vfc.wd5.myworkdayjobs.com/vfc_careers/assets/banner)

There are 1 error(s).Use View All button for details.

1 Error

View All"""


def _golden():
    with open(GOLDEN, encoding="utf-8") as f:
        return json.load(f)


class TestBoilerplateSections(unittest.TestCase):
    def setUp(self):
        self.eastpak = next(g for g in _golden() if g["id"] == EASTPAK_ID)["input"]["raw_description"]
        self.cleaned = _strip_boilerplate_sections(self.eastpak)

    def test_eastpak_boilerplate_is_cut(self):
        for text in ("Similar Jobs", "About Us", "VF Diversity Vision Statement", "Free to Be",
                     "LinkedIn", "Footwear", "Digital Merchandising"):
            self.assertNotIn(text, self.cleaned)

    def test_eastpak_job_content_is_kept(self):
        for text in ("based in **Antwerp, Belgium**", "7+ years of experience", "Hiring Range:",
                     "58,464.00 EUR", "73,080.00 EUR", "Skills for Success"):
            self.assertIn(text, self.cleaned)

    def test_first_heading_is_never_cut(self):
        text = "## Diversity & Inclusion Manager\n\nLead our programs.\n\n## About Us\n\nWe make bags."
        self.assertEqual(_strip_boilerplate_sections(text), "## Diversity & Inclusion Manager\n\nLead our programs.")

    def test_section_ends_at_next_heading(self):
        text = "## Title\n\nJob.\n\n**Equal Employment Opportunity**\n\nWe hire all.\n\n**Pay Range:**\n\n$20 - $25/hr"
        self.assertEqual(_strip_boilerplate_sections(text), "## Title\n\nJob.\n\n**Pay Range:**\n\n$20 - $25/hr")

    def test_workday_error_page_is_invalid(self):
        self.assertTrue(_is_invalid_posting(WORKDAY_ERROR_PAGE))

    def test_invalid_posting_reason_names_the_rule_and_text(self):
        reason = _invalid_posting_reason(WORKDAY_ERROR_PAGE)
        self.assertIn('matched "There are \\d+ error\\(s\\)"', reason)
        self.assertIn("There are 1 error(s)", reason)
        self.assertIsNone(_invalid_posting_reason(self.cleaned))

    def test_real_posting_is_not_invalid(self):
        self.assertFalse(_is_invalid_posting(self.cleaned))


class TestGoldenSetUnchanged(unittest.TestCase):
    """Cutting boilerplate must not change any value the pipeline extracts from a golden posting."""

    @staticmethod
    def _fields(job):
        payload = build_payload(job)
        return (payload["jobTypeId"], payload["locations"],
                payload["qualifications"].get("yearsOfExperienceId"),
                extract_salary(job.get("raw_description") or ""))

    def test_extracted_values_unchanged(self):
        for g in _golden():
            job = g["input"]
            cut = {**job, "raw_description": _strip_boilerplate_sections(job.get("raw_description") or "")}
            with self.subTest(company=g["company"], title=g["title"]):
                self.assertEqual(self._fields(job), self._fields(cut))


if __name__ == "__main__":
    unittest.main()
