import os
import re
import json
import scrapy
import dotenv
import demjson3
from datetime import datetime
from collections import defaultdict
from urllib.parse import urljoin, urlparse, parse_qs, unquote_plus
from wine_spider.helpers.continent_parser import country_name, region_to_country
from wine_spider.helpers.christies.results_parser import parse_results_cards
from wine_spider.items import AuctionItem, LotItem
from wine_spider.spiders.logging_utils import build_spider_log_file
from wine_spider.helpers import (
    find_continent, 
    is_filter_exists,
    expand_to_lot_items,
    map_filter_to_field,
    extract_years_from_json,
    parse_qty_and_unit_from_secondary_title,
    build_lot_external_id,
)
from wine_spider.services import ChristiesClient
from wine_spider.services.lot_information_finder import LotInformationFinder
from wine_spider.services import auctions_client, lots_client
from wine_spider.spiders.base_auction_spider import should_skip_existing_auction_record

dotenv.load_dotenv()
FULL_FETCH = os.getenv("FULL_FETCH")
# comma-separated "saleId#saleNumber" list; when set, only these auctions are crawled
ONLY_AUCTIONS = {a for a in os.getenv("CHRISTIES_AUCTION_IDS", "").split(",") if a}
FILTER_RETRY_TIMES = int(os.getenv("CHRISTIES_FILTER_RETRY_TIMES", "6"))
# Christie's answers HTTP 400 to valid filter requests for stretches of time; the same
# request succeeds later, so each retry waits longer: 30s, 60s, ... capped at 10 minutes
FILTER_RETRY_BASE_DELAY = float(os.getenv("CHRISTIES_FILTER_RETRY_BASE_DELAY", "30"))


def filter_retry_delay(retry_count):
    return 0 if retry_count <= 0 else min(FILTER_RETRY_BASE_DELAY * 2 ** (retry_count - 1), 600)

WINE_CATEGORY = "Wine, Spirits & Cigars"


def wine_category_filter(filter_groups):
    """(filter id to list only wine lots or None, whether the sale has an Item Category group).

    The filter id is returned only when the sale also has non-wine categories."""
    for group in filter_groups or []:
        if group.get("title_txt") != "Item Category":
            continue
        items = group.get("filters") or []
        labels = {item.get("label_txt"): item.get("id") for item in items}
        if WINE_CATEGORY not in labels:
            return None, bool(items)
        return (labels[WINE_CATEGORY] if len(labels) > 1 else None), False
    return None, False


def lot_closing_date(lot):
    # Older sales (e.g. 21278, May 2007) have end_date null in the API; the lot page's
    # "Closed: 3 May 2007" is the lot's start_date there.
    value = lot.get("end_date") or lot.get("start_date")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).date() if value else None


WINE_WORDS = re.compile(
    r"\b(bottles?|magnums?|bts?|cl|ml|litres?|liters?|jeroboams?|imperials?|wines?|whiske?y|cognac|armagnac|"
    r"champagne|port|madeira|sherry|rum|gin|vodka|tequila|mezcal|sake|calvados|ch[aâ]teau|domaine|"
    r"cuv[ée]e|malt|distillery|bourbon|liqueur|cigars?|emilion|pauillac|margaux|bordeaux|burgundy|bourgogne|"
    r"rioja|barolo|per lot|tokaji|macallan|scotch|years? old|grand cru|premier cru|1er cru)\b",
    re.IGNORECASE,
)


def has_item_category(filter_groups):
    return any(group.get("title_txt") == "Item Category" for group in filter_groups or [])


def looks_like_wine_lot(lot):
    text = " ".join(
        lot.get(key) or "" for key in ("title_primary_txt", "title_secondary_txt", "description_txt")
    )
    return bool(WINE_WORDS.search(re.sub(r"<[^>]+>", " ", text)))


def parse_lot_volume(lot):
    # Online-only sales put the appellation in title_secondary_txt and the
    # "6 magnums per lot" line only in description_txt.
    try:
        return parse_qty_and_unit_from_secondary_title(lot.get("title_secondary_txt") or "")
    except Exception:
        description = re.sub(r"<[^>]+>", " ", lot.get("description_txt") or "")
        matches = re.findall(r"\b\d+\b[^\d\n]*?\bper\s+lot\b", description, re.IGNORECASE)
        if not matches:
            raise
        return parse_qty_and_unit_from_secondary_title(re.sub(r"\s+", " ", matches[-1]))


def lot_page_url(api_url, lot_url):
    """The lot's own page; the API gives it relative on onlineonly, with a ?ldp_breadcrumb query."""
    if not lot_url:
        return None
    return urljoin(api_url, lot_url).split("?", 1)[0]


class ChristiesSpider(scrapy.Spider):
    name = "christies_spider"
    allowed_domains = [
        "www.christies.com",
        "onlineonly.christies.com"
    ]

    custom_settings = {
        "ROBOTSTXT_OBEY": False,
        "LOG_FILE": build_spider_log_file("christies.log"),
        # "JOBDIR": "wine_spider/crawl_state/christies",
    }

    def __init__(self, *args, **kwargs):
        super(ChristiesSpider, self).__init__(*args, **kwargs)
        self.client = ChristiesClient()
        self.lot_information_finder = LotInformationFinder()

    def start_requests(self):
        # each results page lists wine sales from that month to the end of its year;
        # Scrapy's duplicate filter drops sales seen on an earlier month's page
        for year in range(2007, datetime.now().year + 1):
            for month in range(1, 13):
                yield scrapy.Request(
                    url=f"https://www.christies.com/en/results/{year}/{month:02d}?category=14",
                    callback=self.parse,
                )

    def parse(self, response):
        cards = parse_results_cards(response.text)
        if cards is None:
            self.logger.error("calendar not found: %s", response.url)
            return

        for card in cards:
            try:
                sale_id, sale_number = card["sale_id"], card["sale_number"]
                if not sale_number or not sale_id:
                    raise ValueError("Sale number or Sale ID is missing")
                auction_id = f"{sale_id}#{sale_number}"
                if ONLY_AUCTIONS and auction_id not in ONLY_AUCTIONS:
                    continue
                if should_skip_existing_auction_record(
                    auction_id,
                    auctions_client,
                    lot_client=lots_client,
                    full_fetch=FULL_FETCH == "True",
                    logger=self.logger,
                ):
                    continue

                auctionItem = AuctionItem()
                auctionItem["external_id"] = auction_id
                auctionItem["auction_title"] = card["title"]
                auctionItem["auction_house"] = "Christie's"
                auctionItem["city"] = card["location"]
                auctionItem["continent"] = find_continent(auctionItem["city"])
                auctionItem["start_date"] = datetime.fromisoformat(card["start_date"]).date()
                auctionItem["end_date"] = datetime.fromisoformat(card["end_date"] or card["start_date"]).date()
                auctionItem["year"] = auctionItem["start_date"].year
                auctionItem["quarter"] = auctionItem["start_date"].month // 4 + 1
                auctionItem["auction_type"] = "PAST"
                auctionItem["url"] = card["url"]
                yield auctionItem

                yield scrapy.Request(
                    url=auctionItem["url"],
                    callback=self.parse_auctions,
                    meta={
                        "auction_id": auction_id,
                        "sale_id": sale_id,
                        "sale_number": sale_number,
                    },
                )
            except Exception as e:
                self.logger.error(f"Error parsing auction: {e}")

    def parse_auctions(self, response):
        sale_id = response.meta.get("sale_id")
        if response.url.split("/")[-1].strip().isdigit():
            sale_id = int(response.url.split("/")[-1].strip())
        sale_number = response.meta.get("sale_number")
        auction_id = response.meta.get("auction_id")

        pattern = r"window\.chrComponents\s*=\s*(\{.*?\});"
        match = re.search(pattern, response.text, re.DOTALL)
        if not match:
            saved_lots_pattern = r"window\.chrComponents\.lots\s*=\s*(\{.*?\});"
            match = re.search(saved_lots_pattern, response.text, re.DOTALL)
            if not match:
                if response.url != "https://www.christies.com/en/calendar":
                    self.logger.error(f"Failed to find chrComponents in response for auction: {auction_id}")
                return
            
        json_filters = json.loads(match.group(1))
        saved = False
        try:
            filters = json_filters.get("lots", []).get("data", []).get("filters", []).get("groups", [])
            basic_url = self.client.lots_query("paging", sale_id)
        except Exception as e:
            try:
                filters = json_filters.get("data", []).get("filters", []).get("groups", [])
                basic_url = self.client.saved_lots_query("paging", sale_id, sale_number)
                saved = True
            except Exception as e:
                with open("json_filter.json", "w", encoding="utf-8") as f:
                    json.dump(json_filters, f, indent=4)
                return
        
        wine_filter, has_categories = wine_category_filter(filters)
        if has_categories and not wine_filter:
            self.logger.info(f"Skipping Christie's auction {auction_id}: no lot in the Wine, Spirits & Cigars category")
            return
        if wine_filter:
            # Sale mixes wine with other categories: list only its wine lots.
            basic_url = (
                self.client.saved_lots_query("refinecoa", sale_id, sale_number, filterids=wine_filter)
                if saved else self.client.lots_query("refinecoa", sale_id, filterids=wine_filter)
            )

        all_filters = []
        for filter in filters:
            title = filter.get("title_txt", None)
            try:
                if is_filter_exists(title):
                    filter_items = filter.get("filters", [])
                    for item in filter_items:
                        id = item.get("id", None)
                        all_filters.append(id)
            except Exception as e:
                self.logger.error(f"Error processing filter {title}: {e}")
                continue

        yield scrapy.Request(
            url=basic_url,
            callback=self.parse_initial_request,
            meta={
                "auction_id": auction_id,
                "sale_id": sale_id,
                "sale_number": sale_number,
                "all_filters": all_filters,
                "saved": saved,
                "check_lot_is_wine": not has_item_category(filters),
            }
        )

    def parse_initial_request(self, response):
        auction_id = response.meta.get("auction_id")
        all_filters = response.meta.get("all_filters")
        sale_id = response.meta.get("sale_id")
        sale_number = response.meta.get("sale_number")
        saved = response.meta.get("saved")

        lots = defaultdict(
            lambda: {
                "lot_item": None, 
                "lot_detail_info": {
                    k: [] for k in [
                        "lot_producer", 
                        "vintage", 
                        "unit_format", 
                        "wine_colour"
                    ]}})
        
        response_data = response.json()['lots']
        for lot in response_data:
            object_id = lot.get("object_id", None)
            if not object_id:
                self.logger.warning(f"Skipping Christie's lot without object_id in auction {auction_id}")
                continue

            lot_item = LotItem()
            lot_item["external_id"] = build_lot_external_id(auction_id, object_id)
            lot_item["auction_id"] = auction_id
            lot_item["lot_name"] = lot.get("title_primary_txt", None)
            lot_item["lot_type"] = ["Wine & Spirits"]
            price_txt = lot.get("price_realised_txt") or lot.get("estimate_txt")
            lot_item["original_currency"] = price_txt.split(" ", 1)[0] if price_txt else None
            lot_item["end_price"] = int(float(lot.get("price_realised"))) if lot.get("price_realised", None) else None
            lot_item["low_estimate"] = int(float(lot.get("estimate_low"))) if lot.get("estimate_low", None) else None
            lot_item["high_estimate"] = int(float(lot.get("estimate_high"))) if lot.get("estimate_high", None) else None
            lot_item["sold"] = True if lot.get("price_realised") else False
            lot_item["sold_date"] = lot_closing_date(lot) if lot_item['sold'] else None
            lot_item["success"] = True
            lot_item["url"] = lot_page_url(response.url, lot.get("url"))

            try:
                volume, unit = parse_lot_volume(lot)
            except Exception as e:
                volume = None
                unit = None
                success = False
            if response.meta.get("check_lot_is_wine") and not looks_like_wine_lot(lot):
                # Sale has no Item Category filter (e.g. The Sunday Sale): furniture, paintings, watches...
                self.logger.info(f"Skipping Christie's lot {lot_item['external_id']}: not a wine or spirits lot")
                continue
            lot_item["volume"] = volume
            lot_item["unit"] = unit
            lot_item['success'] = True
            
            lots[object_id]["lot_item"] = lot_item

            vintage = extract_years_from_json(lot)
            lots[object_id]["lot_detail_info"]["vintage"] += vintage
        
        if not all_filters:
            self.logger.debug(len(lots))
            yield from self.yield_items(lots, auction_id)
            return

        filter = all_filters.pop(0)
        if filter:
            yield from self.yield_request(saved, auction_id, sale_id, sale_number, all_filters, filter, lots, self.parse_filters)
    
    def parse_filters(self, response):
        auction_id = response.meta.get("auction_id")
        all_filters = response.meta.get("all_filters")
        sale_id = response.meta.get("sale_id")
        sale_number = response.meta.get("sale_number")
        lots = response.meta.get("lots", {})
        saved = response.meta.get("saved", False)
        current_filter = response.meta.get("current_filter", None)
        filter_retry_count = response.meta.get("filter_retry_count", 0)

        lots_data = []
        filter_error = None
        if response.status >= 400:
            cookie = response.request.headers.get(b"Cookie") or b""
            body = re.sub(r"\s+", " ", response.text[:200]) if response.body else ""
            filter_error = f"HTTP {response.status} (cookie {len(cookie)} bytes, body: {body!r})"
        else:
            try:
                lots_data = response.json().get("lots", [])
            except Exception as e:
                filter_error = f"invalid JSON: {e}"

        if filter_error:
            if filter_retry_count < FILTER_RETRY_TIMES:
                self.logger.warning(
                    "Retrying Christie's filter %s for auction %s after %s (%s/%s)",
                    current_filter,
                    auction_id,
                    filter_error,
                    filter_retry_count + 1,
                    FILTER_RETRY_TIMES,
                )
                yield from self.yield_request(
                    saved,
                    auction_id,
                    sale_id,
                    sale_number,
                    list(all_filters),
                    current_filter,
                    lots,
                    self.parse_filters,
                    filter_retry_count=filter_retry_count + 1,
                )
                return

            self.logger.warning(
                "Skipping Christie's filter %s for auction %s after %s retries: %s",
                current_filter,
                auction_id,
                FILTER_RETRY_TIMES,
                filter_error,
            )

        if lots_data:
            try:
                for lot in lots_data:
                    id = lot.get("object_id", None)
                    lot_data = lots.get(id, None)
                    if not lot_data:
                        self.logger.error(f"Lot {id} not found in lots dictionary for auction {auction_id}")
                        continue

                    lot_item = lot_data.get("lot_item", None)
                    lot_detail_info = lot_data.get("lot_detail_info", None)
                    if not lot_item:
                        self.logger.error(f"Lot {id} not found in lots dictionary for auction {auction_id}")
                        continue
                    self.add_data(current_filter, lot_item, lot_detail_info)
            except Exception as e:
                self.logger.error(f"Error parsing lots: {e}")

        if not all_filters:
            yield from self.yield_items(lots, auction_id)
            return
        
        filter = all_filters.pop(0)
        if filter:
            yield from self.yield_request(saved, auction_id, sale_id, sale_number, all_filters, filter, lots, self.parse_filters)

    def yield_items(self, lots, auction_id):
        for lot in lots.values():
            if not lot['lot_detail_info']['lot_producer'] or lot['lot_detail_info']['lot_producer'] == []:
                try:
                    producer, _, _, _ =  self.lot_information_finder.find_lot_information(lot["lot_item"]["lot_name"])
                    lot['lot_detail_info']['lot_producer'].append(producer)
                except Exception as e:
                    self.logger.error(f"Error finding lot information: {e} for lot {lot['lot_item']['external_id']} in auction {auction_id}")
                    lot['lot_item']['success'] = False

            yield lot["lot_item"]

            lot_detail_info = lot["lot_detail_info"]
            lot_detail_items = expand_to_lot_items(
                lot_producer=lot_detail_info["lot_producer"],
                vintage=lot_detail_info["vintage"],
                unit_format=lot_detail_info["unit_format"],
                wine_colour=lot_detail_info["wine_colour"]
            )

            for lot_detail_item in lot_detail_items:
                lot_detail_item["lot_id"] = lot["lot_item"]["external_id"]
                yield lot_detail_item

    def yield_request(
        self,
        saved,
        auction_id,
        sale_id,
        sale_number,
        all_filters,
        current_filter,
        lots,
        callback,
        filter_retry_count=0,
    ):
        if not saved:
            yield scrapy.Request(
                url=self.client.lots_query("refinecoa", sale_id, filterids=current_filter),
                callback=callback,
                meta={
                    "handle_httpstatus_list": [400],
                    "filter_retry_count": filter_retry_count,
                    "delay_seconds": filter_retry_delay(filter_retry_count),
                    "auction_id": auction_id,
                    "sale_id": sale_id,
                    "sale_number": sale_number,
                    "all_filters": list(all_filters),
                    "saved": saved,
                    "lots": lots,
                    "current_filter": current_filter,
                },
                dont_filter=filter_retry_count > 0,
            )
        else:
            yield scrapy.Request(
                url=self.client.saved_lots_query("refinecoa", sale_id, sale_number, filterids=current_filter),
                callback=callback,
                meta={
                    "handle_httpstatus_list": [400],
                    "filter_retry_count": filter_retry_count,
                    "delay_seconds": filter_retry_delay(filter_retry_count),
                    "auction_id": auction_id,
                    "sale_id": sale_id,
                    "sale_number": sale_number,
                    "all_filters": list(all_filters),
                    "saved": saved,
                    "lots": lots,
                    "current_filter": current_filter,
                },
                dont_filter=filter_retry_count > 0,
            )

    def add_data(self, filter, lot_item, lot_detail_info):
        type = filter.split("{")[0]
        # filter ids are URL-encoded: "CoaArtists{Ch%c3%a2teau+d%27Yquem}"
        data = unquote_plus(filter.split("{")[1].split("}")[0])
        field = map_filter_to_field(type)
        if field == "lot_producer":
            lot_detail_info[field].append(data)
        elif field == "region":
            # the "Origin" filter mixes countries and regions: "France", "Bordeaux", "Burgundy"
            country = country_name(data)
            if country:
                lot_item["country"] = country
            else:
                lot_item["region"] = data
                if not lot_item.get("country"):
                    lot_item["country"] = region_to_country(data)
        elif field == "country":
            lot_item["country"] = data
        elif field == "wine_colour":
            lot_detail_info[field].append(data)
        elif field == "unit_format":
            lot_detail_info[field].append(data)
