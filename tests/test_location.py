"""Run with: python -m unittest discover tests"""
import unittest

from scraper.location import resolve_locations
from scraper.payload import build_payload


def _summary(locations):
    return [(l["city"], l["state"], l["country"]) for l in locations]


class JsonLdFallbackTest(unittest.TestCase):
    """JSON-LD is used only when the AI gives nothing usable (no AI locations here)."""

    def assertLocations(self, struct, expected):
        self.assertEqual(_summary(resolve_locations(None, "", struct)), expected, struct)

    def test_jsonld(self):
        self.assertLocations({"city": "Newark", "region": "Delaware", "country": "United States"}, [("Newark", "DE", "US")])  # REI
        self.assertLocations({"city": "Boulder", "region": "CO", "country": None}, [("Boulder", "CO", "US")])  # Cotopaxi
        self.assertLocations({"city": "Santa Cruz, CA Store", "region": None, "country": "United States of America"}, [("Santa Cruz", "CA", "US")])

    def test_city_spelling_variants(self):
        self.assertLocations({"city": "St George", "region": "Utah"}, [("St George", "UT", "US")])  # REI
        self.assertLocations({"city": "St. George", "region": "Utah"}, [("St. George", "UT", "US")])
        self.assertLocations({"city": "Bailey's Crossroads", "region": "Virginia"}, [("Bailey's Crossroads", "VA", "US")])  # REI

    def test_unknown_city_keeps_state_only(self):
        self.assertLocations({"city": "Zzyzx Outpost", "region": "NV"}, [(None, "NV", "US")])

    def test_never_city_without_state(self):
        self.assertLocations({"city": "Ventura Headquarters", "region": None, "country": "United States of America"}, [])
        self.assertLocations(None, [])

    def test_full_fields(self):
        [l] = resolve_locations(None, "", {"city": "Santa Cruz", "region": "California", "country": "United States"})
        self.assertEqual((l["state"], l["state_name"], l["country_name"]), ("CA", "California", "United States"))
        self.assertNotEqual((l["lat"], l["lng"]), (0, 0))

    def test_unknown_city_has_no_coordinates(self):
        [l] = resolve_locations(None, "", {"city": "Zzyzx Outpost", "region": "NV"})
        self.assertEqual((l["lat"], l["lng"]), (0, 0))


class PayloadLocationTest(unittest.TestCase):
    def test_state_code_and_coordinates(self):
        payload = build_payload({
            "url": "https://example.com/job",
            "location_struct": {"city": "Santa Cruz", "region": "California", "country": "United States"},
        })
        [l] = payload["locations"]
        self.assertEqual((l["city"], l["stateOrProvince"], l["longStateOrProvince"], l["country"]), ("Santa Cruz", "CA", "California", "US"))
        self.assertNotEqual((l["lat"], l["lng"]), (0, 0))

    def test_ai_locations_from_description(self):
        payload = build_payload({
            "url": "https://example.com/job",
            "raw_description": "**Location:** Reno, NV or Verdi, NV, On-site",
            "locations": [
                {"city": "Reno", "state_code": "NV", "country_code": "US", "quote": "Reno, NV or Verdi, NV"},
                {"city": "Verdi", "state_code": "NV", "country_code": "US", "quote": "Reno, NV or Verdi, NV"},
            ],
            "location_struct": {"city": "Reno Service Center, NV", "region": None, "country": "United States of America"},
        })
        self.assertEqual([l["city"] for l in payload["locations"]], ["Reno", "Verdi"])


# Real Eastpak (VF Workday) text and JSON-LD, scraped 2026-12-01.
EASTPAK_TEXT = "**Eastpak Global** is looking for an exceptional **Product Manager** to join our **Product** team based in **Antwerp, Belgium**."
EASTPAK_JSONLD = {"city": "EMEA &gt; BEL &gt; Antwerp &gt; Antwerp - VF Europe Link 1", "region": None, "country": "Belgium"}
EASTPAK_AI = {"city": "Antwerp", "state_code": "VAN", "state_name": "Antwerpen", "country_code": "BE",
              "country_name": "Belgium", "lat": 51.22, "lng": 4.40, "quote": "based in Antwerp, Belgium"}


class ResolveLocationsTest(unittest.TestCase):
    def test_eastpak_ai_location(self):
        [l] = resolve_locations([EASTPAK_AI], EASTPAK_TEXT, EASTPAK_JSONLD)
        self.assertEqual((l["city"], l["state"], l["state_name"], l["country"], l["country_name"], l["lat"], l["lng"]),
                         ("Antwerp", "VAN", "Antwerpen", "BE", "Belgium", 51.22, 4.40))

    def test_missing_or_out_of_range_coordinates_become_zero(self):
        for lat, lng in ((None, None), ("x", 4.4), (95, 4.4), (51.2, 200)):
            [l] = resolve_locations([{**EASTPAK_AI, "lat": lat, "lng": lng}], EASTPAK_TEXT, None)
            self.assertEqual((l["lat"], l["lng"]), (0, 0), (lat, lng))

    def test_eastpak_jsonld_does_not_fit(self):
        # The Workday path isn't a city and has no region, so nothing is sent.
        self.assertEqual(resolve_locations([], EASTPAK_TEXT, EASTPAK_JSONLD), [])

    def test_quote_not_in_posting_is_dropped(self):
        made_up = {**EASTPAK_AI, "quote": "based in Antwerp, Belgium, near the harbour"}
        self.assertEqual(resolve_locations([made_up], EASTPAK_TEXT, None), [])

    def test_city_not_in_quote_is_dropped(self):
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "city": "Brussels"}], EASTPAK_TEXT, None), [])

    def test_invalid_codes_are_dropped(self):
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "state_code": "ZZZ"}], EASTPAK_TEXT, None), [])
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "country_code": "ZZ"}], EASTPAK_TEXT, None), [])
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "state_code": ""}], EASTPAK_TEXT, None), [])

    def test_failed_ai_value_falls_back_to_jsonld(self):
        jsonld = {"city": "Santa Cruz", "region": "California", "country": "United States"}
        [l] = resolve_locations([{**EASTPAK_AI, "quote": "not in the text"}], EASTPAK_TEXT, jsonld)
        self.assertEqual((l["city"], l["state"]), ("Santa Cruz", "CA"))

    def test_us_ai_location_keeps_ai_city_and_coordinates(self):
        # The city table isn't used for AI values: its city and lat/lng are the AI's.
        [l] = resolve_locations([{"city": "St. George", "state_code": "UT", "country_code": "US",
                                  "lat": 37.1, "lng": -113.58, "quote": "St George, Utah"}],
                                "- St George, Utah", None)
        self.assertEqual((l["city"], l["state"], l["state_name"], l["lat"], l["lng"]), ("St. George", "UT", "Utah", 37.1, -113.58))

    def test_jsonld_outside_us_fits_with_real_region(self):
        [l] = resolve_locations([], "", {"city": "Antwerp", "region": "Antwerpen", "country": "Belgium"})
        self.assertEqual((l["city"], l["state"], l["country"]), ("Antwerp", "VAN", "BE"))


if __name__ == "__main__":
    unittest.main()
