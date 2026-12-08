"""
Structured job locations (city, state code, country, lat/lng) for payload.py.

The AI reads each location from the posting, with lat/lng for core's 40 km candidate
matching. Code keeps it only when its quote is in the posting and its country and state
are real ISO codes (a state code that isn't real is looked up by the state's name).
States are codes without the country prefix ("CA", "VAN") because web's job board and
candidate matching compare codes. A city is never returned without a state, since web
would render "City, null". A state without a city, or a country alone, is accepted when
the posting names it; for a country alone payload.py marks the job as remote in it.

When the AI gives nothing usable, JSON-LD is the fallback. For US/Canada it's looked up
in scraper/data/cities_us_ca.tsv, which turns store names ("Chicago Mag Mile, IL Store")
into real cities with lat/lng.
"""
import csv
import logging
import os
import re
import unicodedata
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

import pycountry

_CITIES_FILE = os.path.join(os.path.dirname(__file__), "data", "cities_us_ca.tsv")
_COUNTRIES = ("US", "CA")

_ALTERNATIVES_RE = re.compile(r"\s+(?:and/or|or|and)\s+|\s*;\s*|\s+/\s+")
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z.'\-]*|,")


@lru_cache(maxsize=1)
def _states() -> Dict[str, Tuple[str, str, str]]:
    """Code ("CA") or lowercase full name ("california") -> (code, full name, country)."""
    states = {}
    for country in _COUNTRIES:
        for sub in pycountry.subdivisions.get(country_code=country):
            code = sub.code.split("-")[1]
            states[code] = states[sub.name.lower()] = (code, sub.name, country)
    return states


_ABBREVIATIONS = {"st": "saint", "ste": "sainte", "mt": "mount", "ft": "fort"}


def _no_accents(text: str) -> str:
    """"São Paulo" -> "Sao Paulo"."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _city_key(name: str) -> str:
    """Spelling-insensitive key: "St George" == "St. George" == "Saint George",
    "Bailey's Crossroads" == "Baileys Crossroads" (GeoNames' spellings), "São Paulo" == "Sao Paulo"."""
    words = re.sub(r"[.'’]", "", _no_accents(name).lower()).split()
    return " ".join(_ABBREVIATIONS.get(w, w) for w in words)


@lru_cache(maxsize=1)
def _cities() -> Dict[Tuple[str, str], Tuple[float, float]]:
    """(city key, state code) -> (lat, lng)."""
    with open(_CITIES_FILE, encoding="utf-8") as f:
        rows = csv.DictReader((line for line in f if not line.startswith("#")), delimiter="\t")
        return {(_city_key(r["city"]), r["state"]): (float(r["lat"]), float(r["lng"])) for r in rows}


def _find_state(tokens: List[str]) -> Optional[Tuple[int, Tuple[str, str, str]]]:
    """Last state in the tokens: a code ("CA", "B.C.") or a full name ("New York")."""
    states = _states()
    for end in range(len(tokens) - 1, -1, -1):
        code = tokens[end].replace(".", "")
        if code.isupper() and code in states:
            return end, states[code]
        for size in (3, 2, 1):
            start = end - size + 1
            name = " ".join(tokens[start:end + 1]).lower() if start >= 0 else ""
            if name in states and "," not in name:
                return start, states[name]
    return None


def _find_city(words: List[str], state: str) -> Optional[Tuple[str, float, float]]:
    """Longest run of words that is a real city in that state, e.g. "Chicago Mag Mile" -> Chicago.
    Returns the city as the posting spells it."""
    cities = _cities()
    for size in range(len(words), 0, -1):
        for start in range(len(words) - size + 1):
            city = " ".join(words[start:start + size])
            hit = cities.get((_city_key(city), state))
            if hit:
                return city, hit[0], hit[1]
    return None


def _parse_one(text: str) -> Optional[Dict]:
    tokens = _TOKEN_RE.findall(re.sub(r"\([^)]*\)", " ", text))
    found = _find_state(tokens)
    if not found:
        return None
    state_at, (state, state_name, country) = found

    # City words: the comma-separated part right before the state,
    # e.g. "Fletcher Chouinard Designs, Ventura CA Store" -> ["Ventura"].
    i = state_at - 1
    if i >= 0 and tokens[i] == ",":
        i -= 1
    city_words = []
    while i >= 0 and tokens[i] != ",":
        city_words.insert(0, tokens[i])
        i -= 1

    city = _find_city(city_words, state) if city_words else None
    if city_words and not city:
        logging.info(f"Location: no city match for {' '.join(city_words)!r} in {state}, sending state only")
    return {
        "city": city[0] if city else None,
        "state": state,
        "state_name": state_name,
        "country": country,
        "country_name": pycountry.countries.get(alpha_2=country).name,
        "lat": city[1] if city else 0,
        "lng": city[2] if city else 0,
    }


def _parse_text(text: str) -> List[Dict]:
    locations = []
    for part in _ALTERNATIVES_RE.split(text):
        location = _parse_one(part)
        if location and location not in locations:
            locations.append(location)
    return locations


def location_label_line(job: Dict) -> str:
    """The page's own location label (Workday "locations ASIA > BGD > Dhaka > ..."), shown
    to the AI and accepted in its quotes: some postings name the place only there."""
    label = (job.get("page_fields") or {}).get("locations")
    return f"Location (page label): {label}\n" if label else ""


def _plain(text: str) -> str:
    """Comparable text: no markdown emphasis or accents, straight quotes, single spaces, lowercase."""
    text = re.sub(r"[*_`]", "", _no_accents(text or "")).replace("’", "'").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def _coordinate(value, limit: float) -> Optional[float]:
    """A latitude (limit 90) or longitude (limit 180) as a float, None if missing or out of range."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if -limit <= number <= limit else None


def _only_countries(quote: str, country_names: set) -> bool:
    """True when the quote names this country and nothing but countries, e.g. "Poland / Austria"."""
    text = _plain(quote)
    if not any(name in text for name in country_names):
        return False
    for word in re.findall(r"[^\W\d_]+(?:[ '-][^\W\d_]+)*", text):
        if word not in ("and", "or", "remote") and word not in _country_names():
            return False
    return True


@lru_cache(maxsize=1)
def _country_names() -> set:
    """Every country's names, comparable; not codes, since "MT" or "ID" can be US states."""
    return {_plain(getattr(c, attr)) for c in pycountry.countries
            for attr in ("name", "common_name", "official_name") if getattr(c, attr, None)}


def _subdivision(country: str, code: str, name: str):
    """The ISO region by its code; if the code isn't real, by the name the AI gave.
    When several regions share the name (Dhaka division and district), the top-level one."""
    subdivision = pycountry.subdivisions.get(code=f"{country}-{code}") if code else None
    if subdivision or not name:
        return subdivision
    name = _plain(name)
    matches = [s for s in pycountry.subdivisions.get(country_code=country) or []
               if name in (_plain(s.name), _plain(f"{s.name} {s.type}"))]
    return min(matches, key=lambda s: (name != _plain(f"{s.name} {s.type}"), bool(s.parent_code)), default=None)


def _names_region(quote: str, subdivision) -> bool:
    """True when the quote names the region, by its code ("WA") or its name ("Washington")."""
    code = subdivision.code.split("-", 1)[1]
    return bool(re.search(rf"\b{re.escape(code)}\b", quote)) or _plain(subdivision.name) in _plain(quote)


def _ai_location(location: Dict, description: str) -> Optional[Dict]:
    """One location the AI read, in Basecamp's format, or None when it fails a check:
    its quote must be in the posting, the city must be in the quote, and the country and
    state must be real ISO codes (state = ISO 3166-2 without the country prefix, found by
    name when the code isn't real). A city not in the quote is dropped: the state is kept
    when the quote names it, the country when the quote names only countries. lat/lng are
    the AI's; 0/0 when missing or out of range, or without a city."""
    if not isinstance(location, dict):
        return None
    city = (location.get("city") or "").strip()
    quote = location.get("quote") or ""
    country = (location.get("country_code") or "").strip().upper()
    state = (location.get("state_code") or "").strip().upper()
    if not (quote and _plain(quote) in _plain(description)):
        return None
    country_info = pycountry.countries.get(alpha_2=country) if country else None
    if not country_info:
        return None
    lat, lng = _coordinate(location.get("lat"), 90), _coordinate(location.get("lng"), 180)
    if lat is None or lng is None:
        lat = lng = 0
    country_names = {_plain(n) for n in (country_info.name, getattr(country_info, "common_name", ""),
                                         location.get("country_name") or "") if n}
    country_only = {"city": None, "state": None, "state_name": None, "country": country,
                    "country_name": country_info.name, "lat": lat, "lng": lng}
    if (not city or _plain(city) in country_names) and not state:
        # The AI gives only the country (sometimes as the city).
        return country_only if any(name in _plain(quote) for name in country_names) else None
    subdivision = _subdivision(country, state, location.get("state_name") or "")
    if not (city and _city_key(city) in _city_key(quote)):
        # The posting gives no city, even if the AI guessed one (e.g. the capital):
        # keep the region when the quote names it ("United States, WA"), or the country
        # when the quote names only countries ("Poland / Austria").
        if subdivision and _names_region(quote, subdivision):
            city, lat, lng = None, 0, 0
        elif _only_countries(quote, country_names):
            return country_only
        else:
            return None
    if not subdivision:
        return None
    return {
        "city": city,
        "state": subdivision.code.split("-", 1)[1],
        "state_name": subdivision.name,
        "country": country,
        "country_name": country_info.name,
        "lat": lat,
        "lng": lng,
    }


def _jsonld_location(jsonld_struct: Optional[Dict]) -> List[Dict]:
    """JSON-LD jobLocation, only when it fits Basecamp's values: a US/Canada city and state,
    or elsewhere a country plus a region that is a real ISO subdivision of it."""
    if not jsonld_struct:
        return []
    city, region = jsonld_struct.get("city") or "", jsonld_struct.get("region") or ""
    found = _parse_text(f"{city}, {region}" if region else city)
    if found or not region:
        return found
    try:
        country = pycountry.countries.lookup(jsonld_struct.get("country") or "")
    except LookupError:
        return []
    subdivision = next((s for s in pycountry.subdivisions.get(country_code=country.alpha_2) or []
                        if region.lower() in (s.name.lower(), s.code.split("-")[1].lower())), None)
    if not subdivision or not city:
        return []
    return [{"city": city, "state": subdivision.code.split("-")[1], "state_name": subdivision.name,
             "country": country.alpha_2, "country_name": country.name, "lat": 0, "lng": 0}]


def resolve_locations(ai_locations: Optional[List[Dict]], description: str,
                      jsonld_struct: Optional[Dict]) -> List[Dict]:
    """The AI's locations that pass the checks; if none do, JSON-LD when it fits; else []."""
    locations, places = [], set()
    for raw in ai_locations or []:
        location = _ai_location(raw, description)
        # The same place twice (only lat/lng differ) is sent once.
        place = location and (location["city"], location["state"], location["country"])
        if location and place not in places:
            places.add(place)
            locations.append(location)
        elif raw and not location:
            logging.info(f"Location: dropped AI value that failed the checks: {raw!r}")
    return locations or _jsonld_location(jsonld_struct)
