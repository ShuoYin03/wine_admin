"""Scrapy downloader middleware backed by the shared proxy pool.

Enable per spider in ``custom_settings``::

    "PROXY_POOL_ENABLED": True,
    "PROXY_POOL_COOLDOWN": 600,          # optional, seconds a blocked proxy rests for this site
    "PROXY_POOL_MAX_RETRIES": 3,         # optional, re-sends per request on block statuses
    "PROXY_POOL_BLOCK_STATUSES": [403, 406, 429],
    "PROXY_POOL_MAX_CONSECUTIVE_BLOCKS": 50,  # optional, close spider after this many in a row

Works for plain Scrapy requests (``meta['proxy']``) and scrapy-playwright requests
(one browser context per proxy, derived from the request's ``playwright_context``).
Requests with ``meta['proxy_pool_skip']`` or an explicit ``meta['proxy']`` are left alone.
"""
from __future__ import annotations

import logging

from scrapy.exceptions import NotConfigured

from shared.proxy import ProxyPool, get_shared_pool

logger = logging.getLogger(__name__)

META_KEY = "proxy_pool_proxy"
RETRY_KEY = "proxy_pool_retries"


class ProxyPoolMiddleware:
    def __init__(
        self,
        pool: ProxyPool,
        crawler,
        block_statuses=(403, 406, 429),
        max_retries: int = 3,
        cooldown: float | None = None,
        max_consecutive_blocks: int = 50,
        playwright_contexts: dict | None = None,
    ):
        self.pool = pool
        self.crawler = crawler
        self.block_statuses = set(int(s) for s in block_statuses)
        self.max_retries = max_retries
        self.cooldown = cooldown
        self.max_consecutive_blocks = max_consecutive_blocks
        self.playwright_contexts = playwright_contexts or {}
        self.consecutive_blocks = 0
        self._closing = False

    @classmethod
    def from_crawler(cls, crawler):
        settings = crawler.settings
        if not settings.getbool("PROXY_POOL_ENABLED", False):
            raise NotConfigured("PROXY_POOL_ENABLED is off")
        pool = get_shared_pool()
        if not len(pool):
            logger.warning(
                "PROXY_POOL_ENABLED but no proxies loaded (check PROXY_LIST_URL / PROXY_URLS). "
                "Requests will go out directly."
            )
            raise NotConfigured("empty proxy pool")
        cooldown = settings.getfloat("PROXY_POOL_COOLDOWN", 0) or None
        return cls(
            pool=pool,
            crawler=crawler,
            block_statuses=settings.getlist("PROXY_POOL_BLOCK_STATUSES", [403, 406, 429]),
            max_retries=settings.getint("PROXY_POOL_MAX_RETRIES", 3),
            cooldown=cooldown,
            max_consecutive_blocks=settings.getint("PROXY_POOL_MAX_CONSECUTIVE_BLOCKS", 50),
            playwright_contexts=settings.getdict("PLAYWRIGHT_CONTEXTS", {}),
        )

    @staticmethod
    def site_for(spider) -> str:
        return getattr(spider, "name", "default")

    # ------------------------------------------------------------------ request
    def process_request(self, request, spider):
        if request.meta.get("proxy_pool_skip") or (
            request.meta.get("proxy") and META_KEY not in request.meta
        ):
            return None

        site = self.site_for(spider)
        proxy = self.pool.get(site)
        if proxy is None:
            self._stat("proxy_pool/exhausted")
            logger.warning("All proxies cooling down for %s; sending %s directly", site, request.url)
            return None

        request.meta[META_KEY] = proxy
        if request.meta.get("playwright"):
            base = request.meta.get("playwright_context", "default")
            base = base.split("__proxy_", 1)[0]
            context_kwargs = dict(self.playwright_contexts.get(base, {}))
            context_kwargs.update(request.meta.get("playwright_context_kwargs") or {})
            context_kwargs["proxy"] = proxy.playwright
            request.meta["playwright_context"] = f"{base}__proxy_{proxy.label}"
            request.meta["playwright_context_kwargs"] = context_kwargs
        else:
            request.meta["proxy"] = proxy.url
        self._stat("proxy_pool/assigned")
        return None

    # ----------------------------------------------------------------- response
    def process_response(self, request, response, spider):
        proxy = request.meta.get(META_KEY)
        if proxy is None:
            return response
        site = self.site_for(spider)

        if response.status not in self.block_statuses:
            self.pool.mark_ok(proxy, site)
            self.consecutive_blocks = 0
            self._stat("proxy_pool/ok")
            return response

        self.pool.mark_bad(proxy, site, cooldown=self.cooldown)
        self.consecutive_blocks += 1
        self._stat(f"proxy_pool/blocked/{response.status}")
        logger.warning(
            "Proxy %s blocked (%s) on %s [%d in a row]",
            proxy.label, response.status, request.url, self.consecutive_blocks,
        )
        self._maybe_close(spider)

        retries = request.meta.get(RETRY_KEY, 0)
        if retries >= self.max_retries or self._closing:
            self._stat("proxy_pool/gave_up")
            return response

        retry = request.replace(dont_filter=True)
        retry.meta[RETRY_KEY] = retries + 1
        retry.meta.pop(META_KEY, None)
        retry.meta.pop("proxy", None)
        retry.meta.pop("playwright_context_kwargs", None)
        if "playwright_context" in retry.meta:
            retry.meta["playwright_context"] = retry.meta["playwright_context"].split("__proxy_", 1)[0]
        retry.priority = request.priority - 1
        self._stat("proxy_pool/retried")
        return retry

    def process_exception(self, request, exception, spider):
        proxy = request.meta.get(META_KEY)
        if proxy is not None:
            self.pool.mark_bad(proxy, self.site_for(spider), cooldown=self.cooldown)
            self._stat("proxy_pool/exception")
        return None

    # ------------------------------------------------------------------ helpers
    def _maybe_close(self, spider):
        if self._closing or self.consecutive_blocks < self.max_consecutive_blocks:
            return
        self._closing = True
        reason = "proxy_pool_blocked"
        logger.error(
            "%d consecutive blocked responses for %s; closing spider (%s)",
            self.consecutive_blocks, self.site_for(spider), reason,
        )
        self.crawler.engine.close_spider(spider, reason)

    def _stat(self, key: str):
        stats = getattr(self.crawler, "stats", None)
        if stats is not None:
            stats.inc_value(key)
