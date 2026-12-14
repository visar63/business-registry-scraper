import json
import os
from itertools import cycle
from urllib.parse import urlsplit


def proxy_urls():
    """Load optional HTTP CONNECT proxies from a JSON array."""
    try:
        urls = json.loads(os.getenv("REGISTRY_PROXY_URLS", "[]"))
        if not isinstance(urls, list):
            raise ValueError
        for url in urls:
            if not isinstance(url, str) or any(c.isspace() for c in url):
                raise ValueError
            parts = urlsplit(url)
            if (
                parts.scheme != "http"
                or not parts.hostname
                or not parts.port
                or parts.path not in ("", "/")
                or parts.query
                or parts.fragment
            ):
                raise ValueError
    except ValueError:
        raise ValueError(
            "REGISTRY_PROXY_URLS must be a JSON array of http://host:port URLs."
        ) from None
    return urls


class RoundRobinProxy:
    def __init__(self):
        self.proxies = cycle(proxy_urls())

    def process_request(self, request):
        # Scrapy retries copy request metadata and retain the assigned proxy.
        if "proxy" not in request.meta:
            request.meta["proxy"] = next(self.proxies, None)
