from datetime import datetime
import os
import re
import scrapy
from urllib.parse import unquote, urlparse
from shared.database.auctions_client import AuctionsClient
from wine_spider.items import AuctionItem, LotItem
from wine_spider.spiders.base_auction_spider import BaseAuctionSpider
from wine_spider.helpers import (
    remove_commas,
    wineauctioneer_parse_date,
    match_lot_info,
    expand_to_lot_items,
    build_lot_external_id,
)
from wine_spider.helpers.wineauctioneer.login import get_chrome_executable_path
from wine_spider.helpers.wineauctioneer.size_parser import parse_size

BASE_URL = "https://wineauctioneer.com"
PAST_AUCTIONS_URL = f"{BASE_URL}/wine-auctions"


def navigation_headers(referer: str | None = None) -> dict[str, str]:
    headers = {
        "accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
            "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"
        ),
        "accept-language": "en,zh-CN;q=0.9,zh;q=0.8,it;q=0.7,en-GB;q=0.6,en-US;q=0.5",
        "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest": "document",
        "sec-fetch-mode": "navigate",
        "sec-fetch-site": "same-origin",
        "sec-fetch-user": "?1",
        "upgrade-insecure-requests": "1",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
        ),
    }
    if referer:
        headers["referer"] = referer.split("#", 1)[0]
    return headers


CURRENCY_SYMBOLS = {"£": "GBP", "€": "EUR", "$": "USD"}
NON_VINTAGE_VALUES = {"non-vintage", "non vintage", "nv"}


def parse_hammer_price(response) -> tuple[str | None, float | None]:
    """Hammer price lives in ``div.bid__stat--text > span`` (only visible when logged in)."""
    texts = response.css(
        ".bid__current .bid__stat--text span::text, .bid__current .bid__stat--text::text"
    ).getall()
    for text in texts:
        match = re.search(r"([£€$])\s*([\d,]+(?:\.\d+)?)", text)
        if match:
            return CURRENCY_SYMBOLS[match.group(1)], float(remove_commas(match.group(2)))
    return None, None


# "Solera 1916" and "Est. 1880" are founding years, not vintages
_TITLE_VINTAGE_RE = re.compile(
    r"(?<![0-9A-Za-z])(?<!solera )(?<!Solera )(?<!SOLERA )(?<!est\. )(?<!Est\. )(1[789]\d{2}|20\d{2})(?![0-9A-Za-z])"
)


def vintage_from_title(title: str | None) -> str | None:
    """Older lot pages have no Vintage field; "Louis Latour 1991 Montrachet" names it."""
    match = _TITLE_VINTAGE_RE.search(re.sub(r"\s+", " ", title or ""))
    return match.group(1) if match else None


def producer_from_title(title: str | None) -> str | None:
    """Older titles put the producer before the vintage: "Mascarello Monprivato 1991 Barolo"."""
    title = re.sub(r"\s+", " ", title or "")
    match = _TITLE_VINTAGE_RE.search(title)
    if not match:
        return None
    producer = title[:match.start()].strip(" ,-/")
    return producer or None


def normalize_vintage(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    return "NV" if value.lower() in NON_VINTAGE_VALUES else value


def env_truthy(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def playwright_launch_options() -> dict:
    options = {
        "headless": env_truthy("WINEAUCTIONEER_BROWSER_HEADLESS", True),
    }
    chrome_path = get_chrome_executable_path()
    if chrome_path:
        options["executable_path"] = chrome_path
    return options


def normalize_auction_id_for_url_filter(value: str | None) -> str | None:
    if not value:
        return None
    normalized = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return normalized or None


def auction_id_from_listing_link(link: str) -> str | None:
    path = unquote(urlparse(link).path)
    match = re.search(r"/wine-auctions/([^/]+)/lots/?$", path, flags=re.IGNORECASE)
    if not match:
        return None
    return normalize_auction_id_for_url_filter(match.group(1))


class WineAuctioneerSpider(BaseAuctionSpider):
    name = "wineauctioneer_spider"
    allowed_domains = [
        "wineauctioneer.com",
        "www.wineauctioneer.com"
    ]

    custom_settings = BaseAuctionSpider.build_custom_settings(
        "wineauctioneer.log",
        extra={
            "WINEAUCTIONEER_STATE_PATH": "wine_spider/login_state/wineauctioneer_cookies.json",
            "WINEAUCTIONEER_STATE_EXPIRE_DAYS": 107,
            "WINEAUCTIONEER_LOGIN_SCRIPT": "wine_spider/helpers/wineauctioneer/login.py",
            "PLAYWRIGHT_CONTEXTS": {
                "wineauctioneer": {
                    "storage_state": "wine_spider/login_state/wineauctioneer_cookies.json"
                }
            },
            "PLAYWRIGHT_LAUNCH_OPTIONS": playwright_launch_options(),
            "DOWNLOADER_MIDDLEWARES": {
                "wine_spider.middlewares.request_timing_middleware.RequestTimingMiddleware": 100,
                "wine_spider.middlewares.playwright_resource_blocker_middleware.PlaywrightResourceBlockerMiddleware": 200,
                "wine_spider.middlewares.wineauctioneer_login_middleware.WineauctioneerLoginMiddleware": 100,
                "wine_spider.middlewares.proxy_middleware.ProxyPoolMiddleware": 350,
                # Direct fetch with a real Chrome TLS fingerprint (Bunny Shield blocks Twisted's TLS).
                "wine_spider.middlewares.curl_cffi_middleware.CurlCffiDownloadMiddleware": 950,
            },
            # Shared proxy pool + slow, human-like pacing (406 blocks came from ~1000 req/min).
            "PROXY_POOL_ENABLED": env_truthy("WINEAUCTIONEER_USE_PROXY", False),
            "PROXY_POOL_BLOCK_STATUSES": [403, 406, 429],
            "PROXY_POOL_MAX_CONSECUTIVE_BLOCKS": 30,
            "CONCURRENT_REQUESTS": 16,
            "CONCURRENT_REQUESTS_PER_DOMAIN": 16,
            "DOWNLOAD_DELAY": 0,
            "RANDOMIZE_DOWNLOAD_DELAY": True,
            "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
            "AUTOTHROTTLE_MAX_DELAY": 30,
            # curl_cffi answers requests itself, so pacing lives in its own settings.
            # Bunny Shield challenges are answered in Python (PoW); Chrome warmup is only the fallback.
            "CURL_CFFI_ROTATE_PROXIES": env_truthy("WINEAUCTIONEER_ROTATE_PROXIES", True),
            # Default: own IP only (Webshare plan has no bandwidth left). WINEAUCTIONEER_USE_PROXY_POOL=1
            # adds the Webshare exits back (each warmed in Chrome, ~10GB for a full crawl).
            "CURL_CFFI_USE_POOL": env_truthy("WINEAUCTIONEER_USE_PROXY_POOL", False),
            "CURL_CFFI_INCLUDE_DIRECT": env_truthy("WINEAUCTIONEER_INCLUDE_DIRECT", True),
            "CURL_CFFI_DIRECT_SLOTS": int(os.getenv("WINEAUCTIONEER_DIRECT_SLOTS", "12")),
            "CURL_CFFI_WARMUP_ON_DEMAND": env_truthy("WINEAUCTIONEER_WARMUP_ON_DEMAND", True),
            "CURL_CFFI_PER_EXIT_DELAY": float(os.getenv("WINEAUCTIONEER_PER_EXIT_DELAY", "0.2")),
            # PoW sessions are kept until the site challenges again (then re-solved in ~0.5s)
            "CURL_CFFI_POW_SOLVE": env_truthy("WINEAUCTIONEER_POW_SOLVE", True),
            "CURL_CFFI_WARMUP_TTL": 3600,
            "CURL_CFFI_WARMUP_PARALLEL": 3,
            "CURL_CFFI_DELAY": 0.2,
            "CURL_CFFI_WARMUP_URL": PAST_AUCTIONS_URL,
            "CURL_CFFI_WARMUP_SELECTOR": "a.btn[href*='/wine-auctions/']",
            "CURL_CFFI_EXIT_COOLDOWN": float(os.getenv("WINEAUCTIONEER_EXIT_COOLDOWN", "1")),
            "CURL_CFFI_MAX_CONSECUTIVE_BLOCKS": 5,
            "CURL_CFFI_MAX_ATTEMPTS": 5,
            # Only Bunny's challenge page is a block; e.g. lots?page=16 past the end is a real 403.
            "CURL_CFFI_BLOCK_MARKERS": ["Establishing a secure connection", "/.bunny-shield/"],
        },
    )

    start_urls = [
        PAST_AUCTIONS_URL
    ]

    def start_requests(self):
        # Re-fetch specific lots ("auction_id<TAB>lot_url" per line), e.g. lots no longer on a listing.
        lot_file = os.getenv("WINEAUCTIONEER_LOT_URLS_FILE")
        if lot_file:
            with open(lot_file, encoding="utf-8") as fh:
                for line in fh:
                    auction_id, _, url = line.strip().partition("\t")
                    if url:
                        yield scrapy.Request(
                            url,
                            self.parse_lot,
                            headers=navigation_headers(BASE_URL),
                            meta={"auction_id": auction_id, **self.browser_meta(referer=BASE_URL)},
                            dont_filter=True,
                        )
            return
        for url in self.start_urls:
            yield scrapy.Request(
                url,
                headers=navigation_headers(BASE_URL),
                meta=self.browser_meta(referer=BASE_URL),
            )

    def __init__(self, *args, **kwargs):
        # Resume support: lot URLs already stored (one per line) are not fetched again.
        self.skip_lot_urls = set()
        skip_file = os.getenv("WINEAUCTIONEER_SKIP_LOT_URLS_FILE")
        if skip_file and os.path.exists(skip_file):
            with open(skip_file, encoding="utf-8") as fh:
                self.skip_lot_urls = {line.strip() for line in fh if line.strip()}
        super().__init__(*args, **kwargs)
        self.auction_client = AuctionsClient()
        self.use_browser = env_truthy("WINEAUCTIONEER_USE_BROWSER", False)
        self.backfill_auction_ids = {
            auction_id.strip()
            for auction_id in os.getenv("BACKFILL_AUCTION_IDS", "").split(",")
            if auction_id.strip()
        }
        self.normalized_backfill_auction_ids = {
            normalized_id
            for normalized_id in (
                normalize_auction_id_for_url_filter(auction_id)
                for auction_id in self.backfill_auction_ids
            )
            if normalized_id
        }

    def browser_meta(self, referer: str | None = None):
        if not self.use_browser:
            return {"curl_cffi": True}
        meta = {
            "playwright": True,
            "playwright_context": "wineauctioneer",
        }
        if referer:
            meta["playwright_page_goto_kwargs"] = {
                "referer": referer.split("#", 1)[0],
                "wait_until": "domcontentloaded",
            }
        return meta

    def parse(self, response):
        auction_links = response.css("a.btn[href*='/wine-auctions/'][href$='/lots']::attr(href)").getall()
        auction_links = set(auction_links)
        listing_url = response.url.split("#", 1)[0]
        
        for link in auction_links:
            if self.normalized_backfill_auction_ids:
                link_auction_id = auction_id_from_listing_link(link)
                if link_auction_id not in self.normalized_backfill_auction_ids:
                    self.logger.debug(
                        "Auction link %s is not in BACKFILL_AUCTION_IDS. Skipping request...",
                        link,
                    )
                    continue
            yield response.follow(
                link,
                self.parse_auction,
                headers=navigation_headers(listing_url),
                meta=self.browser_meta(referer=listing_url),
            )

        pagination_links = response.css("a[href*='page=']::attr(href)").getall()
        current_url = response.url.split("#", 1)[0]
        for link in set(pagination_links):
            if "0%2C0%2C0%2C0%2C0" in link or "0,0,0,0,0" in link:
                continue
            next_url = response.urljoin(link).split("#", 1)[0]
            if next_url == current_url:
                continue
            yield response.follow(
                link,
                self.parse,
                headers=navigation_headers(listing_url),
                meta=self.browser_meta(referer=listing_url),
            )
    
    def parse_auction(self, response):
        auction_item = AuctionItem()
        auction_item["external_id"] = response.css("h1.page-title::text").get().strip().replace(" ", "-").lower()
        if self.backfill_auction_ids and auction_item["external_id"] not in self.backfill_auction_ids:
            self.logger.debug(
                "Auction %s is not in BACKFILL_AUCTION_IDS. Skipping...",
                auction_item["external_id"],
            )
            return
        if self.check_auction_exists(auction_item["external_id"], self.auction_client):
            return

        auction_item["auction_title"] = response.css("h1.page-title::text").get().strip()
        auction_item["auction_house"] = "Wineauctioneer"
        auction_item["city"] = None
        auction_item["continent"] = None
        start_date = response.css("div.auction-info.field-hstack div:first-child div::text").get().strip()
        end_date = response.css("div.auction-info.field-hstack div:nth-child(2) div:last-child::text").get().strip()
        auction_item["start_date"] = datetime.strptime(start_date, "%d %B %Y").strftime("%Y-%m-%d")
        auction_item["end_date"] = datetime.strptime(end_date, "%d %B %Y").strftime("%Y-%m-%d")
        auction_item["year"] = auction_item["start_date"][:4]
        auction_item["quarter"] = (int(auction_item['start_date'][5:7]) - 1) // 3 + 1
        auction_item["auction_type"] = response.css("div.auction-status.auction-status-closed::text").get().strip()
        auction_item["url"] = response.url
        yield auction_item

        lot_links = response.css("h3.teaser-title a::attr(href)").getall()
        auction_url = response.url.split("#", 1)[0]
        for link in lot_links:
            if response.urljoin(link) in self.skip_lot_urls:
                continue
            yield response.follow(
                link,
                self.parse_lot,
                meta={
                    "auction_id": auction_item["external_id"],
                    **self.browser_meta(referer=auction_url),
                },
                headers=navigation_headers(auction_url),
                dont_filter=True,
            )

        next_page = response.xpath('//a[@rel="next"]/@href').get()
        if next_page:
            yield response.follow(
                next_page,
                self.parse_auction_next_page,
                meta={
                    "auction_id": auction_item["external_id"],
                    **self.browser_meta(referer=auction_url),
                },
                headers=navigation_headers(auction_url),
                dont_filter=True,
            )

    def parse_auction_next_page(self, response):
        auction_id = response.meta.get("auction_id", None)
        
        lot_links = response.css("h3.teaser-title a::attr(href)").getall()
        auction_url = response.url.split("#", 1)[0]
        for link in lot_links:
            if response.urljoin(link) in self.skip_lot_urls:
                continue
            yield response.follow(
                link,
                self.parse_lot,
                meta={
                    "auction_id": auction_id,
                    **self.browser_meta(referer=auction_url),
                },
                headers=navigation_headers(auction_url),
                dont_filter=True,
            )

        next_page = response.xpath('//a[@rel="next"]/@href').get()
        if next_page:
            yield response.follow(
                next_page,
                self.parse_auction_next_page,
                meta={
                    "auction_id": auction_id,
                    **self.browser_meta(referer=auction_url),
                },
                headers=navigation_headers(auction_url),
                dont_filter=True,
            )

    def lwin_table(self):
        if getattr(self, "_lwin_df", None) is None:
            import pandas as pd
            self._lwin_df = pd.read_excel(os.path.join(os.path.dirname(os.path.abspath(__file__)), "LWIN wines.xls"))
        return self._lwin_df

    def apply_lwin_geography(self, lot_item):
        try:
            _, region, sub_region, country = match_lot_info(
                lot_item["lot_name"], self.lwin_table(), throw_exception=False
            )
        except Exception as e:
            self.logger.warning(f"Wineauctioneer LWIN match failed: {e}")
            return
        lot_item["region"] = lot_item.get("region") or region
        lot_item["sub_region"] = sub_region
        lot_item["country"] = country

    def parse_lot(self, response):
        auction_id = response.meta.get("auction_id", None)

        lot_item = LotItem()
        lot_item["auction_id"] = auction_id
        source_lot_id = response.css("div.mb-1::text").getall()[-1].strip()
        lot_item["external_id"] = build_lot_external_id(auction_id, source_lot_id)
        lot_item["lot_name"] = response.css("h1.page-title::text").get().strip()
        lot_type = response.css("div.field.field--name-field-type div.field__item::text").get()
        if lot_type:
            lot_item["lot_type"] = [lot_type.strip()]
        size = parse_size(response.css("div.field.field--name-field-size div.field__item::text").get())
        unit_format = None
        if size:
            lot_item["unit"], bottle_ml, unit_format = size
            lot_item["volume"] = lot_item["unit"] * bottle_ml if bottle_ml else None
        region = response.css("div.field--name-field-region-wine div.field__item a::text").get()
        country = response.css("div.field--name-field-country-wine div.field__item a::text").get()
        lot_item["region"] = region.strip() if region and region.strip() else None
        lot_item["country"] = country.strip() if country and country.strip() else None
        if not lot_item["country"]:
            # older pages carry no Region/Country fields: match the title against LWIN
            self.apply_lwin_geography(lot_item)
        currency, end_price = parse_hammer_price(response)
        lot_item["original_currency"] = currency
        lot_item["end_price"] = end_price
        lot_item["sold"] = end_price is not None and not response.css(".bid__reserve--not-met")
        sold_date = response.css("div.auction-info.hstack.gap-4 div > div::text").getall()[-1]
        lot_item["sold_date"] = wineauctioneer_parse_date(sold_date.strip()) if sold_date else None
        lot_item["success"] = True
        lot_item["url"] = response.url
        yield lot_item

        lot_producer = []
        if response.css("div.field.field--name-field-producer div.field__item a::text").get():
            lot_producer.append(response.css("div.field.field--name-field-producer div.field__item a::text").get().strip())
        if not lot_producer:
            title_producer = producer_from_title(lot_item["lot_name"])
            lot_producer = [title_producer] if title_producer else []
        vintage = []
        if response.css("div.field.field--name-field-vintage div.field__item::text").get():
            vintage.append(normalize_vintage(response.css("div.field.field--name-field-vintage div.field__item::text").get()))
        elif vintage_from_title(lot_item["lot_name"]):
            vintage.append(vintage_from_title(lot_item["lot_name"]))
        unit_format = [unit_format] if unit_format else []
        wine_colour = []
        if response.css("div.field.field--name-field-type div.field__item::text").get():
            wine_colour.append(response.css("div.field.field--name-field-type div.field__item::text").get().strip())
        
        lot_detail_items = expand_to_lot_items(
            lot_producer=lot_producer,
            vintage=vintage,
            unit_format=unit_format,
            wine_colour=wine_colour
        )

        for lot_detail_item in lot_detail_items:
            lot_detail_item['lot_id'] = lot_item['external_id']
            yield lot_detail_item
