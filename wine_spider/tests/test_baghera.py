from __future__ import annotations

import unittest
from unittest.mock import Mock
from scrapy.http import HtmlResponse, Request, Response
from tests.utils import live_html
from wine_spider.items import LotDetailItem, LotItem
from wine_spider.spiders.baghera import BagheraSpider
from wine_spider.services.baghera_client import BagheraClient

ARCHIVE_URL = "https://www.bagherawines.auction/en/catalogue/archive"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


class TestBagheraArchivePage(unittest.TestCase):
    """Verify the Baghera archive page structure is still parseable."""

    @classmethod
    def setUpClass(cls):
        cls.response = live_html(ARCHIVE_URL, headers=HEADERS, timeout=20)

    def test_page_loads(self):
        self.assertIsNotNone(self.response.body)
        self.assertGreater(len(self.response.body), 0)

    def test_auction_links_found(self):
        links = self.response.css("div.col-8 a::attr(href)").getall()
        self.assertGreater(len(links), 0, "No auction links found — selector 'div.col-8 a' may have changed")

    def test_auction_links_are_catalogue_urls(self):
        links = self.response.css("div.col-8 a::attr(href)").getall()
        for link in links[:5]:
            self.assertIn("catalogue", link, f"Unexpected link format: {link}")


class TestBagheraAuctionPage(unittest.TestCase):
    """Verify a Baghera auction page can still be parsed for lots."""

    @classmethod
    def setUpClass(cls):
        # Get the first auction URL from the archive page
        archive = live_html(ARCHIVE_URL, headers=HEADERS, timeout=20)
        links = archive.css("div.col-8 a::attr(href)").getall()
        if not links:
            raise unittest.SkipTest("No auction links found on archive page")

        # Use the first past auction
        first_link = links[0]
        if not first_link.startswith("http"):
            first_link = "https://www.bagherawines.auction" + first_link

        cls.auction_url = first_link
        cls.response = live_html(first_link, headers=HEADERS, timeout=20)

    def test_page_loads(self):
        self.assertGreater(len(self.response.body), 0)

    def test_auction_info_section_exists(self):
        auction_info = self.response.css("ul.infos.text-uppercase")
        self.assertIsNotNone(
            auction_info.get(),
            "Selector 'ul.infos.text-uppercase' returned nothing — page structure may have changed",
        )

    def test_auction_id_extractable(self):
        auction_info = self.response.css("ul.infos.text-uppercase")
        id_text = auction_info.css("li:nth-child(4)::text").get()
        self.assertIsNotNone(id_text, "Auction ID text selector 'li:nth-child(4)' returned None")
        auction_id = "".join(id_text.strip().split(" ")[1:])
        self.assertNotEqual(auction_id, "", "Parsed auction_id is empty")

    def test_lot_list_container_exists(self):
        lots = self.response.css("div#liste_lots div.lot_item")
        self.assertGreater(
            len(lots), 0,
            "Selector 'div#liste_lots div.lot_item' returned no lots — page structure may have changed",
        )

    def test_lot_name_extractable(self):
        lots = self.response.css("div#liste_lots div.lot_item")
        for lot_html in lots[:5]:
            name = lot_html.css("h3 span::text").get()
            self.assertIsNotNone(name, "Lot name selector 'h3 span::text' returned None")
            self.assertNotEqual(name.strip(), "")

    def test_lot_unit_format_extractable(self):
        lots = self.response.css("div#liste_lots div.lot_item")
        for lot_html in lots[:5]:
            lot_info = lot_html.css("div.caracteristiques table tbody")
            unit_format = lot_info.css("tr:nth-child(1) td:nth-child(1)::text").get()
            self.assertIsNotNone(
                unit_format,
                "Lot unit format selector 'tr:nth-child(1) td:nth-child(1)::text' returned None",
        )

    def test_lot_estimate_extractable(self):
        lots = self.response.css("div#liste_lots div.lot_item")
        for lot_html in lots[:5]:
            lot_info = lot_html.css("div.caracteristiques table tbody")
            low = lot_info.css("tr:nth-last-child(2) span.estimation_basse_ori::text").get()
            high = lot_info.css("tr:nth-last-child(1) span.estimation_haute_ori::text").get()
            # At least one estimate should be present
            self.assertTrue(
                low is not None or high is not None,
                "Neither low nor high estimate selector returned a value",
            )

    def test_lot_external_id_extractable(self):
        lots = self.response.css("div#liste_lots div.lot_item")
        for lot_html in lots[:5]:
            ext_id = lot_html.css("a.lien-lot::attr(href)").get()
            self.assertIsNotNone(ext_id, "Lot href selector 'a.lien-lot' returned None")
            lot_id = ext_id.split("/")[-1]
            self.assertNotEqual(lot_id, "")

    def test_currency_selector_present(self):
        currency = self.response.css(
            "select.form-control#change_devise option[selected]::text"
        ).get()
        self.assertIsNotNone(
            currency,
            "Currency selector returned None — check 'select.form-control#change_devise option[selected]'",
            )


def make_lot_item(sequence="1", source_lot_id="1001", lot_name="Test wine - 2000"):
    return LotItem(
        external_id=f"baghera_178_{source_lot_id}",
        auction_id="baghera_178",
        lot_name=lot_name,
        unit=1,
        original_currency="CHF",
        low_estimate=100,
        high_estimate=200,
        success=True,
        url=f"https://www.bagherawines.auction/en/lot/voir/{source_lot_id}",
    )


def make_state(lots=None, pdf_url=None):
    return {
        "original_url": "https://www.bagherawines.auction/en/catalogue/voir/178",
        "auction_id": "baghera_178",
        "currency": "CHF",
        "pdf_url": pdf_url,
        "lots": lots if lots is not None else {},
    }


def html_response(url, body, status=200, meta=None):
    request = Request(url, meta=meta or {})
    return HtmlResponse(url=url, request=request, status=status, body=body.encode("utf-8"), encoding="utf-8")


FLAT_DETAIL_HTML = """
<div class="information_label">Country of origin</div><div>Australia</div>
<div class="information_label">Producer</div><div>Penfolds</div>
<div class="information_label">Vintage</div><div>2003</div>
<div class="information_label">Type</div><div>Red wine</div>
<div class="information_label">Format</div><div>Mganums</div>
<div class="information_label">Quantity</div><div>3</div>
<div class="information_label">Nature</div><div>Wine</div>
<div class="information_label">Area</div><div>South Australia</div>
"""

SPIRITS_DETAIL_HTML = """
<div class="information_label">Country of origin</div><div>Scotland</div>
<div class="information_label">Area</div><div>Highlands</div>
<div class="information_label">Producer</div><div>The Macallan</div>
<div class="information_label">Vintage</div><div>NV</div>
<div class="information_label">Type</div><div>Whisky</div>
<div class="information_label">Format</div><div>Bottle(s)</div>
<div class="information_label">Quantity</div><div>1</div>
<div class="information_label">Nature</div><div>Spirits</div>
<div class="information_label">Capacity</div><div>70cl</div>
"""


class TestBagheraPdfResults(unittest.TestCase):
    def make_spider(self, pdf_text):
        class StubPdfParser:
            def parse(self, body):
                return pdf_text

        spider = BagheraSpider.__new__(BagheraSpider)
        spider.pdf_parser = StubPdfParser()
        return spider

    def test_pdf_prices_are_applied_then_every_lot_page_is_requested(self):
        spider = self.make_spider("\n".join(["Sale results", "1 Domaine Test 1'234", "2 Passed", "4 Chateau Example 12'345.00"]))
        lots = {
            "1": {"lot_item": make_lot_item("1", "1001"), "unit_format": "bottle"},
            "2": {"lot_item": make_lot_item("2", "1002"), "unit_format": "bottle"},
            "4": {"lot_item": make_lot_item("4", "1004"), "unit_format": "bottle"},
        }
        response = Response(
            url="https://example.com/results.pdf",
            body=b"%PDF",
            request=Request("https://example.com/results.pdf", meta={"state": make_state(lots)}),
        )

        requests_out = list(spider.parse_pdf(response))

        self.assertEqual((lots["1"]["lot_item"]["end_price"], lots["4"]["lot_item"]["end_price"]), (1234, 12345))
        self.assertTrue(lots["1"]["lot_item"]["sold"] and lots["4"]["lot_item"]["sold"])
        self.assertNotIn("end_price", lots["2"]["lot_item"])
        self.assertEqual([r.callback.__name__ for r in requests_out], ["parse_lot_page"] * 3)
        self.assertTrue(all(r.dont_filter for r in requests_out))

    def test_failed_pdf_still_requests_lot_pages(self):
        spider = self.make_spider("")
        lots = {"1": {"lot_item": make_lot_item(), "unit_format": "bottle"}}
        response = html_response("https://example.com/results.pdf", "", status=500, meta={"state": make_state(lots)})

        requests_out = list(spider.parse_pdf(response))

        self.assertEqual(len(requests_out), 1)
        self.assertEqual(requests_out[0].callback.__name__, "parse_lot_page")


class TestBagheraLotPages(unittest.TestCase):
    def parse(self, body, lot_item, status=200, unit_format="bottle"):
        spider = BagheraSpider.__new__(BagheraSpider)
        lot = {"lot_item": lot_item, "unit_format": unit_format}
        response = html_response(lot_item["url"], body, status=status, meta={"lot": lot, "sequence_external_id": "1"})
        results = list(spider.parse_lot_page(response))
        lots_out = [r for r in results if isinstance(r, LotItem)]
        details = [r for r in results if isinstance(r, LotDetailItem)]
        return lots_out, details

    def test_flat_layout_fills_region_country_type_and_details(self):
        lots_out, details = self.parse(FLAT_DETAIL_HTML, make_lot_item(lot_name="Penfolds, Grange Bin 95 - 2003"))

        self.assertEqual(len(lots_out), 1)
        lot = lots_out[0]
        self.assertEqual((lot["region"], lot["country"], lot["lot_type"], lot["volume"]), ("South Australia", "Australia", ["Wine"], 4500))
        self.assertEqual(
            (details[0]["lot_producer"], details[0]["vintage"], details[0]["unit_format"], details[0]["wine_colour"]),
            ("Penfolds", "2003", "magnum", "Red wine"),
        )

    def test_spirits_layout_uses_capacity(self):
        lots_out, details = self.parse(SPIRITS_DETAIL_HTML, make_lot_item(lot_name="The Macallan Black Release"))

        self.assertEqual((lots_out[0]["volume"], lots_out[0]["lot_type"], lots_out[0]["country"]), (700, ["Spirits"], "Scotland"))
        self.assertEqual((details[0]["lot_producer"], details[0]["unit_format"]), ("The Macallan", "70cl"))

    def test_country_is_derived_from_region_when_page_has_none(self):
        body = FLAT_DETAIL_HTML.replace('<div class="information_label">Country of origin</div><div>Australia</div>', "")
        body = body.replace("South Australia", "Piedmont")
        lots_out, _ = self.parse(body, make_lot_item())
        self.assertEqual(lots_out[0]["country"], "Italy")

    def test_page_without_details_falls_back_to_listing_data(self):
        lots_out, details = self.parse("<html></html>", make_lot_item(lot_name="Château X - 1990"))

        self.assertEqual(len(lots_out), 1)
        self.assertEqual((details[0]["vintage"], details[0]["unit_format"]), ("1990", "bottle"))

    def test_http_error_falls_back_to_listing_data(self):
        lots_out, details = self.parse("", make_lot_item(lot_name="Château X - 1990"), status=500)

        self.assertEqual(len(lots_out), 1)
        self.assertEqual(details[0]["vintage"], "1990")


class TestBagheraAuctionPageFlow(unittest.TestCase):
    def make_spider(self):
        spider = BagheraSpider.__new__(BagheraSpider)
        spider.baghera_client = BagheraClient()
        spider.auction_client = Mock()
        spider.backfill_auction_ids = set()
        spider.check_auction_exists = Mock(return_value=False)
        spider.parse_auction = Mock(return_value=[])
        return spider

    def test_extract_sale_results_pdf_url_accepts_singular_label(self):
        response = html_response(
            "https://www.bagherawines.auction/en/catalogue/voir/145",
            '<a class="lien-noir" target="_blank" href="https://www.bagherawines.auction/results.pdf">Sale result</a>',
        )
        self.assertEqual(
            self.make_spider().extract_sale_results_pdf_url(response),
            "https://www.bagherawines.auction/results.pdf",
        )

    def test_single_page_auction_without_pdf_requests_lot_pages_and_names_empty_titles(self):
        html = """
        <ul class="infos text-uppercase">
          <li></li><li><span>June 26, 2025 (Europe/Paris)</span></li><li>ONLINE</li><li>sale #99</li>
        </ul>
        <h1>Wine o'clock Geneva #99</h1>
        <select class="form-control" id="change_devise"><option selected>CHF</option></select>
        <div id="liste_lots"><div class="lot_item">
          <p class="numero mb0">1</p>
          <a class="lien-lot" href="https://www.bagherawines.auction/en/lot/voir/52205"></a>
          <h3><span></span></h3>
          <div class="caracteristiques"><table><tbody>
            <tr><td>Magnum(S):</td><td><span>1</span></td></tr>
            <tr><td>Estimate:</td><td><span class="estimation_basse_ori">0</span></td></tr>
            <tr><td></td><td><span class="estimation_haute_ori">0</span></td></tr>
          </tbody></table></div>
        </div></div>
        """
        url = "https://www.bagherawines.auction/en/catalogue/voir/145"
        results = list(self.make_spider().parse_auction_page(html_response(url, html, meta={"original_url": url})))

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].callback.__name__, "parse_lot_page")
        lot_item = results[0].meta["lot"]["lot_item"]
        self.assertEqual((lot_item["lot_name"], lot_item["external_id"]), ("Lot 1", "baghera_145_52205"))


if __name__ == "__main__":
    unittest.main()


def test_pdf_price_with_decimals_and_thousands():
    from wine_spider.helpers.baghera.pdf_extract import extract_lot_part
    assert extract_lot_part('1 Domaine Raveneau, Chablis "Montée de Tonnerre" - 1988 793.00') == "1 793"
    assert extract_lot_part("3 Domaine Raveneau - 2021 1'586.00") == "3 1'586"
    assert extract_lot_part("1 Domaine Ramonet, Chassagne-Montrachet - 2011 439.20") == "1 439"
    assert extract_lot_part("2 Chartreuse coffret Expérience 2010 97.60") == "2 97"
    assert extract_lot_part("4 Domaine X - 2014 610") == "4 610"


CATALOGUE = "https://www.bagherawines.auction/en/catalogue/voir/178"


def listing_response(url, lot_numbers, next_page=None, meta=None):
    lots = "".join(
        f"""<div class="lot_item"><p class="numero mb0">{n}</p>
        <a class="lien-lot" href="https://www.bagherawines.auction/en/lot/voir/{1000 + n}"></a>
        <h3><span>Wine {n} - 2010</span></h3>
        <div class="caracteristiques"><table><tbody>
          <tr><td>Bottle(s):</td><td><span>1</span></td></tr>
          <tr><td>Estimate:</td><td><span class="estimation_basse_ori">100</span></td></tr>
          <tr><td></td><td><span class="estimation_haute_ori">200</span></td></tr>
        </tbody></table></div></div>"""
        for n in lot_numbers
    )
    pager = f'<a href="{CATALOGUE}/{next_page}?search=1#toolbar">{next_page}</a>' if next_page else ""
    request = Request(url, meta=meta or {})
    return HtmlResponse(url=url, request=request, body=f'<div id="liste_lots">{lots}</div>{pager}'.encode(), encoding="utf-8")


class TestBagheraClientUrls(unittest.TestCase):
    def test_listing_url_uses_path_paging_and_array_filters(self):
        client = BagheraClient()
        self.assertEqual(client.get_auction_url(CATALOGUE), f"{CATALOGUE}?search=1")
        self.assertEqual(client.get_auction_url(CATALOGUE + "/3?search=1", page=2), f"{CATALOGUE}/2?search=1")
        self.assertEqual(
            client.get_filtered_auction_url(CATALOGUE, "region", "Piémont", page=2),
            f"{CATALOGUE}/2?search=1&region%5B%5D=Pi%C3%A9mont",
        )

    def test_has_next_page_reads_pager_links(self):
        client = BagheraClient()
        self.assertTrue(client.has_next_page(listing_response(CATALOGUE, [1], next_page=2), 1))
        self.assertFalse(client.has_next_page(listing_response(CATALOGUE, [1], next_page=2), 2))
        self.assertFalse(client.has_next_page(listing_response(CATALOGUE, [1]), 1))

    def test_catalogue_id(self):
        self.assertEqual(BagheraClient.catalogue_id(CATALOGUE + "/2?search=1"), "178")
        self.assertIsNone(BagheraClient.catalogue_id("https://example.com"))


class TestBagheraAuctionInfo(unittest.TestCase):
    def test_auction_id_is_unique_catalogue_based(self):
        from wine_spider.helpers import build_auction_external_id
        self.assertEqual(build_auction_external_id("178"), "baghera_178")
        with self.assertRaises(ValueError):
            build_auction_external_id(None)

    def test_city_comes_from_venue_or_title_not_time_zone(self):
        from wine_spider.helpers import parse_auction_city
        self.assertEqual(parse_auction_city("LIVESTREAMED ONLINE AUCTION, FROM GENEVA", "Kipling #8"), ("Geneva", "Europe"))
        self.assertEqual(parse_auction_city("ONLINE", "Wine o'clock Geneva #99"), ("Geneva", "Europe"))
        self.assertEqual(parse_auction_city("Cuturi Gallery, Singapore", ""), ("Singapore", "Asia"))
        self.assertEqual(parse_auction_city("ONLINE", "Dearest wine"), (None, None))

    def test_parse_auction_ignores_time_zone_for_city(self):
        spider = BagheraSpider.__new__(BagheraSpider)
        html = HtmlResponse(url=CATALOGUE, body=(
            b'<ul class="infos text-uppercase"><li>Room sale</li>'
            b'<li><span>03 July 2024 01:00 PM (Europe/Paris)</span></li>'
            b'<li>LIVESTREAMED ONLINE AUCTION, FROM GENEVA</li><li>sale #Kipling #8</li></ul>'
        ), encoding="utf-8")
        item = next(spider.parse_auction(html.css("ul.infos.text-uppercase"), "Kipling #8", CATALOGUE, "baghera_178"))
        self.assertEqual((item["external_id"], item["city"], item["continent"]), ("baghera_178", "Geneva", "Europe"))


class TestBagheraPagination(unittest.TestCase):
    def make_spider(self):
        spider = BagheraSpider.__new__(BagheraSpider)
        spider.baghera_client = BagheraClient()
        return spider

    def test_listing_follows_every_page_then_requests_lot_pages(self):
        spider, state = self.make_spider(), make_state()
        first = list(spider.handle_listing_page(listing_response(CATALOGUE, [1, 2], next_page=2), state, page=1))
        self.assertEqual(len(first), 1)
        self.assertEqual((first[0].url, first[0].meta["page"]), (f"{CATALOGUE}/2?search=1", 2))

        last = list(spider.handle_listing_page(listing_response(first[0].url, [3]), state, page=2))
        self.assertEqual(sorted(state["lots"]), ["1", "2", "3"])
        self.assertEqual(state["lots"]["3"]["lot_item"]["external_id"], "baghera_178_1003")
        self.assertEqual([r.callback.__name__ for r in last], ["parse_lot_page"] * 3)

    def test_last_listing_page_fetches_results_pdf_first(self):
        spider, state = self.make_spider(), make_state(pdf_url="https://www.bagherawines.auction/r.pdf")
        out = list(spider.handle_listing_page(listing_response(CATALOGUE, [1]), state, page=1))
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0].url, out[0].callback.__name__), ("https://www.bagherawines.auction/r.pdf", "parse_pdf"))
        self.assertIs(out[0].meta["state"], state)


def test_region_to_country_is_accent_and_case_insensitive():
    from wine_spider.helpers import region_to_country
    assert region_to_country("Rhône") == "France"
    assert region_to_country("Vallée Du Rhône") == "France"
    assert region_to_country("Languedoc-Roussillon") == "France"
    assert region_to_country("Piedmont") == "Italy"
    assert region_to_country("Ribera Del Duero") == "Spain"
    assert region_to_country("Cannonau Di Sardegna\xa0") == "Italy"
    # existing mappings keep their values
    assert region_to_country("Highland") == "United Kingdom"
    assert region_to_country("Speyside") == "Scotland"
    assert region_to_country("Saint Pettersburg") == "Russia"
    assert region_to_country("Mix") is None
    assert region_to_country(None) is None


def test_pdf_first_price_line_wins_over_wrapped_lines():
    spider = BagheraSpider.__new__(BagheraSpider)
    lot = LotItem(external_id="baghera_1_10", lot_name="x")
    lots = {"12": {"lot_item": lot}}
    assert spider.apply_pdf_sale_result_line(lots, "12 Domaine X, Meursault - 2005 793.00")
    assert not spider.apply_pdf_sale_result_line(lots, "12 bottles in original wooden case 4'287.00")
    assert lot["end_price"] == 793 and lot["sold"] is True


def test_normalize_vintage_fits_column_and_keeps_meaning():
    from wine_spider.helpers import normalize_baghera_vintage as normalize_vintage
    assert normalize_vintage("2005") == "2005"
    assert normalize_vintage("1960-1965") == "1960-1965"
    assert normalize_vintage("N.V.") == "NV" and normalize_vintage("Non vintage") == "NV"
    assert normalize_vintage("Dist. 1993, bottled in 2004") == "1993"
    assert normalize_vintage("  ") is None and normalize_vintage(None) is None
    assert len(normalize_vintage("Some very long description without a year")) == 20


def test_pdf_price_separator_variants():
    from wine_spider.spiders.baghera import BagheraSpider as S
    price = S.__new__(S).extract_pdf_line_price
    assert price("1 La Tâche 1999 - Domaine de la Romanée-Conti 18 000 CHF") == 18000
    assert price("6 Romanée-Saint-Vivant 1998 - Domaine de la Romanée-Conti 4 320 CHF") == 4320
    assert price("1 Domaine Jean-Yves Bizot, Échézeaux 2003 3 ’ 904") == 3904
    assert price("6 Domaine de la Romanée-Conti, Romanée-Saint-Vivant 2011 8’400") == 8400
    assert price("4 Domaine X - 2014 610") == 610          # year is not glued onto the price
    assert price("7 Penfolds Grange Bin 707 600") == 600   # no currency -> spaces are not separators


def test_pdf_price_ignores_glued_page_footer():
    from wine_spider.spiders.baghera import BagheraSpider as S
    price = S.__new__(S).extract_pdf_line_price
    line = "100 Domaine de la Romanée-Conti, Richebourg 1996 48’000Domaine de la Romanée-Conti,  The secret cellar of an European collector 2018 6"
    assert price(line) == 48000
    assert price("176 La Tâche Vertical from 1992 to 1951 72’000Domaine de la Romanée-Conti, page 6") == 72000
    assert price("12 Six bottles 750ML Bordeaux 1’200") == 1200  # unit "ML" is not a footer


def test_unsold_pdf_lines_mark_lot_unsold_without_price():
    from wine_spider.spiders.baghera import BagheraSpider as S
    spider = S.__new__(S)
    assert spider.extract_pdf_line_price("11 Penfolds, G3 Unsold") is None
    assert spider.extract_pdf_line_price('291 Château Ducru-Beaucaillou, "Celebration" collection - 2016 Unsold') is None
    assert spider.extract_pdf_line_price("296 Croix de Beaucaillou - 2009 6'710.") == 6710
    lot = LotItem(external_id="baghera_1_11", lot_name="Penfolds, G3")
    lots = {"11": {"lot_item": lot}}
    assert not spider.apply_pdf_sale_result_line(lots, "11 Penfolds, G3 Unsold")
    assert lot["sold"] is False and "end_price" not in lot


def test_pdf_formats_seen_across_sales():
    from wine_spider.spiders.baghera import BagheraSpider as S
    from wine_spider.helpers import is_unsold_line
    price = S.__new__(S).extract_pdf_line_price
    assert price("1 Domaine Leroy, Richebourg 2009  134 200,00") == 134200
    assert price("36 Château Latour - 1995 4'270.00A beautiful day") == 4270
    assert price('35 Ensemble of various postcard sets 21.00"Once upon a time… Chartreuse"') == 21
    assert price("24 Romanée-Conti 1994 - Domaine de la Romanée-Conti 216 000 CHFOrigins,") == 216000
    assert price("87 Chartreuse Jaune - Dist. 1953, Bottl. 196611'590.00") == 11590
    assert price("73 Ensemble of posters 2001-2003-2004-2008-202148.80") == 48
    assert price("5 Magnum 1.5L 300") == 300
    for line in ("12 Domaine d’Auvenay – 2003 0", "22 Romanée-Saint-Vivant 1995 0 CHF", "11 Penfolds, G3 Unsold"):
        assert is_unsold_line(line) and price(line) is None


def test_wrapped_result_lines_are_joined():
    from wine_spider.helpers import iter_result_lines
    text = "\n".join([
        "Sale results - page 1",
        '54 Chartreuse Verte & Jaune "VEP" in their original wooden',
        "coffret - Dist. 1953, Bottl. 196634'160.00",
        "55 Chartreuse 2'000.00",
        "sale results - October 08, 2023 BEAU-RIVAGE GENEVA",
    ])
    lines = list(iter_result_lines(text, {"54", "55"}))
    assert lines == [
        '54 Chartreuse Verte & Jaune "VEP" in their original wooden coffret - Dist. 1953, Bottl. 196634\'160.00',
        "55 Chartreuse 2'000.00",
    ]


def test_unsold_glued_to_description():
    from wine_spider.helpers import is_unsold_line
    assert is_unsold_line("137 Penfolds, Grange Bin 95 - Winemakers' Signature CollectionUnsold")


def test_run_together_pdf_text_is_split_into_lots():
    from wine_spider.helpers import iter_result_lines
    from wine_spider.spiders.baghera import BagheraSpider as S
    text = ('RESULT (SGD)1Assortment of Weingut Markus Molitor, 2015Unsold2Winegut Egon Muller, Kabinett - 2015366.00'
            '3Weingut Wittmann, Morstein GG - 2015732.005F.E Trimbach, Clos-Saint-Hune "Riesling"- 19902\'684.00')
    lines = list(iter_result_lines(text, {"1", "2", "3", "5"}))
    price = S.__new__(S).extract_pdf_line_price
    assert [line.split()[0] for line in lines] == ["1", "2", "3", "5"]
    assert [price(line) for line in lines] == [None, 366, 732, 2684]


def test_lot_glued_to_page_header_is_split_off():
    from wine_spider.helpers import iter_result_lines
    from wine_spider.spiders.baghera import BagheraSpider as S
    text = ("297 Bouchard Père & Fils, La Romanée 1976 17’080The ultimate collection\n"
            "sale results — April 18, 2021 Hotel Beau-Rivage, GenevaSale totals are hammer price plus "
            "buyer’s premium and are reported net of applicable taxes and fees.298 Bouchard Père & Fils, "
            "La Romanée 1976 17’080\n299 Bouchard Père & Fils, La Romanée 1976 17’080")
    lines = list(iter_result_lines(text, {"297", "298", "299"}))
    price = S.__new__(S).extract_pdf_line_price
    assert [line.split()[0] for line in lines] == ["297", "298", "299"]
    assert [price(line) for line in lines] == [17080, 17080, 17080]


def test_listing_lot_starts_with_explicit_nulls_so_recrawls_clear_stale_values():
    spider = BagheraSpider.__new__(BagheraSpider)
    spider.baghera_client = BagheraClient()
    state = make_state()
    spider.collect_listing_lots(listing_response(CATALOGUE, [1]), state)
    lot = state["lots"]["1"]["lot_item"]
    for field in ("end_price", "sold", "region", "sub_region", "country", "lot_type"):
        assert field in lot and lot[field] is None


def test_footer_after_unsold_and_trailing_page_marker():
    from wine_spider.helpers import is_unsold_line
    from wine_spider.spiders.baghera import BagheraSpider as S
    price = S.__new__(S).extract_pdf_line_price
    line = '323 Karuizawa, 33 YO Ceramic Bottle - 1960 UnsoldKipling #8 "Sunkissed" sale results - July 03, 2024'
    assert is_unsold_line(line) and price(line) is None
    assert price('26 Domaine Leroy, Nuits-Saint-Georges "Aux Allots" 2014  20 740,00 PAGE 2 OF 2') == 20740
