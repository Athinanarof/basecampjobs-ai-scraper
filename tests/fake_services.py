"""
Fakes for every external service, so tests can run the real nightly pipeline
(function_app._run) offline: no credits, no tokens, no network.

Only the outer edge is faked: Firecrawl's client, the AI's client, the storage tables and
the calls to Basecamp's API. Everything between them is the project's code.

    services = FakeServices(boards={BOARD: [JOB_1, JOB_2]})
    services.run_night()
    services.published        # job URLs Basecamp received

State is kept between calls to run_night(), so a second call is "the next night".
"""
import asyncio
import json
import os
import re
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Dict, List
from unittest.mock import AsyncMock, patch

from azure.core.exceptions import ResourceNotFoundError

import function_app
from scraper import basecamp_client, enrichment, firecrawl
from scraper.urls import normalize_job_url
from storage import cache, writer

DEAD_PAGE = "The page you are looking for doesn't exist."


class FakeTable:
    """An Azure Storage table in memory."""

    def __init__(self):
        self.entities = {}

    def get_entity(self, partition_key, row_key):
        if (partition_key, row_key) not in self.entities:
            raise ResourceNotFoundError("not found")
        return self.entities[(partition_key, row_key)]

    def upsert_entity(self, entity):
        self.entities[(entity["PartitionKey"], entity["RowKey"])] = entity


class FakeServices:
    """boards: job board URL -> the job URLs it lists. The sets below hold job URLs and
    choose what goes wrong (or differently) for each one; change them between nights."""

    def __init__(self, boards: Dict[str, List[str]]):
        self.boards = boards
        self.dead_pages = set()          # the page is no longer a real posting
        self.ai_skips = set()            # the AI gives no answer for the job
        self.not_outdoor = set()         # the AI says it isn't an outdoor-industry job
        self.publish_errors = set()      # Basecamp rejects the job
        self.basecamp_down = False       # every login fails
        self.publish_login_fails = False  # only the login before publishing fails

        self.in_basecamp = set()         # normalized URLs Basecamp already has
        self.published = []              # job URLs Basecamp received, in order
        self.scraped = []                # job pages Firecrawl was asked for, in order
        self.seen_table = FakeTable()
        self.jobs_table = FakeTable()
        self._logins = 0

    # Firecrawl

    def scrape_url(self, url, formats, **_):
        if formats == ["links"]:
            return SimpleNamespace(links=self.boards[url])
        self.scraped.append(url)
        text = DEAD_PAGE if url in self.dead_pages else f"# Trail Guide\n\nLead hikes. Apply at {url}"
        return SimpleNamespace(markdown=text, raw_html="", metadata={"title": "Trail Guide"})

    # Azure OpenAI

    def _ai_answer(self, messages, **_):
        jobs = []
        for number, url in re.findall(r"^JOB (\d+)\nURL: (\S+)", messages[-1]["content"], re.MULTILINE):
            if url not in self.ai_skips:
                jobs.append({"job_number": int(number), "title": "Trail Guide", "remote_status": "onsite",
                             "is_outdoor_industry": url not in self.not_outdoor})
        message = SimpleNamespace(content=json.dumps({"jobs": jobs}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)

    # Basecamp

    async def _login(self):
        self._logins += 1
        # The first login of a run reads the known URLs, the second one publishes.
        if self.basecamp_down or (self.publish_login_fails and self._logins > 1):
            raise RuntimeError("login failed")
        return "token"

    async def _scrapped_urls(self, token):
        return set(self.in_basecamp)

    async def _create_job(self, payload, token):
        url = payload["howToApply"]["urlOrEmail"]
        if url in self.publish_errors:
            raise RuntimeError("500")
        self.published.append(url)
        self.in_basecamp.add(normalize_job_url(url))
        return f"job-{len(self.published)}"

    def run_night(self):
        """One run of the real pipeline against the fakes."""
        self._logins = 0
        companies = [{"name": f"Company {i}", "ats": "firecrawl", "url": url} for i, url in enumerate(self.boards, 1)]
        ai_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self._ai_answer)))
        with ExitStack() as stack:
            for fake in (
                patch.dict(os.environ, {"FIRECRAWL_JOBS_PER_COMPANY": "5", "AZURE_OPENAI_DEPLOYMENT": "fake"}),
                patch.object(function_app, "load_companies", lambda: companies),
                patch.object(firecrawl, "_get_client", lambda: self),
                patch.object(firecrawl.time, "sleep", lambda seconds: None),
                patch.object(enrichment, "_get_client", lambda: ai_client),
                patch.object(cache, "_table_client", lambda: self.seen_table),
                patch.object(writer, "_table_client", lambda: self.jobs_table),
                patch.object(basecamp_client, "login", self._login),
                patch.object(basecamp_client, "get_scrapped_urls", self._scrapped_urls),
                patch.object(basecamp_client, "extract_skills", AsyncMock(return_value=["Hiking"])),
                patch.object(basecamp_client, "extract_focuses", AsyncMock(return_value=["Guiding"])),
                patch.object(basecamp_client, "create_job", self._create_job),
                patch.object(basecamp_client.asyncio, "sleep", AsyncMock()),
            ):
                stack.enter_context(fake)
            asyncio.run(function_app._run())
