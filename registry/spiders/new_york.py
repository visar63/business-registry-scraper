import asyncio
import os
import re
from datetime import datetime
from urllib.parse import urlencode

import scrapy
from scrapy.exceptions import CloseSpider
from scrapy.spidermiddlewares.httperror import HttpError

from registry import db


API_URL = "https://data.ny.gov/resource/n9v6-gdp6.json"
FIELDS = (
    "dos_id", "current_entity_name", "initial_dos_filing_date",
    "county", "jurisdiction", "entity_type",
)
DOS_ID = re.compile(r"[0-9]+")


def optional_text(row, key):
    value = row.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    return (value.strip() or None) if value is not None else None


def parse_page(payload, previous_id, page_size):
    if not isinstance(payload, list) or len(payload) > page_size:
        raise ValueError("Expected a JSON array within the requested page size")

    records = []
    for index, row in enumerate(payload, start=1):
        try:
            if not isinstance(row, dict):
                raise ValueError("Expected a JSON object")
            dos_id = row.get("dos_id")
            if not isinstance(dos_id, str) or not DOS_ID.fullmatch(dos_id):
                raise ValueError("Missing or invalid DOS ID")
            if previous_id is not None and dos_id <= previous_id:
                raise ValueError("DOS IDs must increase in source text order")
            name = optional_text(row, "current_entity_name")
            if not name:
                raise ValueError("Missing entity name")
            filed = optional_text(row, "initial_dos_filing_date")
            try:
                filing_date = datetime.fromisoformat(filed).date() if filed else None
            except ValueError:
                raise ValueError("Invalid filing date") from None
            records.append((
                dos_id, name, filing_date, optional_text(row, "county"),
                optional_text(row, "jurisdiction"), optional_text(row, "entity_type"),
            ))
            previous_id = dos_id
        except ValueError as exc:
            raise ValueError(f"Row {index}: {exc}") from None
    return records


class NewYorkRegistrations(scrapy.Spider):
    name = "ny_registrations"
    allowed_domains = ["data.ny.gov"]

    def __init__(self, page_size=500, max_pages=5, after_id=None, **kwargs):
        super().__init__(**kwargs)
        self.page_size = int(page_size)
        self.max_pages = int(max_pages)
        self.after_id = after_id
        self.dsn = os.environ["DATABASE_URL"]
        self.token = os.getenv("SOCRATA_APP_TOKEN")

    async def start(self):
        try:
            await asyncio.to_thread(db.initialize, self.dsn)
        except (db.DatabaseError, ValueError) as exc:
            self.log_db_failure(exc, "initializing the table")
            return
        yield self.page_request(1, self.after_id)

    def page_request(self, page, after_id):
        params = {
            "$select": ",".join(FIELDS),
            "$order": "dos_id ASC",
            "$limit": self.page_size,
        }
        if after_id is not None:
            if not DOS_ID.fullmatch(after_id):
                raise ValueError("Invalid pagination cursor")
            params["$where"] = f"dos_id > '{after_id}'"

        headers = {"Accept": "application/json"}
        if self.token:
            headers["X-App-Token"] = self.token
        return scrapy.Request(
            f"{API_URL}?{urlencode(params)}", headers=headers,
            callback=self.parse, errback=self.request_failed,
            cb_kwargs={"page": page, "after_id": after_id},
        )

    async def parse(self, response, page, after_id):
        stats = self.crawler.stats
        try:
            records = parse_page(response.json(), after_id, self.page_size)
        except ValueError as exc:
            self.logger.error("Rejected page %d after DOS ID %s: %s", page, after_id, exc)
            raise CloseSpider("invalid_source_page") from None

        if not records:
            self.logger.info("Reached source end after DOS ID %s", after_id)
            stats.set_value("registry/complete", "source_end")
            return

        try:
            changed = await asyncio.to_thread(db.write_page, self.dsn, records)
        except (db.DatabaseError, ValueError) as exc:
            self.log_db_failure(exc, f"writing page {page} after DOS ID {after_id}")
            raise CloseSpider("database_error") from None

        last_id = records[-1][0]
        stats.inc_value("registry/rows_fetched", len(records))
        stats.inc_value("registry/rows_changed", changed)
        stats.inc_value("registry/pages_committed")
        stats.set_value("registry/last_committed_id", last_id)
        self.logger.info(
            "Committed page %d: %d fetched, %d inserted or changed, last DOS ID %s",
            page, len(records), changed, last_id,
        )

        if len(records) < self.page_size:
            stats.set_value("registry/complete", "source_end")
            return
        if self.max_pages and page >= self.max_pages:
            stats.set_value("registry/complete", "page_limit")
            return
        yield self.page_request(page + 1, last_id)

    def request_failed(self, failure):
        page = failure.request.cb_kwargs["page"]
        if failure.check(HttpError):
            response = failure.value.response
            self.logger.error(
                "Page %d failed with HTTP %d. Retry-After=%r",
                page, response.status, response.headers.get(b"Retry-After"),
            )
        else:
            self.logger.error("Page %d request failed: %s", page, failure.type.__name__)
        raise CloseSpider("source_request_failed")

    def log_db_failure(self, exc, action):
        self.logger.error(
            "PostgreSQL error %s: %s (SQLSTATE %s)",
            action, type(exc).__name__, getattr(exc, "sqlstate", None),
        )
