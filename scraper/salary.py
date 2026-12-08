"""
Pay for payload.py: the AI reads it from the posting, code checks it.

When a posting gives several rates or ranges (per location, state or shift), the AI returns
one range for the whole job: the lowest to the highest amount. Its value is kept only when
its quote is in the posting (several places joined by " | ", each in the posting), both
amounts appear in the quote, the period is one Basecamp accepts, and min <= max. Otherwise JSON-LD baseSalary
is used when it fits, else nothing. Amounts are kept as the posting states them; the
currency is stored but not sent (Basecamp has no currency field).
"""
import logging
import re
from typing import Dict, List, Optional

import pycountry

PERIODS = {"hour", "day", "week", "month", "year"}
_JSONLD_UNITS = {"HOUR": "hour", "DAY": "day", "WEEK": "week", "MONTH": "month", "YEAR": "year"}
_NUMBER_RE = re.compile(r"(\d[\d.,]*)(\s*[kK]\b)?")

EMPTY = {"salary_range": None, "salary_min": None, "salary_max": None,
         "salary_period": None, "salary_currency": None}


def _plain(text: str) -> str:
    """Comparable text: no markdown emphasis, straight quotes, single spaces, lowercase."""
    text = re.sub(r"[*_`\\]", "", text or "").replace("’", "'").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def _to_number(raw: str) -> Optional[float]:
    """'73,080.00' -> 73080.0, '58.464,00' -> 58464.0, '30.70' -> 30.7."""
    raw = raw.rstrip(".,")
    if "," in raw and "." in raw:
        decimal = "," if raw.rfind(",") > raw.rfind(".") else "."
        raw = raw.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif "," in raw:
        groups = raw.split(",")
        raw = raw.replace(",", "") if len(groups[-1]) == 3 else raw.replace(",", ".")
    elif raw.count(".") > 1 or (raw.count(".") == 1 and len(raw.split(".")[-1]) == 3):
        raw = raw.replace(".", "")
    try:
        return float(raw)
    except ValueError:
        return None


def _numbers(text: str) -> List[float]:
    numbers = []
    for match in _NUMBER_RE.finditer(text or ""):
        value = _to_number(match.group(1))
        if value is not None:
            numbers.append(value * 1000 if match.group(2) else value)
    return numbers


def _currency(code) -> Optional[str]:
    code = (code or "").strip().upper() if isinstance(code, str) else ""
    return code if code and pycountry.currencies.get(alpha_3=code) else None


def _amount(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _ai_salary(salary: Dict, description: str) -> Optional[Dict]:
    if not isinstance(salary, dict):
        return None
    quote = salary.get("quote") or ""
    low, high = _amount(salary.get("min")), _amount(salary.get("max"))
    period = (salary.get("period") or "").strip().lower()
    if low is None or high is None or low > high or period not in PERIODS:
        return None
    # Several rates in different places come as "part | part"; each must be in the posting.
    parts = [p for p in (q.strip() for q in quote.split(" | ")) if p]
    if not parts or not all(_plain(p) in _plain(description) for p in parts):
        return None
    in_quote = _numbers(quote)
    if re.search(r"\d\s*[kK]\b", quote):  # "$65-70k": the k applies to both amounts
        in_quote += [n * 1000 for n in in_quote]
    if not all(any(abs(n - amount) < 0.01 for n in in_quote) for amount in (low, high)):
        return None
    return {"salary_range": quote.strip(), "salary_min": low, "salary_max": high,
            "salary_period": period, "salary_currency": _currency(salary.get("currency"))}


def _jsonld_salary(base_salary) -> Optional[Dict]:
    """schema.org MonetaryAmount: {"currency", "value": {"minValue", "maxValue" or "value", "unitText"}}."""
    if isinstance(base_salary, list):
        base_salary = base_salary[0] if base_salary else None
    if not isinstance(base_salary, dict):
        return None
    value = base_salary.get("value")
    if not isinstance(value, dict):
        return None
    period = _JSONLD_UNITS.get(str(value.get("unitText") or "").upper())
    low = _amount(value.get("minValue") if value.get("minValue") is not None else value.get("value"))
    high = _amount(value.get("maxValue") if value.get("maxValue") is not None else value.get("value"))
    if period is None or low is None or high is None or low > high:
        return None
    return {"salary_range": None, "salary_min": low, "salary_max": high,
            "salary_period": period, "salary_currency": _currency(base_salary.get("currency"))}


def resolve_salary(ai_salary: Optional[Dict], description: str, jsonld_base_salary=None) -> Dict:
    """The AI's pay if it passes the checks; else JSON-LD baseSalary when it fits; else empty."""
    found = _ai_salary(ai_salary, description)
    if found:
        return found
    if ai_salary:
        logging.info(f"Salary: dropped AI value that failed the checks: {ai_salary!r}")
    return _jsonld_salary(jsonld_base_salary) or dict(EMPTY)
