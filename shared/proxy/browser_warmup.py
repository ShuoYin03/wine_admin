"""Pass a site's JS bot challenge (e.g. Bunny Shield) once per proxy with a real Chrome window,
then hand the resulting cookies + User-Agent to a fast HTTP client (curl_cffi).

Headless Chrome is detected by Bunny Shield, so the default is a visible window.
Sessions are cached on disk per site so restarts don't need a new warmup.
Credentials never appear in the cache or logs (keyed by ``Proxy.label``).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from shared.proxy.proxy_pool import DEFAULT_CACHE_PATH, Proxy

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


@dataclass
class WarmSession:
    cookies: dict[str, str]
    user_agent: str
    created: float = field(default_factory=time.time)


def find_chrome() -> str | None:
    configured = os.getenv("PROXY_WARMUP_CHROME_PATH")
    if configured:
        return configured
    return next((p for p in DEFAULT_CHROME_PATHS if os.path.exists(p)), None)


def warm_up(
    proxy: Proxy | None,
    url: str,
    ready_selector: str,
    timeout_s: float = 60.0,
    headless: bool = False,
) -> WarmSession | None:
    """Open ``url`` through ``proxy`` in Chrome (separate process), wait for ``ready_selector``.

    Runs in a child process because Scrapy's asyncio reactor installs the Windows selector
    event loop, under which Playwright cannot spawn its driver. Credentials go via stdin only.
    """
    label = proxy.label if proxy else "direct"
    job = {
        "proxy": proxy.url if proxy else None,
        "url": url,
        "selector": ready_selector,
        "timeout_s": timeout_s,
        "headless": headless,
    }
    try:
        done = subprocess.run(
            [sys.executable, "-m", "shared.proxy.browser_warmup"],
            input=json.dumps(job),
            capture_output=True,
            text=True,
            timeout=timeout_s * 2 + 60,
            cwd=str(PROJECT_ROOT),
        )
        lines = [l for l in done.stdout.splitlines() if l.startswith("{")]
        data = json.loads(lines[-1]) if lines else None
    except (subprocess.TimeoutExpired, ValueError) as exc:
        logger.warning("Warmup failed for %s: %s", label, type(exc).__name__)
        return None
    if not data or not data.get("ok"):
        logger.warning("Warmup failed for %s: %s", label, (data or {}).get("error", "no output"))
        return None
    logger.info("Warmup OK for %s (%d cookies)", label, len(data["cookies"]))
    return WarmSession(cookies=data["cookies"], user_agent=data["user_agent"])


def _warm_up_in_process(
    proxy: Proxy | None,
    url: str,
    ready_selector: str,
    timeout_s: float = 60.0,
    headless: bool = False,
) -> WarmSession | None:
    from playwright.sync_api import sync_playwright

    label = proxy.label if proxy else "direct"
    launch = {
        "headless": headless,
        "args": ["--disable-blink-features=AutomationControlled"],
    }
    chrome = find_chrome()
    if chrome:
        launch["executable_path"] = chrome
    if proxy:
        launch["proxy"] = proxy.playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(**launch)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto(url, timeout=int(timeout_s * 1000), wait_until="domcontentloaded")
            page.wait_for_selector(ready_selector, state="attached", timeout=int(timeout_s * 1000))
            cookies = {c["name"]: c["value"] for c in context.cookies()}
            user_agent = page.evaluate("navigator.userAgent")
            return WarmSession(cookies=cookies, user_agent=user_agent)
        except Exception as exc:
            raise RuntimeError(f"{type(exc).__name__} for {label}") from None
        finally:
            browser.close()


class WarmSessionStore:
    """Thread-safe per-proxy sessions, persisted to JSON."""

    def __init__(self, site: str, ttl_s: float = 6 * 3600, path: Path | None = None):
        self.path = path or DEFAULT_CACHE_PATH.parent / f"warmup_{site}.json"
        self.ttl_s = ttl_s
        self._lock = threading.Lock()
        self._sessions: dict[str, WarmSession] = {}
        self._load()

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self._sessions = {k: WarmSession(**v) for k, v in raw.items()}
        except (OSError, ValueError, TypeError):
            self._sessions = {}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({k: asdict(v) for k, v in self._sessions.items()}), encoding="utf-8"
        )

    def get(self, label: str) -> WarmSession | None:
        with self._lock:
            session = self._sessions.get(label)
            if session and time.time() - session.created > self.ttl_s:
                return None
            return session

    def put(self, label: str, session: WarmSession):
        with self._lock:
            self._sessions[label] = session
            self._save()

    def update_cookies(self, label: str, cookies: dict[str, str]):
        with self._lock:
            session = self._sessions.get(label)
            if session and cookies:
                for name, value in cookies.items():
                    if value:
                        session.cookies[name] = value
                    else:  # server cleared it
                        session.cookies.pop(name, None)
                self._save()

    def invalidate(self, label: str):
        with self._lock:
            if self._sessions.pop(label, None) is not None:
                self._save()


def _main():
    if sys.platform == "win32":
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    from shared.proxy.proxy_pool import parse_proxy_entry

    job = json.loads(sys.stdin.read())
    proxy = parse_proxy_entry(job["proxy"]) if job.get("proxy") else None
    try:
        session = _warm_up_in_process(
            proxy, job["url"], job["selector"], job.get("timeout_s", 60.0), job.get("headless", False)
        )
        print(json.dumps({"ok": True, "cookies": session.cookies, "user_agent": session.user_agent}))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)[:200]}))


if __name__ == "__main__":
    _main()
