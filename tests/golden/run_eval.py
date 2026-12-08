"""
Code eval: runs the payload logic over tests/golden/golden_set.json and compares
the 4 priority fields with the expected values. No AI calls, no network: the
AI's answers saved with each posting are reused (re-record them with record_ai.py).

Run from the repo root:  python tests/golden/run_eval.py
Writes tests/golden/results/<timestamp>.json and prints a summary plus failures.
Exits with 1 when any field fails, so CI stops.
"""
import collections
import json
import os
import re
import sys
import unicodedata
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scraper.payload import build_payload  # noqa: E402
from scraper.salary import resolve_salary  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("job_type", "remote_status", "location", "additional_location", "experience", "salary")
JOB_TYPES = {1: "Full-time (year-round)", 2: "Part-time (year-round)", 3: "Freelance/contract (1099)",
             4: "Seasonal (part-time)", 5: "Internship/fellowship", 7: "Seasonal (full-time)"}
EXPERIENCE = {1: "Entry-level", 2: "1+ years", 3: "3+ years", 4: "5+ years", 5: "10+ years", 6: "20+ years"}
PERIODS = {1: "año", 2: "hora", 3: "semana", 4: "mes", 6: "día"}
REMOTE = {1: "Remote anywhere", 2: "On the road", 3: "Remote in region", 4: "Onsite", 5: "Hybrid"}
# Job platform by the posting URL's host, so scores can be read per platform.
# rei.jobs runs on iCIMS.
PLATFORMS = {"myworkdayjobs.com": "workday", "applytojob.com": "jazzhr", "rei.jobs": "icims"}


def _platform(url):
    host = (url or "").split("/")[2] if "://" in (url or "") else ""
    return next((p for suffix, p in PLATFORMS.items() if host == suffix or host.endswith("." + suffix)), "unknown")


def _location(l):
    """"City, ST"; outside the US the country code is added, since state codes repeat
    across countries ("Montevideo, MO, UY" isn't Missouri)."""
    if not l["city"] and not l["stateOrProvince"]:
        return l["country"]  # a country alone: the job is remote in that country
    text = f"{l['city'] or '(sin ciudad)'}, {l['stateOrProvince']}"
    return text if l["country"] == "US" else f"{text}, {l['country']}"


def _format(payload):
    s = payload["salaryCompensation"]
    if s.get("salaryCompensationId"):
        amount = f"${s['min']:,.2f}" if s["min"] == s["max"] else f"${s['min']:,.2f} – ${s['max']:,.2f}"
        salary = f"{amount} / {PERIODS[s['salaryCompensationId']]}"
    else:
        salary = "(vacío)"
    return {
        "job_type": JOB_TYPES[payload["jobTypeId"]],
        "remote_status": REMOTE.get(payload.get("remoteStatusId"), "(vacío)"),
        "location": " + ".join(_location(l) for l in payload["locations"]) or "(vacío)",
        "experience": EXPERIENCE.get(payload["qualifications"].get("yearsOfExperienceId"), "(vacío)"),
        "salary": salary,
        "additional_location": payload.get("additionalLocationInformation") or "(vacío)",
    }


def _norm(value):
    """Formatting-insensitive comparison, e.g. "$22.05-$24.05/hora" == "$22.05 – $24.05 / hora",
    "St George" == "St. George", "São Paulo" == "Sao Paulo"."""
    text = "".join(c for c in unicodedata.normalize("NFKD", str(value)) if not unicodedata.combining(c))
    return re.sub(r"[\s$,–—\-.'’]+", "", text.lower().replace(".00", ""))


def main():
    golden = json.load(open(os.path.join(HERE, "golden_set.json"), encoding="utf-8"))
    rows = []
    for g in golden:
        i = g["input"]
        job = {**i, **resolve_salary(i.get("salary"), i.get("raw_description") or "", i.get("raw_base_salary"))}
        got = _format(build_payload(job))
        for field in FIELDS:
            rows.append({"id": g["id"], "company": g["company"], "platform": _platform(g["input"]["url"]),
                         "title": g["title"], "url": g["input"]["url"],
                         "field": field, "expected": g["expected"][field], "got": got[field],
                         "reviewed": g["status"][field] != "proposed",
                         # "target": a reviewed value a later phase is meant to reach. Reported, but
                         # doesn't fail CI until that phase changes its status to "ok".
                         "target": g["status"][field] == "target",
                         "pass": _norm(g["expected"][field]) == _norm(got[field])})

    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    out = os.path.join(HERE, "results", datetime.now().strftime("%Y-%m-%d_%H%M%S") + ".json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)

    passed = sum(r["pass"] for r in rows)
    reviewed = sum(r["reviewed"] for r in rows)
    print(f"{passed}/{len(rows)} fields correct ({passed / len(rows):.1%}) · {reviewed}/{len(rows)} expected values reviewed\n")
    by_field = collections.Counter((r["field"], r["pass"]) for r in rows)
    by_company = collections.Counter((r["company"], r["pass"]) for r in rows)
    by_platform = collections.Counter((r["platform"], r["pass"]) for r in rows)
    for name, counter, keys in (("Field", by_field, FIELDS), ("Company", by_company, sorted({r["company"] for r in rows})),
                                ("Platform", by_platform, sorted({r["platform"] for r in rows}))):
        for k in keys:
            ok, total = counter[(k, True)], counter[(k, True)] + counter[(k, False)]
            print(f"  {name:8} {k:12} {ok:3}/{total}")
    failures = [r for r in rows if not r["pass"] and not r["target"]]
    targets = [r for r in rows if not r["pass"] and r["target"]]
    for label, group in (("Failures", failures), ("Targets not reached yet (don't fail CI)", targets)):
        if group:
            print(f"\n{label} ({len(group)}):")
            for r in group:
                print(f"  [{r['field']}] {r['company']} · {r['title'][:45]}\n      expected: {r['expected']}\n      got:      {r['got']}")
    print(f"\nResults: {out}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
