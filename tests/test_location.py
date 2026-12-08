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


# Real Eastpak (VF Workday) text and JSON-LD.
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
        # A wrong code with no usable name: nothing to recover.
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "state_code": "ZZZ", "state_name": ""}], EASTPAK_TEXT, None), [])
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "country_code": "ZZ"}], EASTPAK_TEXT, None), [])
        self.assertEqual(resolve_locations([{**EASTPAK_AI, "state_code": "", "state_name": ""}], EASTPAK_TEXT, None), [])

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

    def test_country_given_as_the_city(self):
        # Real Altra Running posting: the AI gives the country as the city, no state.
        text = "**Technical Representative (m/f/d) – Altra Running (Poland / Austria)**"
        quote = "Technical Representative (m/f/d) – Altra Running (Poland / Austria)"
        ai = [{"city": "Poland", "state_code": "", "country_code": "PL", "country_name": "Poland", "quote": quote},
              {"city": "Austria", "state_code": "", "country_code": "AT", "country_name": "Austria", "quote": quote}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [(None, None, "PL"), (None, None, "AT")])

    def test_city_with_accents_matches_the_quote(self):
        # Real Specialized posting: the AI wrote "São Paulo", the posting says "Sao Paulo".
        text = "This role is 4 days in our Sao Paulo office (not remote work)"
        ai = [{"city": "São Paulo", "state_code": "SP", "country_code": "BR", "quote": "4 days in our Sao Paulo office (not remote work)"}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [("São Paulo", "SP", "BR")])

    def test_invalid_region_code_is_found_by_name(self):
        # Real runs: "GL" and "HCM" aren't ISO codes; their names are.
        text = "based at our store in The Cotswolds, Tewkesbury."
        ai = [{"city": "Tewkesbury", "state_code": "GL", "state_name": "Gloucestershire", "country_code": "GB",
               "quote": "The Cotswolds, Tewkesbury."}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [("Tewkesbury", "GLS", "GB")])
        text = "Location:  Ho Chi Minh City, Ho Chi Minh, Vietnam"
        ai = [{"city": "Ho Chi Minh City", "state_code": "HCM", "state_name": "Ho Chi Minh", "country_code": "VN", "quote": text}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [("Ho Chi Minh City", "SG", "VN")])

    def test_location_only_in_the_page_label(self):
        # Real VF Dhaka posting: the text never names the place; the Workday label does.
        job = {"url": "https://example.com/job", "raw_description": "Join our sourcing team.",
               "page_fields": {"locations": "ASIA > BGD > Dhaka > Empori Financial Tower Office"},
               "locations": [{"city": "Dhaka", "state_code": "DHA", "state_name": "Dhaka Division",
                              "country_code": "BD", "quote": "Dhaka > Empori Financial Tower Office"}]}
        [l] = build_payload(job)["locations"]
        self.assertEqual((l["city"], l["country"], l["longCountry"]), ("Dhaka", "BD", "Bangladesh"))
        self.assertEqual(build_payload({**job, "page_fields": {}})["locations"], [])

    def test_invalid_region_code_and_name_is_dropped(self):
        ai = [{**EASTPAK_AI, "state_code": "ZZZ", "state_name": "Nowhere"}]
        self.assertEqual(resolve_locations(ai, EASTPAK_TEXT, None), [])

    def test_guessed_city_falls_back_to_the_country(self):
        # Real later run on the same posting: the AI guessed the capitals, not in the posting.
        text = "**Technical Representative (m/f/d) – Altra Running (Poland / Austria)**"
        ai = [{"city": "Warsaw", "state_code": "MZ", "country_code": "PL", "quote": "Poland"},
              {"city": "Vienna", "state_code": "W", "country_code": "AT", "quote": "Austria"}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [(None, None, "PL"), (None, None, "AT")])

    def test_country_only_needs_the_country_in_the_quote(self):
        text = "Based in our European office."
        ai = [{"city": "", "state_code": "", "country_code": "PL", "quote": "Based in our European office."}]
        self.assertEqual(resolve_locations(ai, text, None), [])

    def test_country_only_applies_to_every_country(self):
        # Real Outside posting: "anywhere in the United States or Canada".
        text = "we welcome applicants based anywhere in the United States or Canada."
        quote = "based anywhere in the United States or Canada"
        ai = [{"city": "United States", "state_code": "", "country_code": "US", "country_name": "United States", "quote": quote},
              {"city": "Canada", "state_code": "", "country_code": "CA", "country_name": "Canada", "quote": quote}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [(None, None, "US"), (None, None, "CA")])

    def test_guessed_city_keeps_the_region_named_in_the_quote(self):
        # Real Specialized posting: the AI guessed each state's capital.
        text = "United States, WA (Remote)United States, MT (Remote)United States, ID (Remote)"
        ai = [{"city": "Olympia", "state_code": "WA", "country_code": "US", "lat": 47.0, "lng": -122.9, "quote": "United States, WA (Remote)"},
              {"city": "Helena", "state_code": "MT", "country_code": "US", "lat": 46.6, "lng": -112.0, "quote": "United States, MT (Remote)"},
              {"city": "Boise", "state_code": "ID", "country_code": "US", "lat": 43.6, "lng": -116.2, "quote": "United States, ID (Remote)"}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [(None, "WA", "US"), (None, "MT", "US"), (None, "ID", "US")])

    def test_region_name_shared_by_two_levels_is_the_top_one(self):
        # Real VF Dhaka posting: "DHA" isn't an ISO code; "Dhaka" is both a division and a district.
        text = "ASIA > BGD > Dhaka > Empori Financial Tower Office"
        ai = [{"city": "Dhaka", "state_code": "DHA", "state_name": "Dhaka", "country_code": "BD", "quote": "Dhaka > Empori Financial Tower Office"}]
        self.assertEqual(_summary(resolve_locations(ai, text, None)), [("Dhaka", "C", "BD")])

    def test_country_only_job_is_remote_in_region(self):
        text = "Altra Running (Poland / Austria)"
        payload = build_payload({"url": "https://example.com/job", "raw_description": text, "remote_status": "hybrid",
                                 "locations": [{"city": "Poland", "country_code": "PL", "quote": text}]})
        [l] = payload["locations"]
        self.assertEqual((l["city"], l["stateOrProvince"], l["country"], l["longCountry"]), (None, None, "PL", "Poland"))
        self.assertEqual(payload["remoteStatusId"], 3)

    def test_jsonld_outside_us_fits_with_real_region(self):
        [l] = resolve_locations([], "", {"city": "Antwerp", "region": "Antwerpen", "country": "Belgium"})
        self.assertEqual((l["city"], l["state"], l["country"]), ("Antwerp", "VAN", "BE"))


if __name__ == "__main__":
    unittest.main()
