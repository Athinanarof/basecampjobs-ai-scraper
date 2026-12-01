"""
Re-records the AI's answers saved in each golden posting, so run_eval.py stays offline.
Run it when the enrichment prompt or its input changes. Calls Azure OpenAI (needs
local.settings.json); uses the pipeline's own batch_enrich.

Run from the repo root:  python tests/golden/record_ai.py
Overwrites the AI fields of tests/golden/golden_set.json; expected values are untouched.
"""
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

GOLDEN = os.path.join(ROOT, "tests", "golden", "golden_set.json")
# The AI's fields the payload reads (see INPUT_KEYS in build_golden_set.py).
AI_FIELDS = ("employment_type", "remote_status", "is_outdoor_industry", "is_remote_considered", "locations")


def _load_settings():
    with open(os.path.join(ROOT, "local.settings.json"), encoding="utf-8") as f:
        for key, value in json.load(f).get("Values", {}).items():
            os.environ.setdefault(key, value)


async def main():
    _load_settings()
    from scraper.enrichment import batch_enrich

    with open(GOLDEN, encoding="utf-8") as f:
        golden = json.load(f)
    enriched = await batch_enrich([dict(g["input"]) for g in golden], batch_size=20)

    failed = [g["id"] for g, e in zip(golden, enriched) if e["enrichment_failed"]]
    if failed:
        print(f"Enrichment failed for {len(failed)} postings, nothing written: {failed}")
        return 1
    for g, e in zip(golden, enriched):
        for field in AI_FIELDS:
            g["input"][field] = e.get(field)

    with open(GOLDEN, "w", encoding="utf-8") as f:
        json.dump(golden, f, ensure_ascii=False, indent=1)
    usage = [u for u in {json.dumps(e["enrichment_usage"], sort_keys=True) for e in enriched}]
    print(f"Recorded AI fields for {len(golden)} postings. Token usage per batch:")
    for u in usage:
        print(f"  {u}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
