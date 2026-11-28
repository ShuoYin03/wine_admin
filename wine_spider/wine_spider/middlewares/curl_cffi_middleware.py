"""Generic curl_cffi downloader: browser-grade TLS/HTTP2 fingerprint for plain requests.

Requests with ``meta['curl_cffi'] = True`` are fetched through curl_cffi (impersonating
Chrome) instead of Scrapy's Twisted downloader. Place it late (e.g. 950) so that
cookies/headers set by earlier middlewares (CookiesMiddleware, login middlewares) are
already on the request; responses flow back through them as usual (Set-Cookie included).

Requests answered here never reach Scrapy's downloader, so DOWNLOAD_DELAY and
CONCURRENT_REQUESTS_PER_DOMAIN do NOT apply to them. This middleware therefore does its own
pacing (a semaphore + minimum randomized gap between request starts).

Settings:
    CURL_CFFI_IMPERSONATE   default "chrome"
    CURL_CFFI_TIMEOUT       default 45 seconds
    CURL_CFFI_CONCURRENCY   default CONCURRENT_REQUESTS_PER_DOMAIN (number of exits when rotating)
    CURL_CFFI_DELAY         default DOWNLOAD_DELAY (randomized 0.5x-1.5x)
    CURL_CFFI_BLOCK_STATUSES             default [403, 406, 429]
    CURL_CFFI_MAX_CONSECUTIVE_BLOCKS     default 10, then close spider ("curl_cffi_blocked")
    CURL_CFFI_BLOCK_MARKERS              if set, a block status only counts as a block when the body
                                         contains one of these strings (e.g. the WAF challenge page);
                                         other 403s are ordinary responses for the spider

Proxy rotation with browser warmup (for JS-challenge WAFs such as Bunny Shield):
    CURL_CFFI_ROTATE_PROXIES      True -> every request picks an exit from the shared proxy pool
    CURL_CFFI_INCLUDE_DIRECT      also use the machine's own IP as an exit (default False)
    CURL_CFFI_DIRECT_SLOTS        parallel requests allowed on the direct exit (default 1)
    CURL_CFFI_USE_POOL            take exits from the shared proxy pool (default True); False +
                                  INCLUDE_DIRECT -> direct-only, still with pacing/warmup/block stop
    CURL_CFFI_WARMUP_ON_DEMAND    only open Chrome for an exit after it got challenged (default False)
    CURL_CFFI_PER_EXIT_DELAY      seconds between requests on the same exit (default CURL_CFFI_DELAY)
    CURL_CFFI_WARMUP_URL          page to open in real Chrome per exit to pass the challenge
    CURL_CFFI_WARMUP_SELECTOR     CSS selector that proves the real page loaded
    CURL_CFFI_WARMUP_HEADLESS     default False (headless Chrome fails Bunny Shield)
    CURL_CFFI_WARMUP_COOKIE_PREFIXES  challenge cookies kept per exit (default ["bunny_shield", "bunnyshield"])
    CURL_CFFI_WARMUP_TTL          seconds a warmed session is trusted before a proactive re-warm
                                  (Bunny Shield re-challenges ~60s after passing; default 6h)
    CURL_CFFI_WARMUP_PARALLEL     Chrome windows allowed at once (default 1)
    CURL_CFFI_EXIT_COOLDOWN       seconds an exit rests after a block (default 300)
    CURL_CFFI_MAX_ATTEMPTS        exits tried per request (default 3)
    CURL_CFFI_POW_SOLVE           solve Bunny Shield's proof-of-work in Python when challenged
                                  (no Chrome; ~0.5s). Chrome warmup stays as fallback if it fails.
Challenge cookies are kept per exit and never enter Scrapy's shared cookie jar.

Fingerprint-defining headers (User-Agent, sec-ch-ua*, Accept-Encoding) are dropped from the
Scrapy request so they always match the impersonated browser (or the warmed-up Chrome's UA).
Without rotation, ``meta['proxy']`` is honoured.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from http.cookies import SimpleCookie

from curl_cffi import requests as cffi_requests
from scrapy.http import HtmlResponse
from scrapy.utils.defer import maybe_deferred_to_future
from twisted.internet.threads import deferToThread

from shared.proxy import Proxy, bunny_pow, get_shared_pool
from shared.proxy.browser_warmup import WarmSession, WarmSessionStore, warm_up

logger = logging.getLogger(__name__)

FINGERPRINT_HEADERS = {
    "user-agent",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "accept-encoding",
    "connection",
    "host",
    "content-length",
}
DROP_RESPONSE_HEADERS = {"content-encoding", "content-length", "transfer-encoding"}
DIRECT = "direct"


def _header_items(response):
    headers = response.headers
    return headers.multi_items() if hasattr(headers, "multi_items") else headers.items()


class _Exit:
    def __init__(self, proxy: Proxy | None):
        self.proxy = proxy
        self.label = proxy.label if proxy else DIRECT
        self.next_time = 0.0
        self.busy = False
        self.cooldown_until = 0.0


class ExitRotator:
    """Hands out exits (proxies, optionally the direct IP) with per-exit pacing and cooldown."""

    def __init__(self, proxies, include_direct=False, per_exit_delay=0.0, clock=time.monotonic, direct_slots=1):
        self.exits = [_Exit(p) for p in proxies]
        if include_direct:
            # Several slots share the "direct" label, so they share one challenge session.
            self.exits.extend(_Exit(None) for _ in range(max(1, direct_slots)))
        self.per_exit_delay = per_exit_delay
        self.clock = clock
        self._cond = threading.Condition()

    def __len__(self):
        return len(self.exits)

    def acquire(self, timeout: float = 900.0) -> _Exit | None:
        deadline = self.clock() + timeout
        with self._cond:
            while True:
                now = self.clock()
                free = [e for e in self.exits if not e.busy and e.cooldown_until <= now]
                if free:
                    best = min(free, key=lambda e: e.next_time)
                    if best.next_time <= now:
                        best.busy = True
                        return best
                    wait = best.next_time - now
                else:
                    resting = [e.cooldown_until for e in self.exits if not e.busy and e.cooldown_until > now]
                    wait = (min(resting) - now) if resting else 1.0
                if now >= deadline:
                    return None
                self._cond.wait(max(0.01, min(wait, deadline - now, 5.0)))

    def release(self, exit_: _Exit, cooldown: float = 0.0):
        with self._cond:
            exit_.busy = False
            now = self.clock()
            exit_.next_time = now + self.per_exit_delay * random.uniform(0.6, 1.4)
            if cooldown:
                exit_.cooldown_until = now + cooldown
            self._cond.notify_all()


class CurlCffiDownloadMiddleware:
    def __init__(
        self,
        crawler=None,
        impersonate: str = "chrome",
        timeout: float = 45.0,
        concurrency: int = 1,
        delay: float = 0.0,
        block_statuses=(403, 406, 429),
        max_consecutive_blocks: int = 10,
        rotator: ExitRotator | None = None,
        store: WarmSessionStore | None = None,
        warmup_url: str | None = None,
        warmup_selector: str = "body",
        warmup_headless: bool = False,
        warmup_cookie_prefixes=("bunny_shield", "bunnyshield"),
        exit_cooldown: float = 300.0,
        max_attempts: int = 3,
        warmup_parallel: int = 1,
        warmup_on_demand: bool = False,
        block_markers=(),
        pow_solve: bool = False,
    ):
        self.crawler = crawler
        self.impersonate = impersonate
        self.timeout = timeout
        self.request_func = cffi_requests.request
        self.delay = max(0.0, delay)
        self.block_statuses = {int(x) for x in block_statuses}
        self.max_consecutive_blocks = max_consecutive_blocks
        self.consecutive_blocks = 0
        self.closing = False
        self.sleep = time.sleep
        self._slots = threading.Semaphore(max(1, concurrency))
        self._pace_lock = threading.Lock()
        self._next_start = 0.0
        self.rotator = rotator
        self.store = store
        self.warmup_url = warmup_url
        self.warmup_selector = warmup_selector
        self.warmup_headless = warmup_headless
        self.warmup_cookie_prefixes = tuple(warmup_cookie_prefixes)
        self.exit_cooldown = exit_cooldown
        self.max_attempts = max(1, max_attempts)
        self.warm_func = warm_up
        self._warm_slots = threading.Semaphore(max(1, warmup_parallel))
        self._warm_failures: dict[str, int] = {}
        self.warmup_on_demand = warmup_on_demand
        self._needs_warm: set[str] = set()
        self.block_markers = tuple(m.encode() if isinstance(m, str) else m for m in block_markers)
        self.pow_solve = pow_solve
        self.pow_solver = bunny_pow.solve
        self.pow_fail_cooldown = 600.0
        self._pow_failures: dict[str, int] = {}

    @classmethod
    def from_crawler(cls, crawler):
        s = crawler.settings
        delay = s.getfloat("CURL_CFFI_DELAY", s.getfloat("DOWNLOAD_DELAY", 0.0))
        rotator = store = None
        if s.getbool("CURL_CFFI_ROTATE_PROXIES", False):
            rotator = ExitRotator(
                list(get_shared_pool().proxies) if s.getbool("CURL_CFFI_USE_POOL", True) else [],
                include_direct=s.getbool("CURL_CFFI_INCLUDE_DIRECT", False),
                per_exit_delay=s.getfloat("CURL_CFFI_PER_EXIT_DELAY", delay),
                direct_slots=s.getint("CURL_CFFI_DIRECT_SLOTS", 1),
            )
            if not len(rotator):
                logger.warning("CURL_CFFI_ROTATE_PROXIES on but no exits; sending directly")
                rotator = None
            else:
                logger.info("curl_cffi rotating over %d exits", len(rotator))
                if s.get("CURL_CFFI_WARMUP_URL") or s.getbool("CURL_CFFI_POW_SOLVE", False):
                    store = WarmSessionStore(
                        getattr(crawler.spidercls, "name", "default"),
                        ttl_s=s.getfloat("CURL_CFFI_WARMUP_TTL", 6 * 3600),
                    )
        return cls(
            crawler=crawler,
            impersonate=s.get("CURL_CFFI_IMPERSONATE", "chrome"),
            timeout=s.getfloat("CURL_CFFI_TIMEOUT", 45.0),
            concurrency=s.getint(
                "CURL_CFFI_CONCURRENCY",
                len(rotator) if rotator else s.getint("CONCURRENT_REQUESTS_PER_DOMAIN", 1),
            ),
            delay=0.0 if rotator else delay,
            block_statuses=s.getlist("CURL_CFFI_BLOCK_STATUSES", [403, 406, 429]),
            max_consecutive_blocks=s.getint("CURL_CFFI_MAX_CONSECUTIVE_BLOCKS", 10),
            rotator=rotator,
            store=store,
            warmup_url=s.get("CURL_CFFI_WARMUP_URL"),
            warmup_selector=s.get("CURL_CFFI_WARMUP_SELECTOR", "body"),
            warmup_headless=s.getbool("CURL_CFFI_WARMUP_HEADLESS", False),
            warmup_cookie_prefixes=s.getlist("CURL_CFFI_WARMUP_COOKIE_PREFIXES", ["bunny_shield", "bunnyshield"]),
            exit_cooldown=s.getfloat("CURL_CFFI_EXIT_COOLDOWN", 300.0),
            max_attempts=s.getint("CURL_CFFI_MAX_ATTEMPTS", 3),
            warmup_parallel=s.getint("CURL_CFFI_WARMUP_PARALLEL", 1),
            warmup_on_demand=s.getbool("CURL_CFFI_WARMUP_ON_DEMAND", False),
            block_markers=s.getlist("CURL_CFFI_BLOCK_MARKERS", []),
            pow_solve=s.getbool("CURL_CFFI_POW_SOLVE", False),
        )

    @staticmethod
    def wants(request) -> bool:
        return bool(request.meta.get("curl_cffi")) and not request.meta.get("playwright")

    async def process_request(self, request, spider=None):
        if not self.wants(request):
            return None
        return await maybe_deferred_to_future(deferToThread(self._download, request))

    def build_headers(self, request) -> dict[str, str]:
        headers = {}
        for name, values in request.headers.items():
            key = name.decode("latin-1")
            if key.lower() in FINGERPRINT_HEADERS or not values:
                continue
            headers[key] = b"; ".join(values).decode("latin-1") if key.lower() == "cookie" else values[-1].decode("latin-1")
        return headers

    def _wait_turn(self):
        if not self.delay:
            return
        with self._pace_lock:
            now = time.monotonic()
            start = max(now, self._next_start)
            self._next_start = start + self.delay * random.uniform(0.5, 1.5)
        if start > now:
            self.sleep(start - now)

    def _download(self, request):
        with self._slots:
            if self.rotator is not None:
                return self._download_rotating(request)
            self._wait_turn()
            response = self._fetch(request)
        self._track_block(response.status_code, self.is_block(response))
        return self.to_scrapy_response(request, response)

    # ------------------------------------------------------------- rotation
    def _session_for(self, exit_: _Exit) -> WarmSession | None:
        if self.store is None:
            return None
        session = self.store.get(exit_.label)
        if session is not None:
            return session
        if self.warmup_on_demand and exit_.label not in self._needs_warm:
            return None
        with self._warm_slots:  # bounded number of Chrome windows; exit is busy so no double warmup
            session = self.store.get(exit_.label)
            if session is None:
                self._stat("curl_cffi/warmup")
                session = self.warm_func(
                    exit_.proxy, self.warmup_url, self.warmup_selector, headless=self.warmup_headless
                )
                if session is not None:
                    self.store.put(exit_.label, session)
                else:
                    self._stat("curl_cffi/warmup_failed")
        return session

    def _is_challenge_cookie(self, name: str) -> bool:
        return bool(self.warmup_cookie_prefixes) and name.startswith(self.warmup_cookie_prefixes)

    def _apply_session(self, headers: dict, session: WarmSession | None) -> dict:
        if session is None:
            return headers
        cookie_key = next((k for k in headers if k.lower() == "cookie"), None)
        jar = SimpleCookie()
        if cookie_key:
            jar.load(headers.pop(cookie_key) or "")
        cookies = {k: m.value for k, m in jar.items() if not self._is_challenge_cookie(k)}
        for name, value in session.cookies.items():
            if self._is_challenge_cookie(name) or name not in cookies:
                cookies[name] = value
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        if session.user_agent:  # PoW sessions keep curl_cffi's own impersonated UA
            headers["User-Agent"] = session.user_agent
        return headers

    def _download_rotating(self, request):
        response = None
        for attempt in range(1, self.max_attempts + 1):
            exit_ = self.rotator.acquire()
            if exit_ is None:
                raise IOError("curl_cffi: no exit available (all cooling down)")
            cooldown = 0.0
            try:
                session = self._session_for(exit_)
                warm_expected = not self.warmup_on_demand or exit_.label in self._needs_warm
                if self.store is not None and session is None and warm_expected:
                    # Repeated warmup failures: back off exponentially (30s, 60s, ... max 1h)
                    # so a dead exit stops tying up Chrome slots.
                    fails = self._warm_failures.get(exit_.label, 0) + 1
                    self._warm_failures[exit_.label] = fails
                    cooldown = min(self.exit_cooldown * 2 ** (fails - 1), 3600.0)
                    continue
                if session is not None:
                    self._warm_failures.pop(exit_.label, None)
                    self._needs_warm.discard(exit_.label)
                headers = self._apply_session(self.build_headers(request), session)
                try:
                    response = self._fetch(request, proxy=exit_.proxy, headers=headers)
                except Exception:
                    self._stat("curl_cffi/transport_error")
                    cooldown = self.exit_cooldown
                    if attempt == self.max_attempts:
                        raise
                    continue
                self._stat(f"curl_cffi/exit/{exit_.label}/{response.status_code}")
                blocked = self.is_block(response)
                if blocked and self.pow_solve:
                    if self._solve_pow(exit_, request, response, headers):
                        self._pow_failures.pop(exit_.label, None)
                        self._track_block(response.status_code, False)
                        continue  # exit now holds a fresh challenge cookie; retry without resting
                    # This IP can't pass the challenge: bench it (10min, 20min, ... 1h), no Chrome.
                    fails = self._pow_failures.get(exit_.label, 0) + 1
                    self._pow_failures[exit_.label] = fails
                    cooldown = min(self.pow_fail_cooldown * 2 ** (fails - 1), 3600.0)
                    if self.store is not None:
                        self.store.invalidate(exit_.label)
                    self._stat("curl_cffi/pow_benched")
                    logger.info("Exit %s benched for %ds after failed PoW", exit_.label, cooldown)
                    continue
                self._track_block(response.status_code, blocked)
                if blocked:
                    # Challenge cookie expired or IP flagged: re-warm next time, rest this exit.
                    if self.store is not None:
                        self.store.invalidate(exit_.label)
                        self._needs_warm.add(exit_.label)
                    cooldown = self.exit_cooldown
                    logger.info("Exit %s blocked (%s) on %s", exit_.label, response.status_code, request.url)
                    continue
                self._keep_challenge_cookies(exit_, response)
                return self.to_scrapy_response(request, response, drop_cookie=self._is_challenge_cookie)
            finally:
                self.rotator.release(exit_, cooldown=cooldown)
        if response is None:
            raise IOError(f"curl_cffi: all attempts failed for {request.url}")
        return self.to_scrapy_response(request, response, drop_cookie=self._is_challenge_cookie)

    def _challenge_cookies(self, response) -> dict[str, str]:
        found = {}
        for key, value in _header_items(response):
            if key.lower() != "set-cookie":
                continue
            name, _, rest = value.partition("=")
            name = name.strip()
            if self._is_challenge_cookie(name):
                found[name] = rest.split(";", 1)[0]
        return found

    def _solve_pow(self, exit_: _Exit, request, response, headers: dict) -> bool:
        """Answer a Bunny Shield PoW challenge for this exit; store the resulting cookies."""
        pow_value = bunny_pow.extract_pow(response.content)
        if not pow_value or self.store is None:
            return False
        self._stat("curl_cffi/pow")
        started = time.monotonic()
        nonce = self.pow_solver(pow_value)
        if nonce is None:
            self._stat("curl_cffi/pow_failed")
            return False
        cookies = dict(getattr(self.store.get(exit_.label), "cookies", None) or {})
        cookies.update(self._challenge_cookies(response))
        cookies = {k: v for k, v in cookies.items() if v}
        verify_headers = {k: v for k, v in headers.items() if k.lower() not in ("cookie", "user-agent")}
        verify_headers.update({
            "Content-Type": "application/json",
            "BunnyShield-Challenge-Response": bunny_pow.response_header(pow_value, nonce),
            "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()),
        })
        try:
            verify = self.request_func(
                "POST",
                bunny_pow.verify_url(str(response.url) or request.url),
                headers=verify_headers,
                impersonate=request.meta.get("curl_cffi_impersonate", self.impersonate),
                proxies={"http": exit_.proxy.url, "https": exit_.proxy.url} if exit_.proxy else None,
                timeout=self.timeout,
                allow_redirects=False,
            )
        except Exception:
            self._stat("curl_cffi/pow_failed")
            return False
        cookies.update(self._challenge_cookies(verify))
        cookies = {k: v for k, v in cookies.items() if v}
        if verify.status_code >= 400 or "bunny_shield" not in cookies:
            self._stat("curl_cffi/pow_failed")
            logger.info("PoW verify failed for %s (%s)", exit_.label, verify.status_code)
            return False
        self.store.put(exit_.label, WarmSession(cookies=cookies, user_agent=""))
        self._needs_warm.discard(exit_.label)
        self._stat("curl_cffi/pow_ok")
        logger.info("PoW solved for %s in %.2fs", exit_.label, time.monotonic() - started)
        return True

    def _keep_challenge_cookies(self, exit_: _Exit, response):
        if self.store is None:
            return
        fresh = {}
        for key, value in _header_items(response):
            if key.lower() != "set-cookie":
                continue
            name, _, rest = value.partition("=")
            name = name.strip()
            if self._is_challenge_cookie(name):
                fresh[name] = rest.split(";", 1)[0]
        self.store.update_cookies(exit_.label, fresh)

    # --------------------------------------------------------------- common
    def is_block(self, response) -> bool:
        if response.status_code not in self.block_statuses:
            return False
        if not self.block_markers:
            return True
        body = response.content or b""
        return any(marker in body for marker in self.block_markers)

    def _track_block(self, status: int, blocked: bool | None = None):
        if blocked is None:
            blocked = status in self.block_statuses
        if not blocked:
            self.consecutive_blocks = 0
            return
        self.consecutive_blocks += 1
        self._stat("curl_cffi/blocked")
        if self.closing or self.consecutive_blocks < self.max_consecutive_blocks:
            return
        self.closing = True
        logger.error("%d consecutive blocked responses; closing spider", self.consecutive_blocks)
        engine = getattr(self.crawler, "engine", None)
        if engine is not None:
            from twisted.internet import reactor
            reactor.callFromThread(engine.close_spider, engine.spider, "curl_cffi_blocked")

    def _fetch(self, request, proxy: Proxy | None = None, headers: dict | None = None):
        if proxy is not None:
            proxy_url = proxy.url
        else:
            proxy_url = None if self.rotator else request.meta.get("proxy")
        response = self.request_func(
            request.method,
            request.url,
            headers=headers if headers is not None else self.build_headers(request),
            data=request.body or None,
            impersonate=request.meta.get("curl_cffi_impersonate", self.impersonate),
            proxies={"http": proxy_url, "https": proxy_url} if proxy_url else None,
            timeout=request.meta.get("curl_cffi_timeout", self.timeout),
            allow_redirects=True,
        )
        self._stat("curl_cffi/request")
        self._stat(f"curl_cffi/status/{response.status_code}")
        return response

    @staticmethod
    def to_scrapy_response(request, response, drop_cookie=None):
        headers: dict[str, list[str]] = {}
        for key, value in _header_items(response):
            if key.lower() in DROP_RESPONSE_HEADERS:
                continue
            if drop_cookie and key.lower() == "set-cookie" and drop_cookie(value.split("=", 1)[0].strip()):
                continue
            headers.setdefault(key, []).append(value)
        return HtmlResponse(
            url=str(response.url),
            status=response.status_code,
            headers=headers,
            body=response.content,
            request=request,
            encoding=response.encoding or "utf-8",
        )

    def _stat(self, key: str):
        stats = getattr(self.crawler, "stats", None)
        if stats is not None:
            stats.inc_value(key)
