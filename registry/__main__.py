import argparse
import logging
import os

from scrapy.crawler import CrawlerProcess
from scrapy.settings import Settings

from registry.proxies import proxy_urls
from registry.spiders.new_york import DOS_ID, NewYorkRegistrations


def main():
    parser = argparse.ArgumentParser(description="Import NY active business registrations")
    parser.add_argument("--page-size", type=int, default=500, help="1–1000, default 500")
    parser.add_argument("--max-pages", type=int, default=5, help="0 for all pages, default 5")
    parser.add_argument("--after-id", help="Resume after the last committed DOS ID")
    args = parser.parse_args()
    if not 1 <= args.page_size <= 1000 or args.max_pages < 0:
        parser.error("page size must be 1–1000 and max pages must be nonnegative")
    if args.after_id is not None and not DOS_ID.fullmatch(args.after_id):
        parser.error("--after-id must contain only digits")
    if not os.getenv("DATABASE_URL", "").strip():
        parser.error("Set DATABASE_URL to a PostgreSQL connection string")
    try:
        proxy_urls()
    except ValueError as exc:
        parser.error(str(exc))

    settings = Settings()
    settings.setmodule("registry.settings", priority="project")
    process = CrawlerProcess(settings)
    crawler = process.create_crawler(NewYorkRegistrations)
    process.crawl(crawler, **vars(args))
    process.start()

    stats = crawler.stats.get_stats() if crawler.stats else {}
    completed = stats.get("registry/complete")
    logger = logging.getLogger("registry")
    if completed and stats.get("finish_reason") == "finished" and not process.bootstrap_failed:
        logger.info("Import completed: %s", completed)
        return 0
    logger.error(
        "Import incomplete. Last committed DOS ID in this run: %s",
        stats.get("registry/last_committed_id", "none"),
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
