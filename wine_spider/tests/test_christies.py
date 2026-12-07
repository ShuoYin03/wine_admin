from __future__ import annotations

import re
import json
import unittest
from datetime import datetime
from unittest.mock import Mock

import demjson3
import requests
from scrapy.http import Request, TextResponse

from tests.utils import live_html, live_json
from wine_spider.helpers import build_lot_external_id
from wine_spider.items import LotDetailItem, LotItem
from wine_spider.services.christies_client import ChristiesClient
from wine_spider.spiders.christies import ChristiesSpider

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

# November 2024 had a wine auction — reliable test month
CALENDAR_URL = "https://www.christies.com/en/results/2024/11?category=14"
from wine_spider.helpers.christies.results_parser import parse_results_cards


class TestChristiesCalendarPage(unittest.TestCase):
    """Verify the Christie's results calendar still streams sale cards in its Next.js payload."""

    @classmethod
    def setUpClass(cls):
        cls.response = live_html(CALENDAR_URL, headers=HEADERS, timeout=20)
        cls.cards = parse_results_cards(cls.response.text)

    def test_page_loads(self):
        self.assertGreater(len(self.response.body), 0)

    def test_calendar_payload_found(self):
        self.assertIsNotNone(self.cards, "No sale cards payload — Christie's may have changed the results page")

    def test_wine_sales_have_required_fields(self):
        if not self.cards:
            self.skipTest("No sale cards")
        for card in self.cards[:3]:
            for field in ("sale_id", "sale_number", "title", "start_date", "url"):
                self.assertTrue(card[field], f"card missing {field}")
            self.assertIsNotNone(datetime.fromisoformat(card["start_date"]))


class TestChristiesAuctionPage(unittest.TestCase):
    """Verify a Christie's auction page still contains the expected lot filter JSON."""

    # Nov 2024 wine auction — uses window.chrComponents.lots (saved_lots type)
    AUCTION_URL = (
        "https://www.christies.com/en/auction/"
        "finest-and-rarest-wines-featuring-tignanello-s-50th-anniversary-collection"
        "-direct-from-the-estate-and-a-superb-european-collection-30286/"
    )

    @classmethod
    def setUpClass(cls):
        r = requests.get(cls.AUCTION_URL, headers=HEADERS, timeout=20)
        if r.status_code != 200:
            raise unittest.SkipTest(f"Auction page returned {r.status_code}")
        cls.html = r.text

        pattern = r"window\.chrComponents\s*=\s*(\{.*?\});"
        match = re.search(pattern, cls.html, re.DOTALL)
        if not match:
            pattern = r"window\.chrComponents\.lots\s*=\s*(\{.*?\});"
            match = re.search(pattern, cls.html, re.DOTALL)
        cls.components_match = match
        if match:
            try:
                cls.components_data = json.loads(match.group(1))
            except Exception:
                cls.components_data = None
        else:
            cls.components_data = None

    def test_page_loads(self):
        self.assertGreater(len(self.html), 0)

    def test_chr_components_json_present(self):
        self.assertIsNotNone(
            self.components_match,
            "Neither 'window.chrComponents' nor 'window.chrComponents.lots' found — Christie's may have changed their JS structure",
        )

    def test_components_has_filters(self):
        if self.components_data is None:
            self.skipTest("chrComponents JSON not parseable")
        # Depending on the page type, filters are at different paths
        filters = (
            self.components_data.get("lots", {}).get("data", {}).get("filters", {}).get("groups", [])
            or self.components_data.get("data", {}).get("filters", {}).get("groups", [])
        )
        self.assertIsInstance(filters, list, "Filters groups should be a list")


class TestChristiesLotsAPI(unittest.TestCase):
    """Verify the Christie's lots search API is accessible and returns expected structure."""

    # Nov 2024 wine auction: sale_id=30286, sale_number=22688 (www.christies.com / saved_lots type)
    SALE_ID = 30286
    SALE_NUMBER = 22688

    @classmethod
    def setUpClass(cls):
        from wine_spider.services.christies_client import ChristiesClient
        cls.client = ChristiesClient()
        url = cls.client.saved_lots_query("paging", cls.SALE_ID, cls.SALE_NUMBER)
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r.status_code not in (200, 201):
            raise unittest.SkipTest(f"Lots API returned {r.status_code}")
        cls.json_data = r.json()

    def test_api_returns_data(self):
        self.assertIsInstance(self.json_data, dict, "Lots API should return a JSON object")

    def test_lots_key_present(self):
        self.assertIn("lots", self.json_data, f"'lots' key missing. Keys: {list(self.json_data.keys())}")

    def test_lots_list_not_empty(self):
        lots = self.json_data.get("lots", [])
        self.assertIsInstance(lots, list)
        self.assertGreater(len(lots), 0, "Lots list is empty")

    def test_lots_have_title(self):
        lots = self.json_data.get("lots", [])
        if not lots:
            self.skipTest("No lots returned")
        for lot in lots[:5]:
            self.assertIsInstance(lot, dict)
            title = lot.get("title_primary_txt")
            self.assertIsNotNone(title, f"Lot missing 'title_primary_txt'. Keys: {list(lot.keys())}")

    def test_lots_have_estimate(self):
        lots = self.json_data.get("lots", [])
        if not lots:
            self.skipTest("No lots returned")
        for lot in lots[:5]:
            self.assertIn("estimate_low", lot, f"Lot missing 'estimate_low'. Keys: {list(lot.keys())}")
            self.assertIn("estimate_high", lot, f"Lot missing 'estimate_high'")


class TestChristiesLotIds(unittest.TestCase):
    def test_common_lot_id_rule_combines_auction_and_source_lot_id(self):
        self.assertEqual(
            build_lot_external_id("31303#24697", "280563"),
            "31303#24697_280563",
        )

    def test_lot_and_detail_ids_are_namespaced_by_auction(self):
        spider = ChristiesSpider.__new__(ChristiesSpider)
        spider.lot_information_finder = Mock()
        spider.lot_information_finder.find_lot_information.return_value = (
            "Producer A",
            None,
            None,
            None,
        )

        request = Request(
            url="https://www.christies.com/api/lots",
            meta={
                "auction_id": "31303#24697",
                "sale_id": "4013",
                "sale_number": "24697",
                "all_filters": [],
                "saved": True,
            },
        )
        body = json.dumps(
            {
                "lots": [
                    {
                        "object_id": "280563",
                        "title_primary_txt": "Test Wine 2001",
                        "title_secondary_txt": "1 bottle",
                        "estimate_txt": "GBP 100 - 200",
                        "estimate_low": "100",
                        "estimate_high": "200",
                        "price_realised": None,
                        "end_date": "2025-12-06T00:00:00",
                    }
                ]
            }
        ).encode("utf-8")
        response = TextResponse(
            url=request.url,
            request=request,
            body=body,
            encoding="utf-8",
        )

        results = list(spider.parse_initial_request(response))
        lot = next(item for item in results if isinstance(item, LotItem))
        detail = next(item for item in results if isinstance(item, LotDetailItem))

        self.assertEqual(lot["external_id"], "31303#24697_280563")
        self.assertEqual(detail["lot_id"], "31303#24697_280563")
        self.assertEqual(lot["auction_id"], "31303#24697")

    def test_lot_url_is_the_lot_page_not_the_api(self):
        from wine_spider.spiders.christies import lot_page_url
        self.assertEqual(
            lot_page_url("https://www.christies.com/api/discoverywebsite/auctionpages/lotsearch?saleid=1",
                         "https://www.christies.com/en/lot/lot-4908400?ldp_breadcrumb=back"),
            "https://www.christies.com/en/lot/lot-4908400",
        )
        self.assertEqual(
            lot_page_url("https://onlineonly.christies.com/sale/searchLots?saleid=3817",
                         "/s/fine-rare-wines/mixed-chateau-lafite-rothschild-1/264085?ldp_breadcrumb=back"),
            "https://onlineonly.christies.com/s/fine-rare-wines/mixed-chateau-lafite-rothschild-1/264085",
        )
        self.assertIsNone(lot_page_url("https://x/api", None))


from wine_spider.spiders import christies as christies_module


class TestChristiesWineCategory(unittest.TestCase):
    def group(self, *labels):
        return [{"title_txt": "Item Category", "filters": [
            {"label_txt": l, "id": "CoaCategories{%s}" % l} for l in labels]}]

    def test_wine_only_sale_needs_no_filter(self):
        self.assertEqual(christies_module.wine_category_filter(self.group("Wine, Spirits & Cigars")), (None, False))

    def test_sale_without_wine_category_is_skipped(self):
        self.assertEqual(christies_module.wine_category_filter(self.group("Watches", "Clocks")), (None, True))

    def test_mixed_sale_lists_only_wine_lots(self):
        self.assertEqual(
            christies_module.wine_category_filter(self.group("Drawings & Watercolors", "Wine, Spirits & Cigars")),
            ("CoaCategories{Wine, Spirits & Cigars}", False),
        )

    def test_sale_without_item_category_is_kept(self):
        self.assertEqual(christies_module.wine_category_filter([{"title_txt": "Date", "filters": []}]), (None, False))


class TestChristiesFilterFlow(unittest.TestCase):
    def make_spider(self):
        spider = ChristiesSpider.__new__(ChristiesSpider)
        spider.client = ChristiesClient()
        spider.lot_information_finder = Mock()
        spider.lot_information_finder.find_lot_information.return_value = (
            "Producer A",
            None,
            None,
            None,
        )
        return spider

    def make_lots(self):
        lot = LotItem()
        lot["external_id"] = "23300#5603_5356888"
        lot["auction_id"] = "23300#5603"
        lot["lot_name"] = "Petrus 1982"
        return {
            "5356888": {
                "lot_item": lot,
                "lot_detail_info": {
                    "lot_producer": [],
                    "vintage": ["1982"],
                    "unit_format": [],
                    "wine_colour": [],
                },
            }
        }

    def make_filter_response(self, status, all_filters, retry_count=0, body=None):
        request = Request(
            url="https://www.christies.com/api/discoverywebsite/auctionpages/lotsearch",
            meta={
                "auction_id": "23300#5603",
                "sale_id": 23300,
                "sale_number": 5603,
                "all_filters": all_filters,
                "saved": True,
                "lots": self.make_lots(),
                "current_filter": "CoaArtists{Vega-Sicilia%2c%22Unico%22}",
                "filter_retry_count": retry_count,
            },
        )
        if body is None:
            body = b"" if status >= 400 else b'{"lots":[]}'
        return TextResponse(
            url=request.url,
            request=request,
            status=status,
            body=body,
            encoding="utf-8",
        )

    def test_filter_request_allows_400_response_to_reach_callback(self):
        spider = self.make_spider()

        request = next(
            spider.yield_request(
                saved=True,
                auction_id="23300#5603",
                sale_id=23300,
                sale_number=5603,
                all_filters=[],
                current_filter="CoaArtists{Vega-Sicilia%2c%22Unico%22}",
                lots=self.make_lots(),
                callback=spider.parse_filters,
            )
        )

        self.assertEqual(request.meta["handle_httpstatus_list"], [400])

    def test_parse_filters_retries_400_filter_before_continuing(self):
        spider = self.make_spider()
        response = self.make_filter_response(
            status=400,
            all_filters=["Producer{Yquem}"],
        )

        results = list(spider.parse_filters(response))

        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], Request)
        self.assertEqual(results[0].meta["current_filter"], "CoaArtists{Vega-Sicilia%2c%22Unico%22}")
        self.assertEqual(results[0].meta["filter_retry_count"], 1)
        self.assertEqual(results[0].meta["all_filters"], ["Producer{Yquem}"])

    def test_parse_filters_retries_malformed_filter_response(self):
        spider = self.make_spider()
        response = self.make_filter_response(
            status=200,
            all_filters=["Producer{Yquem}"],
            body=b"",
        )

        results = list(spider.parse_filters(response))

        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], Request)
        self.assertEqual(results[0].meta["current_filter"], "CoaArtists{Vega-Sicilia%2c%22Unico%22}")
        self.assertEqual(results[0].meta["filter_retry_count"], 1)

    def test_parse_filters_continues_after_400_filter_retries_are_exhausted(self):
        spider = self.make_spider()
        response = self.make_filter_response(
            status=400,
            all_filters=["Producer{Yquem}"],
            retry_count=christies_module.FILTER_RETRY_TIMES,
        )

        results = list(spider.parse_filters(response))

        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], Request)
        self.assertIn("filterids=%7CProducer%7BYquem%7D%7C", results[0].url)
        self.assertEqual(results[0].meta["filter_retry_count"], 0)

    def test_parse_filters_yields_lots_after_last_400_filter_response(self):
        spider = self.make_spider()
        response = self.make_filter_response(status=400, all_filters=[], retry_count=christies_module.FILTER_RETRY_TIMES)

        results = list(spider.parse_filters(response))

        self.assertTrue(any(isinstance(item, LotItem) for item in results))
        self.assertTrue(any(isinstance(item, LotDetailItem) for item in results))


if __name__ == "__main__":
    unittest.main()


def test_sold_date_falls_back_to_start_date_when_end_date_is_null():
    # Sale 21278 lot 515: API end_date null, start_date 2007-05-03; page says "Closed: 3 May 2007".
    from datetime import date
    from wine_spider.spiders.christies import lot_closing_date
    assert lot_closing_date({"start_date": "2007-05-03T00:00Z", "end_date": None}) == date(2007, 5, 3)
    assert lot_closing_date({"start_date": "2020-01-01T00:00Z", "end_date": "2020-01-02T10:00:00Z"}) == date(2020, 1, 2)
    assert lot_closing_date({}) is None


def test_dozen_counts_as_twelve_bottles():
    from wine_spider.helpers.christies.volume_parser import parse_qty_and_unit_from_secondary_title as parse

    assert parse("1 dozen bottles per lot") == (9000, 12)
    assert parse("2 dozen bottles per lot") == (18000, 24)
    assert parse("6 magnums per lot") == (9000, 6)


def test_online_only_volume_comes_from_description():
    from wine_spider.spiders.christies import parse_lot_volume

    lot = {
        "title_secondary_txt": "Pauillac, 1er cru classé",
        "description_txt": "<b>Château Mouton-Rothschild</b><br> <i>In original wooden case</i><br>\n6 magnums <I>per lot</I><BR>\n",
    }
    assert parse_lot_volume(lot) == (9000, 6)
    assert parse_lot_volume({"title_secondary_txt": "12 bottles per lot"}) == (9000, 12)


def test_online_only_volume_ignores_vintages_in_description():
    from wine_spider.spiders.christies import parse_lot_volume

    lot = {
        "title_secondary_txt": "Pauillac, 1er cru classé",
        "description_txt": "<b>Château Mouton-Rothschild</b> <br> <b>1997</b> (4)<br> <b>1995</b> (3)<br> <br> 7 bottles <i>per lot</i><br>",
    }
    assert parse_lot_volume(lot) == (5250, 7)


def test_non_wine_lots_are_recognised():
    from wine_spider.spiders.christies import has_item_category, looks_like_wine_lot

    assert not looks_like_wine_lot({"title_primary_txt": "A MAHOGANY SIDE TABLE", "description_txt": "Second quarter 19th century"})
    assert not looks_like_wine_lot({"title_primary_txt": "PIAGET, WHITE GOLD DIAMONDS RECTANGULAR"})
    assert looks_like_wine_lot({"title_primary_txt": "The Macallan 25 Year Old", "description_txt": "Speyside single malt"})
    assert looks_like_wine_lot({"title_primary_txt": "Le Saint-Emilion de Cheval Blanc 2003", "description_txt": "In original wooden cases"})
    assert has_item_category([{"title_txt": "Item Category"}])
    assert not has_item_category([{"title_txt": "Price"}])


def test_quantity_phrasings():
    from wine_spider.helpers.christies.volume_parser import parse_qty_and_unit_from_secondary_title as parse

    assert parse("4x70 cl bottles per lot") == (2800, 4)
    assert parse("Six 700ml bottles per lot") == (4200, 6)
    assert parse("1x9L salmanazar per lot") == (9000, 1)
    assert parse("Above12 bottles per lot") == (9000, 12)
    assert parse("ten bottles per lot") == (7500, 10)
    assert parse("magnum per lot") == (1500, 1)
