"""
Re-records the AI's answers saved in each golden posting, so run_eval.py stays offline.
Run it when the enrichment prompt or its input changes. Calls Azure OpenAI (needs
local.settings.json); uses the pipeline's own batch_enrich.

Run from the repo root:  python tests/golden/record_ai.py
Overwrites the AI fields of tests/golden/golden_set.json; expected values are untouched.
Writes the run's token usage and cost to tests/golden/ai_usage.json.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

GOLDEN = os.path.join(ROOT, "tests", "golden", "golden_set.json")
USAGE = os.path.join(ROOT, "tests", "golden", "ai_usage.json")
# gpt-5-mini, USD per million tokens (third-party price trackers, 2026-12-01; check Azure's price sheet).
PRICE_INPUT, PRICE_OUTPUT = 0.25, 2.00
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
    enriched = await batch_enrich([dict(g["input"]) for g in golden])

    failed = [g["id"] for g, e in zip(golden, enriched) if e["enrichment_failed"]]
    if failed:
        print(f"Enrichment failed for {len(failed)} postings, nothing written: {failed}")
        return 1
    for g, e in zip(golden, enriched):
        for field in AI_FIELDS:
            g["input"][field] = e.get(field)

    with open(GOLDEN, "w", encoding="utf-8") as f:
        json.dump(golden, f, ensure_ascii=False, indent=1)
    # Jobs in one batch share the same usage dict, so one entry per batch.
    batches = list({id(e["enrichment_usage"]): e["enrichment_usage"] for e in enriched}.values())
    prompt = sum(b["prompt_tokens"] for b in batches)
    completion = sum(b["completion_tokens"] for b in batches)
    cost = prompt * PRICE_INPUT / 1e6 + completion * PRICE_OUTPUT / 1e6
    summary = {
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "postings": len(golden),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "reasoning_tokens": sum(b["reasoning_tokens"] or 0 for b in batches),
        "max_completion_tokens_in_a_call": max(b["completion_tokens"] for b in batches),
        "price_usd_per_million": {"input": PRICE_INPUT, "output": PRICE_OUTPUT},
        "cost_usd": round(cost, 4),
        "cost_usd_per_1000_jobs": round(cost / len(golden) * 1000, 2),
        "batches": batches,
    }
    with open(USAGE, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(f"Recorded AI fields for {len(golden)} postings in {len(batches)} calls: "
          f"{prompt} input + {completion} output tokens = ${cost:.4f} "
          f"(${summary['cost_usd_per_1000_jobs']} per 1,000 jobs) -> {USAGE}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
