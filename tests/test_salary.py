"""Run with: python -m unittest discover tests

Pay: the AI's value is kept only when it passes the checks; otherwise JSON-LD, else empty.
"""
import unittest

from scraper.salary import EMPTY, resolve_salary


def _ai(low, high, period, quote, currency="USD"):
    return {"min": low, "max": high, "period": period, "currency": currency, "quote": quote}


def _result(salary):
    return salary["salary_min"], salary["salary_max"], salary["salary_period"]


class AiSalaryTest(unittest.TestCase):
    def assertKept(self, text, ai, expected):
        self.assertEqual(_result(resolve_salary(ai, text)), expected, text)

    def test_formats_seen_in_scraped_postings(self):
        self.assertKept("Pay Range\n\n$22.00 - $28.00 per hour",
                        _ai(22, 28, "hour", "$22.00 - $28.00 per hour"), (22.0, 28.0, "hour"))  # REI
        self.assertKept("Hiring Range: $66,000 to $74,000 USD Annual",
                        _ai(66000, 74000, "year", "$66,000 to $74,000 USD Annual"), (66000.0, 74000.0, "year"))  # Patagonia
        self.assertKept("Job Compensation: $18.00/hr plus bonus potential",
                        _ai(18, 18, "hour", "Job Compensation: $18.00/hr"), (18.0, 18.0, "hour"))  # Cotopaxi
        self.assertKept("Job Compensation: $65-70k annually plus bonus potential",
                        _ai(65000, 70000, "year", "$65-70k annually"), (65000.0, 70000.0, "year"))

    def test_non_usd(self):
        text = "**Hiring Range:**\n\n€58,464.00 EUR - €73,080.00 EUR\n\nannually"  # Eastpak
        salary = resolve_salary(_ai(58464, 73080, "year", "€58,464.00 EUR - €73,080.00 EUR", "EUR"), text)
        self.assertEqual(_result(salary), (58464.0, 73080.0, "year"))
        self.assertEqual(salary["salary_currency"], "EUR")
        self.assertKept("zł73,920.00 PLN - zł92,400.00 PLN annually",
                        _ai(73920, 92400, "year", "zł73,920.00 PLN - zł92,400.00 PLN", "PLN"), (73920.0, 92400.0, "year"))
        self.assertKept("Salario: 58.464,00 € - 73.080,00 € al año",
                        _ai(58464, 73080, "year", "58.464,00 € - 73.080,00 €", "EUR"), (58464.0, 73080.0, "year"))

    def test_alternative_rates_become_one_range(self):
        text = "Compensation: Hiring Rate: $22.05 (day) or $24.05 (swing)/hour"  # Patagonia
        self.assertKept(text, _ai(22.05, 24.05, "hour", "$22.05 (day) or $24.05 (swing)"), (22.05, 24.05, "hour"))

    def test_ranges_in_different_places_join_with_a_bar(self):
        text = ("Colorado: Employees can expect a salary of between $100,000 to $130,000.\n\n"
                "California: the salary range is $115,000 to $140,000.")  # Outside, pay by state
        quote = "between $100,000 to $130,000 | $115,000 to $140,000"
        self.assertKept(text, _ai(100000, 140000, "year", quote), (100000.0, 140000.0, "year"))

    def test_every_quoted_place_must_be_in_the_posting(self):
        text = "Colorado: Employees can expect a salary of between $100,000 to $130,000."
        quote = "between $100,000 to $130,000 | $115,000 to $140,000"
        self.assertEqual(resolve_salary(_ai(100000, 140000, "year", quote), text), EMPTY)

    def test_quote_must_be_in_the_posting(self):
        self.assertEqual(resolve_salary(_ai(22, 28, "hour", "$22 - $28 per hour"), "Pay: $22.00 - $28.00 hourly"), EMPTY)

    def test_amounts_must_be_in_the_quote(self):
        text = "Pay Range: $22.00 - $28.00 per hour"
        self.assertEqual(resolve_salary(_ai(22, 30, "hour", "$22.00 - $28.00 per hour"), text), EMPTY)

    def test_invalid_values_are_dropped(self):
        text = "Pay Range: $22.00 - $28.00 per hour"
        quote = "$22.00 - $28.00 per hour"
        self.assertEqual(resolve_salary(_ai(28, 22, "hour", quote), text), EMPTY)  # min > max
        self.assertEqual(resolve_salary(_ai(22, 28, "fortnight", quote), text), EMPTY)  # not a Basecamp period
        self.assertEqual(resolve_salary(_ai(None, 28, "hour", quote), text), EMPTY)

    def test_unknown_currency_is_not_kept(self):
        salary = resolve_salary(_ai(22, 28, "hour", "$22.00 - $28.00 per hour", "XYZ"), "Pay Range: $22.00 - $28.00 per hour")
        self.assertEqual((_result(salary), salary["salary_currency"]), ((22.0, 28.0, "hour"), None))

    def test_no_pay(self):
        self.assertEqual(resolve_salary(None, "No pay in this posting."), EMPTY)


class JsonLdFallbackTest(unittest.TestCase):
    BASE = {"@type": "MonetaryAmount", "currency": "USD",
            "value": {"@type": "QuantitativeValue", "minValue": 20, "maxValue": 25, "unitText": "HOUR"}}

    def test_used_when_ai_has_nothing(self):
        salary = resolve_salary(None, "", self.BASE)
        self.assertEqual((_result(salary), salary["salary_currency"]), ((20.0, 25.0, "hour"), "USD"))

    def test_used_when_ai_fails_the_checks(self):
        self.assertEqual(_result(resolve_salary(_ai(1, 2, "hour", "not in text"), "", self.BASE)), (20.0, 25.0, "hour"))

    def test_single_value_and_bad_unit(self):
        single = {"currency": "USD", "value": {"value": 70000, "unitText": "YEAR"}}
        self.assertEqual(_result(resolve_salary(None, "", single)), (70000.0, 70000.0, "year"))
        bad = {"currency": "USD", "value": {"minValue": 20, "maxValue": 25, "unitText": "SHIFT"}}
        self.assertEqual(resolve_salary(None, "", bad), EMPTY)


if __name__ == "__main__":
    unittest.main()
