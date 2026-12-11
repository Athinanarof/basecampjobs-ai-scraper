# basecampjobs-ai-scraper

Automated job scraper for the Basecamp outdoor industry job board. Runs daily on Azure Functions, pulls job listings from outdoor industry companies via ATS APIs and Firecrawl, enriches them with Azure OpenAI, and publishes them straight to Basecamp.

---

## How It Works

```
Daily timer (6am UTC)
    Basecamp API → URLs of jobs it already has (GET Job/scrapped-urls); the run stops if unreachable
         ↓
    ├── ATS APIs (Greenhouse / Lever / SmartRecruiters) → free structured JSON
    └── Firecrawl → scrapes any JS-rendered career page (REI, Workday, iCIMS, etc.)
         ↓
    Deduplication → skips URLs Basecamp already has (no duplicate jobs) and URLs
                    already processed but not published (Azure Table Storage cache)
         ↓
    Basecamp skill/focus matching → matches scraped text against Basecamp's own Skills and Focuses
         ↓
    Azure OpenAI gpt-5-mini → reads the text: title, introduction, remote status, job type, etc.
         ↓
    Field rules in code → job type, location, experience and salary (see below)
         ↓
    Azure Table Storage → archives the enriched record
         ↓
    Basecamp API → publishes outdoor-industry jobs live (create-external-job)
```

---

## How Fields Are Resolved

Job type and experience are decided in code from three sources, so the same posting always gives the same result. Location and salary are read by the AI and checked in code (see the table).

- **Posting text**: the description itself.
- **JSON-LD**: structured data career sites embed for search engines, following the [schema.org JobPosting](https://schema.org/JobPosting) format ([Google's guide](https://developers.google.com/search/docs/appearance/structured-data/job-posting)). It's invisible to visitors and usually carries the job type (`employmentType`), location (`jobLocation`) and sometimes the experience level.
- **Labeled lines**: some job platforms print fixed labels in the page. [JazzHR](https://www.jazzhr.com/) (Cotopaxi) writes `Job Type:` / `Job Level:` lines, and Workday (Patagonia) a `time type` header. They're read before the description is cleaned for publishing (`scraper/firecrawl.py`, `page_fields`).

| Field | Rule | Code |
|---|---|---|
| Job type | `Job Type:` label → title or `Role:` line → AI reading of the text → JSON-LD → Full-time (seasonal with no hours stated → Seasonal part-time). Only the 6 types the web app shows are sent, never "Other". `TEMPORARY`, fixed-term and seasonal map to Seasonal | `scraper/job_type.py` |
| Location | The AI reads each location from the posting and the page's location label (Workday `ASIA > BGD > Dhaka > ...`), with the sentence it came from, plus lat/lng. Code keeps it only if that sentence is in the posting, the city is in it, and the country and state are real ISO codes (a state code that isn't real is looked up by the state's name); the state is sent without the country prefix (`CA`, Antwerp's `VAN`). A city is never sent without a state. When the posting names a state but no city (`United States, WA`), the state is sent alone. When it names only a country, the country is sent alone and the job is Remote in region, in that country. Every location is sent when there are several. If the AI gives nothing usable, JSON-LD is used when it resolves to a real city and state: US/Canada through a local [GeoNames](https://www.geonames.org/) table (store names reduced to a real city, `Chicago Mag Mile, IL Store` → Chicago, IL, with lat/lng), elsewhere a real ISO region. Otherwise empty | `scraper/location.py`, `scraper/data/cities_us_ca.tsv` |
| Experience | Years in the requirements; when several are listed, the lowest wins (`3-5 years` → 3+). Without years, the level (`Entry Level`). 1+ years when the posting says nothing | `scraper/experience.py` |
| Salary | The AI reads the base pay (min, max, period, currency) with the sentence it came from. When the posting gives several rates or ranges (per location, state or shift), it's one range for the whole job, from the lowest to the highest amount. Code keeps it only if that sentence is in the posting, both amounts appear in it, the period is one Basecamp accepts and min ≤ max. Amounts are kept as stated, in any currency; the currency is stored but not sent (Basecamp has no currency field). If the AI gives nothing usable, JSON-LD `baseSalary` is used when it fits; otherwise empty | `scraper/salary.py` |

---

## Prerequisites

Before you start, make sure you have the following installed and ready.

**Software**
- [Python 3.11](https://www.python.org/downloads/) (check "Add Python to PATH" during install)
- [VS Code](https://code.visualstudio.com/) with the [Azurite extension](https://marketplace.visualstudio.com/items?itemName=Azurite.azurite) installed

**Accounts & API Keys (you will need all three)**

| Service | What it's for | Get it at |
|---|---|---|
| [Firecrawl](https://firecrawl.dev) | Scrapes career pages that require JavaScript | firecrawl.dev → Sign up → API Keys |
| [Azure AI Foundry](https://ai.azure.com) | Enriches raw job text into structured fields | Azure Portal → Create Azure OpenAI resource → then deploy model in Azure AI Foundry |
| [Azure Storage](https://portal.azure.com) | Stores jobs and dedup cache (local: Azurite handles this) | Same Azure resource group |

---

## Installation

**1. Clone the repo**
```bash
git clone https://github.com/Athinanarof/basecampjobs-ai-scraper.git
cd basecampjobs-ai-scraper
```

**2. Create a virtual environment**
```bash
python -m venv .venv
```

**3. Activate it**

On Windows:
```powershell
.venv\Scripts\activate
```

On Mac/Linux:
```bash
source .venv/bin/activate
```

**4. Install dependencies**
```bash
pip install -r requirements.txt
```

---

## Configuration

**1. Copy the example settings file**
```bash
cp local.settings.json.example local.settings.json
```

**2. Open `local.settings.json` and fill in your keys**

```json
{
  "IsEncrypted": false,
  "Values": {
    "AzureWebJobsStorage": "UseDevelopmentStorage=true",
    "FUNCTIONS_WORKER_RUNTIME": "python",
    "AZURE_STORAGE_CONNECTION_STRING": "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;...",
    "FIRECRAWL_API_KEY": "fc-xxxxxxxxxxxxxxxx",
    "FIRECRAWL_JOBS_PER_COMPANY": "5",
    "AZURE_OPENAI_API_KEY": "your-azure-openai-key",
    "AZURE_OPENAI_ENDPOINT": "https://your-resource.openai.azure.com/",
    "AZURE_OPENAI_DEPLOYMENT": "gpt-4o-mini",
    "BASECAMP_API_BASE_URL": "https://basecamp-develop.azurewebsites.net/api",
    "BASECAMP_USERNAME": "your-scrapping-role-username",
    "BASECAMP_PASSWORD": "your-scrapping-role-password"
  }
}
```

> `local.settings.json` is in `.gitignore`, your keys will never be committed.

**Where to find each key:**

- `FIRECRAWL_API_KEY` → [firecrawl.dev](https://firecrawl.dev) → Dashboard → API Keys
- `FIRECRAWL_JOBS_PER_COMPANY` → optional, defaults to `5`. Caps how many job
  pages get scraped per Firecrawl company (REI, Patagonia, Cotopaxi) per run, raise
  it to pull more of each company's listings, at the cost of more Firecrawl
  credits and a longer run (`scraper/firecrawl.py` sleeps 7s between requests
  to stay under the free plan's rate limit).
- `AZURE_OPENAI_API_KEY` → [Azure AI Foundry](https://ai.azure.com) → Deployments → `gpt-5-mini-deploy` → copy **API Key**
- `AZURE_OPENAI_ENDPOINT` → [Azure AI Foundry](https://ai.azure.com) → Deployments → `gpt-5-mini-deploy` → copy **Project endpoint**
- `AZURE_STORAGE_CONNECTION_STRING` → leave as-is for local development (Azurite handles it)
- `BASECAMP_USERNAME` / `BASECAMP_PASSWORD` → credentials for a Basecamp
  account with the `Scrapping` role. Only needed for `--step push` (see
  below), every other step works without them.

---

## Running Locally

**Start Azurite first** (local Azure Storage emulator)

In VS Code: press `F1` → type `Azurite: Start` → press Enter.  
You should see "Azurite Blob/Queue/Table service is starting" in the status bar.

---

### Test each step individually

**Step 1: ATS APIs** (free, no API keys needed)
```powershell
python run_local.py --step ats
```
Fetches jobs from Greenhouse, Lever, and SmartRecruiters for all companies in `companies.json`. Use this to verify company slugs are correct.

---

**Step 2: Firecrawl** (needs `FIRECRAWL_API_KEY` and Azurite running, see above)
```powershell
python run_local.py --step firecrawl
```
Scrapes career pages for companies marked `"ats": "firecrawl"` in `companies.json` (REI, Patagonia, Cotopaxi). Only scrapes job URLs not already in the dedup cache (Azure Table Storage), so it needs Azurite running even for this step alone. Uses Firecrawl credits.

---

**Step 3: Enrichment** (needs `AZURE_OPENAI_API_KEY`)
```powershell
python run_local.py --step enrich
```
Runs Azure OpenAI enrichment on sample job data. Confirms AI keys are working and the output format is correct. Uses a small number of tokens.

> The whole cleaned description is sent to the AI (`scraper/enrichment.py`). Each batch's token usage is saved on the jobs as `enrichment_usage`.

---

**Step 4: Push to Basecamp** (needs `BASECAMP_USERNAME`/`BASECAMP_PASSWORD`)
```powershell
python run_local.py --step push
```
Sends everything in `jobs_output.json` to the real `create-external-job` API
on `basecamp-develop`, creating actual job listings, not a preview. Never
runs as part of `--step all`; trigger it deliberately. Already-pushed URLs
are tracked in `debug/pushed_urls.json`, so re-running this only pushes new jobs.

---

**Full pipeline**
```powershell
python run_local.py
```
Runs all steps end-to-end except push: ATS fetch → Firecrawl scrape → dedup → enrich → save to Azurite. Run `--step push` separately when you're ready to actually publish. Add `--skip-ats` to run only the Firecrawl companies.

---

## Testing

Two checks, both offline (no API keys, no credits), plus one script to refresh the AI's saved answers:

**Unit tests**: rules for each field, one case at a time, plus the whole nightly run.
```powershell
.venv\Scripts\python.exe -m unittest discover tests
```
`tests/test_pipeline.py` runs the real `function_app._run()` with Firecrawl, the AI, Azure Storage and Basecamp replaced by the fakes in `tests/fake_services.py`. Tests marked `expectedFailure` are known problems: once one is fixed, the suite fails until its mark is removed.

**Golden set (eval)**: 68 real job postings, saved with the correct answer for job type, remote status, location, additional location, experience and pay, checked by a person. It answers one question: *did my change break a posting that used to come out right?*

Each posting in `tests/golden/golden_set.json` stores:
1. **The page text**, saved when it was added (`input`). The site is never visited again.
2. **The AI's answers** about that text (also in `input`: `locations`, `salary`, `employment_type`…).
3. **The correct answers**, from the person's review (`expected`).

**What to run:**

| You changed… | Run | Cost |
|---|---|---|
| code (rules, checks, payload) | `run_eval.py`: re-runs the code on the saved text and answers, prints the score | free |
| the AI's prompt, model or input | first `record_ai.py` (asks the AI again about the saved text and replaces only its answers), then `run_eval.py` | about $0.13 |
| nothing; you just want to check | `run_eval.py` (CI runs it on every push) | free |

```powershell
.venv\Scripts\python.exe tests\golden\run_eval.py
.venv\Scripts\python.exe tests\golden\record_ai.py   # needs local.settings.json
```
`run_eval.py` prints the score per field, company and platform plus every failure, and saves the detail to `tests/golden/results/<timestamp>.json` (gitignored). `record_ai.py` doesn't scrape, doesn't add or remove postings, and never changes the correct answers; its token usage and cost go to `tests/golden/ai_usage.json`.

GitHub Actions runs the unit tests and the eval on every pull request and push (`.github/workflows/tests.yml`), and `deploy.yml` only deploys when they pass. A failure in the eval means a change broke a posting that used to come out right, or a business rule changed and the correct answer needs updating.

**Updating the golden set**: when a real posting comes out wrong, add it with its correct value and rebuild with `tests/golden/build_golden_set.py` (`--enriched` pipeline output, `--proposals` proposed values, `--reviews` exported reviews).

---

## Adding Companies

Open `companies.json`. Each entry follows this format:

**For companies using Greenhouse, Lever, or SmartRecruiters:**
```json
{"name": "Patagonia", "ats": "greenhouse", "slug": "patagonia"}
```
The `slug` is the company identifier visible in their career page URL:
```
https://boards.greenhouse.io/patagonia  →  slug: "patagonia"
https://jobs.lever.co/blackdiamond      →  slug: "blackdiamond"
```

**For any other career page (Workday, iCIMS, custom sites):**
```json
{"name": "REI", "ats": "firecrawl", "url": "https://rei.jobs/jobs"}
```
Use the URL of the main jobs listing page, not a specific job posting.

After adding a company, run `--step ats` or `--step firecrawl` to verify it works before committing.

---

## Project Structure

```
basecampjobs-ai-scraper/
├── function_app.py          # Azure Functions Timer Trigger, entry point
├── companies.json           # List of outdoor industry companies to scrape
├── run_local.py             # Local test runner
├── requirements.txt         # Python dependencies
├── host.json                # Azure Functions runtime config
├── local.settings.json      # Your API keys (not committed)
├── local.settings.json.example
├── scraper/
│   ├── ats.py               # Greenhouse / Lever / SmartRecruiters API adapters
│   ├── firecrawl.py         # Firecrawl scraper for JS-rendered career pages
│   ├── fetcher.py           # Plain HTTP fetcher (static pages fallback)
│   ├── enrichment.py        # Azure OpenAI gpt-5-mini batch enrichment
│   ├── job_type.py          # Job type rules (label, title, AI, JSON-LD)
│   ├── location.py          # City, state code, country and lat/lng
│   ├── experience.py        # Years of experience from the posting
│   ├── salary.py            # Salary extraction from the posting text
│   ├── data/
│   │   └── cities_us_ca.tsv # GeoNames US + Canada city table (lat/lng)
│   ├── payload.py           # Maps enriched jobs to the create-external-job payload shape
│   └── basecamp_client.py   # Real Basecamp API client (login + create-external-job)
├── storage/
│   ├── cache.py             # Azure Table Storage URL deduplication
│   └── writer.py            # Azure Table Storage job writer
├── tests/
│   ├── test_*.py            # Unit tests
│   ├── fake_services.py     # Fakes of every external service, for test_pipeline.py
│   └── golden/              # Golden set eval (golden_set.json, run_eval.py, record_ai.py, build_golden_set.py)
└── .github/
    └── workflows/
        ├── tests.yml        # GitHub Actions → unit tests + golden set eval on PRs and pushes
        └── deploy.yml       # GitHub Actions → runs tests, then deploys to Azure on push to main
```

> **Why `storage/cache.py` uses its own Table Storage instead of Basecamp's main database:** it's a narrow, scraper-only concern with no relevance to the rest of the platform. Keeping it here avoids adding a table/endpoint to `basecampjobs-core` and stays fast, direct storage access instead of extra HTTP round-trips per URL. Cost stays effectively $0 either way.

---

## Deploying to Azure

**1. Create Azure resources**
- Azure Function App (Python 3.11, Consumption plan)
- Azure Storage Account
- Azure OpenAI resource with `gpt-4o-mini` deployed

**2. Set environment variables in Azure Portal**

Go to your Function App → Settings → Environment variables → add:
- `FIRECRAWL_API_KEY`
- `FIRECRAWL_JOBS_PER_COMPANY`, optional, defaults to `5`. See Configuration above.
- `AZURE_OPENAI_API_KEY`
- `AZURE_OPENAI_ENDPOINT`
- `AZURE_OPENAI_DEPLOYMENT`
- `AZURE_STORAGE_CONNECTION_STRING`
- `BASECAMP_USERNAME` / `BASECAMP_PASSWORD`, a Basecamp account with the
  `Scrapping` role. Without these the nightly run still fetches and enriches
  jobs but can't publish them.
- `BASECAMP_API_BASE_URL`, optional, defaults to the `develop` environment.

**3. Connect GitHub Actions**

In Azure Portal → your Function App → Deployment Center → GitHub → authorize and select this repo.  
Or add the publish profile as a secret `AZURE_FUNCTIONAPP_PUBLISH_PROFILE` in your GitHub repo settings.

Push to `main`, GitHub Actions deploys automatically.

---

## Monthly Cost Estimate

| Component | Cost |
|---|---|
| Azure Functions | ~$0 (free tier) |
| Azure Table Storage | ~$0 at this scale |
| Azure OpenAI GPT-5-mini | ~$0.25 per month |
| Firecrawl | Free (1,000 credits/month) → $16/month if over |
| **Total** | **~$0.25–$17/month** |

**Firecrawl credit breakdown: 1 credit = 1 page scraped (no multipliers).**

Each Firecrawl company uses:
- 1 credit to render the job board and take its job URLs (the newest jobs, as a browser shows them)
- 1 credit per individual job page scraped

| Company | Est. active jobs | Credits/month |
|---|---|---|
| REI | ~200 | ~201 |
| Backcountry | ~50 | ~51 |
| **Total (current list)** | | **~252 credits** |

> This table assumes every active job gets scraped. In practice each run only
> scrapes the first `FIRECRAWL_JOBS_PER_COMPANY` job pages per company
> (default `5`, see Configuration above), so real usage is well under this
> table until that's raised.

The free tier (1,000 credits/month) comfortably covers the current company list with room for ~3 more REI-sized companies. All companies on Greenhouse, Lever, and SmartRecruiters use their free public APIs and cost **zero Firecrawl credits** regardless of job volume.
