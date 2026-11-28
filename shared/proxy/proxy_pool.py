"""Shared proxy pool for all crawlers and tools.

Sources, in priority order:
  1. ``PROXY_LIST_URL``   - a download URL (e.g. Webshare list download), fetched once.
  2. local cache file     - ``PROXY_CACHE_PATH`` (written after every successful download).
  3. ``PROXY_URLS``       - inline list in the environment (comma/whitespace separated).

Accepted entry formats: ``host:port``, ``host:port:user:pass`` (Webshare default),
``scheme://[user:pass@]host:port``.

Credentials are never logged: use ``Proxy.label`` for logs.
"""
from __future__ import annotations

import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import requests

logger = logging.getLogger(__name__)

DEFAULT_CACHE_PATH = Path(__file__).resolve().parents[2] / "wine_spider" / "proxy_state" / "proxies.txt"
DEFAULT_COOLDOWN_SECONDS = 600


@dataclass(frozen=True)
class Proxy:
    host: str
    port: int
    username: str | None = None
    password: str | None = None
    scheme: str = "http"

    @property
    def label(self) -> str:
        """Safe identifier for logs/stats (no credentials)."""
        return f"{self.host}:{self.port}"

    @property
    def url(self) -> str:
        """``scheme://user:pass@host:port`` for Scrapy ``meta['proxy']``, requests, curl_cffi."""
        auth = ""
        if self.username:
            auth = quote(self.username, safe="")
            if self.password is not None:
                auth += ":" + quote(self.password, safe="")
            auth += "@"
        return f"{self.scheme}://{auth}{self.host}:{self.port}"

    @property
    def playwright(self) -> dict:
        proxy = {"server": f"{self.scheme}://{self.host}:{self.port}"}
        if self.username:
            proxy["username"] = self.username
        if self.password is not None:
            proxy["password"] = self.password
        return proxy

    @property
    def requests_proxies(self) -> dict[str, str]:
        return {"http": self.url, "https": self.url}


def parse_proxy_entry(entry: str) -> Proxy:
    entry = (entry or "").strip()
    if not entry:
        raise ValueError("Empty proxy entry")

    if "://" in entry:
        parsed = urlsplit(entry)
        if not parsed.hostname or not parsed.port:
            raise ValueError("Invalid proxy URL (host/port missing)")
        return Proxy(
            host=parsed.hostname,
            port=parsed.port,
            username=unquote(parsed.username) if parsed.username else None,
            password=unquote(parsed.password) if parsed.password is not None else None,
            scheme=parsed.scheme,
        )

    parts = entry.split(":", 3)
    if len(parts) not in (2, 4):
        raise ValueError("Invalid proxy entry: expected host:port or host:port:user:pass")
    host, port = parts[0].strip(), parts[1].strip()
    if not host or not port.isdigit():
        raise ValueError("Invalid proxy host/port")
    if len(parts) == 4:
        return Proxy(host=host, port=int(port), username=parts[2], password=parts[3])
    return Proxy(host=host, port=int(port))


def split_proxy_entries(raw: str | None) -> list[str]:
    return [e.strip() for e in re.split(r"[\s,]+", raw or "") if e.strip()]


def parse_proxy_list(raw: str | None) -> list[Proxy]:
    proxies: list[Proxy] = []
    seen: set[Proxy] = set()
    for entry in split_proxy_entries(raw):
        try:
            proxy = parse_proxy_entry(entry)
        except ValueError as exc:
            logger.warning("Skipping invalid proxy entry: %s", exc)
            continue
        if proxy not in seen:
            seen.add(proxy)
            proxies.append(proxy)
    return proxies


def download_proxy_list(url: str, timeout: float = 20.0) -> list[Proxy]:
    response = requests.get(url, timeout=timeout)
    response.raise_for_status()
    text = response.text.strip()
    if text.startswith("{") or text.startswith("["):
        # Webshare returns JSON on errors, e.g. {"download_token":[{"message":"Invalid download token"}]}
        raise ValueError(f"Proxy list download returned an error payload: {text[:200]}")
    return parse_proxy_list(text)


def load_proxies(
    list_url: str | None = None,
    cache_path: str | Path | None = None,
    inline: str | None = None,
) -> list[Proxy]:
    list_url = os.getenv("PROXY_LIST_URL", "") if list_url is None else list_url
    cache_path = Path(cache_path or os.getenv("PROXY_CACHE_PATH") or DEFAULT_CACHE_PATH)
    inline = os.getenv("PROXY_URLS", "") if inline is None else inline

    if list_url:
        try:
            proxies = download_proxy_list(list_url)
            if proxies:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text("\n".join(p.url for p in proxies), encoding="utf-8")
                logger.info("Loaded %d proxies from PROXY_LIST_URL", len(proxies))
                return proxies
            logger.warning("PROXY_LIST_URL returned no proxies")
        except Exception as exc:  # network errors, bad token, ...
            # Never log the URL itself: it embeds the provider's download token.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status}" if status else type(exc).__name__
            logger.warning("Failed to download proxy list from PROXY_LIST_URL (%s)", detail)

    if cache_path.exists():
        proxies = parse_proxy_list(cache_path.read_text(encoding="utf-8"))
        if proxies:
            logger.info("Loaded %d proxies from cache %s", len(proxies), cache_path)
            return proxies

    proxies = parse_proxy_list(inline)
    if proxies:
        logger.info("Loaded %d proxies from PROXY_URLS", len(proxies))
    return proxies


@dataclass
class _Stats:
    ok: int = 0
    failed: int = 0


@dataclass
class ProxyPool:
    """Thread-safe pool with per-site sticky selection and per-site cooldown."""

    proxies: list[Proxy]
    cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS
    sticky: bool = True
    clock: callable = time.monotonic
    _cooldowns: dict[tuple[str, Proxy], float] = field(default_factory=dict)
    _current: dict[str, Proxy] = field(default_factory=dict)
    _stats: dict[tuple[str, Proxy], _Stats] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_env(cls, cooldown_seconds: float | None = None, **kwargs) -> "ProxyPool":
        if cooldown_seconds is None:
            cooldown_seconds = float(os.getenv("PROXY_COOLDOWN_SECONDS", DEFAULT_COOLDOWN_SECONDS))
        return cls(proxies=load_proxies(**kwargs), cooldown_seconds=cooldown_seconds)

    def __len__(self) -> int:
        return len(self.proxies)

    def _available(self, site: str) -> list[Proxy]:
        now = self.clock()
        return [p for p in self.proxies if self._cooldowns.get((site, p), 0) <= now]

    def get(self, site: str = "default") -> Proxy | None:
        """Return a usable proxy for ``site`` (None if pool empty or all cooling down)."""
        with self._lock:
            available = self._available(site)
            if not available:
                return None
            current = self._current.get(site)
            if self.sticky and current in available:
                return current
            proxy = random.choice(available)
            self._current[site] = proxy
            return proxy

    def rotate(self, site: str = "default") -> Proxy | None:
        """Drop the sticky choice for ``site`` and pick another proxy."""
        with self._lock:
            self._current.pop(site, None)
        return self.get(site)

    def mark_ok(self, proxy: Proxy, site: str = "default") -> None:
        with self._lock:
            self._stats.setdefault((site, proxy), _Stats()).ok += 1

    def mark_bad(self, proxy: Proxy, site: str = "default", cooldown: float | None = None) -> None:
        with self._lock:
            self._stats.setdefault((site, proxy), _Stats()).failed += 1
            self._cooldowns[(site, proxy)] = self.clock() + (
                self.cooldown_seconds if cooldown is None else cooldown
            )
            if self._current.get(site) == proxy:
                self._current.pop(site, None)
        logger.info("Proxy %s cooling down for site %s", proxy.label, site)

    def available_count(self, site: str = "default") -> int:
        with self._lock:
            return len(self._available(site))

    def stats(self, site: str | None = None) -> dict[str, dict[str, int]]:
        with self._lock:
            return {
                p.label: {"ok": s.ok, "failed": s.failed}
                for (st, p), s in self._stats.items()
                if site is None or st == site
            }


_shared_pool: ProxyPool | None = None
_shared_lock = threading.Lock()


def get_shared_pool() -> ProxyPool:
    """Process-wide pool, loaded lazily from the environment."""
    global _shared_pool
    with _shared_lock:
        if _shared_pool is None:
            _shared_pool = ProxyPool.from_env()
        return _shared_pool


def reset_shared_pool() -> None:
    global _shared_pool
    with _shared_lock:
        _shared_pool = None
