import os
import re
import scrapy
from dateutil import parser
from wine_spider.items import AuctionItem, LotItem, LotDetailItem
from wine_spider.spiders.base_auction_spider import BaseAuctionSpider
from wine_spider.services.baghera_client import BagheraClient
from wine_spider.helpers import (
    extract_year, unit_format_to_volume, convert_to_volume,
    region_to_country, extract_lot_part, is_unsold_line, iter_result_lines,
    build_lot_external_id, build_auction_external_id, parse_auction_city, normalize_baghera_vintage,
)
from wine_spider.exceptions import NoPreDefinedVolumeIdentifierException
from wine_spider.services import PDFParser
from shared.database.auctions_client import AuctionsClient


class BagheraSpider(BaseAuctionSpider):
    """Baghera Wines past auctions.

    Per auction: listing pages (50 lots each) -> results PDF, if published -> every lot's
    detail page in parallel. The detail page carries region, country, producer, vintage,
    type and formats, so no per-filter-value requests are needed.
    """

    name = "baghera_spider"
    allowed_domains = []
    handle_httpstatus_list = [400, 403, 429, 500, 502, 503, 504]

    custom_settings = BaseAuctionSpider.build_custom_settings(
        "baghera.log",
        extra={
            "CONCURRENT_REQUESTS": 32,
            "CONCURRENT_REQUESTS_PER_DOMAIN": 32,
            "AUTOTHROTTLE_TARGET_CONCURRENCY": 24,
        },
    )

    start_urls = [
        "https://www.bagherawines.auction/en/catalogue/archive"
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.baghera_client = BagheraClient()
        self.pdf_parser = PDFParser()
        self.auction_client = AuctionsClient()
        self.backfill_auction_ids = {
            auction_id.strip()
            for auction_id in os.getenv("BACKFILL_AUCTION_IDS", "").split(",")
            if auction_id.strip()
        }

    def parse(self, response):
        for auction_link in response.css("div.col-8 a::attr(href)").getall():
            if self.backfill_auction_ids and self.auction_id_for(auction_link) not in self.backfill_auction_ids:
                continue
            yield scrapy.Request(
                url=self.baghera_client.get_auction_url(auction_link),
                callback=self.parse_auction_page,
                meta={"original_url": auction_link},
            )

    def auction_id_for(self, url):
        return build_auction_external_id(self.baghera_client.catalogue_id(url))

    # ------------------------------------------------------------------ auction + listing
    def parse_auction_page(self, response):
        original_url = response.meta.get("original_url")
        auction_id = self.auction_id_for(original_url or response.url)
        if self.backfill_auction_ids and auction_id not in self.backfill_auction_ids:
            self.logger.debug(f"Auction {auction_id} is not in BACKFILL_AUCTION_IDS. Skipping...")
            return

        if self.check_auction_exists(auction_id, self.auction_client):
            return

        auction_info = response.css("ul.infos.text-uppercase")
        yield from self.parse_auction(auction_info, response.css("h1::text").get().strip(), response.url, auction_id)

        state = {
            "original_url": original_url,
            "auction_id": auction_id,
            "currency": response.css("select.form-control#change_devise option[selected]::text").get(),
            "pdf_url": self.extract_sale_results_pdf_url(response),
            "lots": {},
            "sale_date": self.sale_date(auction_info),
        }
        yield from self.handle_listing_page(response, state, page=1)

    def parse_listing_page(self, response):
        yield from self.handle_listing_page(response, response.meta["state"], response.meta["page"])

    def handle_listing_page(self, response, state, page):
        self.collect_listing_lots(response, state)
        if self.baghera_client.has_next_page(response, page):
            yield scrapy.Request(
                url=self.baghera_client.get_auction_url(state["original_url"], page=page + 1),
                callback=self.parse_listing_page,
                dont_filter=True,
                meta={"state": state, "page": page + 1},
            )
        elif state["pdf_url"]:
            yield scrapy.Request(
                url=state["pdf_url"],
                callback=self.parse_pdf,
                errback=self.parse_pdf_error,
                dont_filter=True,
                meta={"state": state},
            )
        else:
            self.logger.info(f"No sales PDF found for auction at {state['original_url']}.")
            yield from self.lot_detail_requests(state)

    def collect_listing_lots(self, response, state):
        """Add this page's lots to ``state["lots"]`` (base fields; the detail page fills in the rest)."""
        auction_id = state["auction_id"]
        lots = state["lots"]
        currency = state["currency"]
        lot_htmls = response.css("div#liste_lots div.lot_item")
        for lot_html in lot_htmls:
            lot_info_html = lot_html.css("div.caracteristiques table tbody")
            lot_unit_format = lot_info_html.css("tr:nth-child(1) td:nth-child(1)::text").get()

            if "Parcel" in lot_unit_format:
                lot_unit_format = lot_info_html.css("tr:nth-child(2) td:nth-child(1)::text").get()
                lot_unit = int(lot_info_html.css("tr:nth-child(2) td:nth-child(2) span::text").get())
            else:
                lot_unit = int(lot_info_html.css("tr:nth-child(1) td:nth-child(2) span::text").get())

            try:
                lot_unit_format = re.sub(r'\([^)]*\)', '', lot_unit_format).replace(":", "").lower().strip()
            except Exception as e:
                self.logger.error(f"Error processing lot unit format: {e}")
            
            sequence_external_id = lot_html.css("p.numero.mb0::text").get().strip()
            source_lot_id = lot_html.css("a.lien-lot::attr(href)").get().split("/")[-1]
            lot_name = lot_html.css("h3 span::text").get()
            lot_name = lot_name.strip() if lot_name and lot_name.strip() else f"Lot {sequence_external_id}"
            lot_item = LotItem(
                external_id = build_lot_external_id(auction_id, source_lot_id),
                auction_id = auction_id,
                lot_name = lot_name,
                unit = lot_unit,
                original_currency = currency,
                low_estimate = int(lot_info_html.css("tr:nth-last-child(2) span.estimation_basse_ori::text").get().replace(" ", "")),
                high_estimate = int(lot_info_html.css("tr:nth-last-child(1) span.estimation_haute_ori::text").get().replace(" ", "")),
                success = True,
                url = lot_html.css("a.lien-lot::attr(href)").get(),
                # The pipeline only updates fields present on the item, so start every field we
                # derive later from None: a re-crawl then also clears values that are no longer true.
                end_price = None,
                sold = None,
                volume = None,
                lot_type = None,
                region = None,
                sub_region = None,
                country = None,
            )

            try:
                lot_item["volume"] = lot_unit * unit_format_to_volume(lot_unit_format)
            except NoPreDefinedVolumeIdentifierException:
                pass  # e.g. mixed lots; the detail page gives the real formats

            lots[sequence_external_id] = {"lot_item": lot_item, "unit_format": lot_unit_format}

    def extract_sale_results_pdf_url(self, response):
        return response.xpath(
            '//a[contains(concat(" ", normalize-space(@class), " "), " lien-noir ") '
            'and @target="_blank" '
            'and (contains(normalize-space(.), "Sale results") '
            'or contains(normalize-space(.), "Sale result"))]/@href'
        ).get()

    # ------------------------------------------------------------------ results PDF
    def parse_pdf(self, response):
        state = response.meta["state"]
        if response.status >= 400:
            self.logger.warning("Sales PDF returned HTTP %s for %s.", response.status, response.url)
        else:
            text = self.pdf_parser.parse(response.body)
            for line in iter_result_lines(text, set(state["lots"])):
                self.apply_pdf_sale_result_line(state["lots"], line)
            # single-day sales: a lot sold in the PDF was sold on the sale date
            for lot in state["lots"].values():
                if lot.get("lot_item") and lot["lot_item"].get("sold"):
                    lot["lot_item"]["sold_date"] = state.get("sale_date")
        yield from self.lot_detail_requests(state)

    def parse_pdf_error(self, failure):
        self.logger.warning("Sales PDF request failed for %s: %s", failure.request.url, failure.getErrorMessage())
        yield from self.lot_detail_requests(failure.request.meta["state"])

    def extract_pdf_line_price(self, line):
        """Price from a "Sale results" PDF line. These prices include the buyer's premium
        (e.g. 793 = 650 hammer x 1.22) and are stored as-is in ``end_price``."""
        processed_line = extract_lot_part(line)
        if not processed_line:
            return None

        price = processed_line.split(" ", 1)[1]  # may itself contain separators, e.g. "18 000"
        price = re.sub(r"[^\d]", "", price)
        if price.isdigit() and int(price) > 0:
            return int(price)
        return None

    def apply_pdf_sale_result_line(self, lots, line):
        if is_unsold_line(line):
            lot = lots.get(line.split(None, 1)[0])
            lot_item = (lot or {}).get("lot_item")
            if lot_item and not lot_item.get("end_price"):
                lot_item["sold"] = False
            return False

        processed_line = extract_lot_part(line)
        if not processed_line:
            return False

        parts = processed_line.split()
        if len(parts) < 2:
            return False

        sequence_external_id = parts[0]
        if sequence_external_id not in lots:
            self.logger.warning(f"Lot {sequence_external_id} not found in lots dictionary while parsing PDF.")
            return False

        price = self.extract_pdf_line_price(line)
        if not price:
            return False

        lot_item = lots[sequence_external_id].get("lot_item")
        if not lot_item:
            return False
        if lot_item.get("end_price"):
            # Wrapped description lines can start with a number too; the lot's own line comes first.
            self.logger.warning(
                "Ignoring second PDF price %s for lot %s (kept %s).",
                price, sequence_external_id, lot_item["end_price"],
            )
            return False

        lot_item["end_price"] = price
        lot_item["sold"] = True
        return True

    # ------------------------------------------------------------------ lot detail pages
    def lot_detail_requests(self, state):
        """One independent request per lot, so they all run concurrently."""
        for sequence_external_id, lot in state["lots"].items():
            if not lot["lot_item"].get("url"):
                yield from self.listing_only_items(lot)
                continue
            yield scrapy.Request(
                url=lot["lot_item"]["url"],
                callback=self.parse_lot_page,
                errback=self.parse_lot_page_error,
                dont_filter=True,
                meta={"lot": lot, "sequence_external_id": sequence_external_id},
            )

    def parse_lot_page(self, response):
        lot = response.meta["lot"]
        lot_item = lot["lot_item"]
        if response.status >= 400:
            self.logger.warning(
                "Lot page returned HTTP %s for lot %s; using listing data only.",
                response.status, response.meta.get("sequence_external_id"),
            )
            yield from self.listing_only_items(lot)
            return

        lot_detail_items = self.parse_lot_detail_items_from_page(response, lot_item)
        if not lot_detail_items:
            self.logger.warning(
                "No detail fields on lot page for lot %s; using listing data only.",
                response.meta.get("sequence_external_id"),
            )
            yield from self.listing_only_items(lot)
            return

        if lot_item.get("region") and not lot_item.get("country"):
            lot_item["country"] = region_to_country(lot_item["region"])
        yield lot_item
        yield from lot_detail_items

    def parse_lot_page_error(self, failure):
        self.logger.warning("Lot page request failed for %s: %s", failure.request.url, failure.getErrorMessage())
        yield from self.listing_only_items(failure.request.meta["lot"])

    def listing_only_items(self, lot):
        lot_item = lot["lot_item"]
        yield lot_item
        yield LotDetailItem(
            lot_id=lot_item["external_id"],
            vintage=extract_year(lot_item.get("lot_name") or ""),
            unit_format=lot.get("unit_format"),
        )

    def parse_label_value_details(self, response):
        details = {}
        for label_html in response.css(".information_label"):
            label = label_html.xpath("normalize-space(.)").get()
            value = label_html.xpath("normalize-space(following-sibling::*[1])").get()
            if label and value:
                details[label.strip().lower()] = value.strip()
        return details

    def normalize_unit_format(self, unit_format):
        if not unit_format:
            return None
        normalized = re.sub(r'\([^)]*\)', '', unit_format).replace(":", "").lower().strip()
        if normalized in {"mganum", "mganums"}:
            return "magnum"
        return normalized

    def parse_flat_lot_detail_items(self, response, lot_item):
        details = self.parse_label_value_details(response)
        if not details:
            return []

        capacity = self.normalize_unit_format(details.get("capacity"))
        format_label = self.normalize_unit_format(details.get("format"))
        unit_format = capacity or format_label
        quantity_text = details.get("quantity")
        quantity = int(quantity_text) if quantity_text and quantity_text.isdigit() else lot_item.get("unit") or 1

        if unit_format:
            volume_per_unit = convert_to_volume(unit_format)
            if volume_per_unit is None:
                try:
                    volume_per_unit = unit_format_to_volume(unit_format)
                except NoPreDefinedVolumeIdentifierException as e:
                    self.logger.error(e)
            if volume_per_unit is not None:
                lot_item["volume"] = quantity * volume_per_unit

        nature = details.get("nature")
        lot_item["lot_type"] = [nature] if nature else []
        lot_item["region"] = details.get("area")
        lot_item["country"] = details.get("country of origin")
        lot_item["sub_region"] = details.get("subdivision")

        if not any(details.get(key) for key in ("producer", "vintage", "format", "type")):
            return []

        return [
            LotDetailItem(
                lot_id=lot_item["external_id"],
                lot_producer=details.get("producer"),
                vintage=normalize_baghera_vintage(details.get("vintage")),
                unit_format=unit_format,
                wine_colour=details.get("type"),
            )
        ]

    def parse_lot_detail_items_from_page(self, response, lot_item):
        lot_detail_information_section = response.css("span.ecart.style7").get()
        if not lot_detail_information_section:
            return self.parse_flat_lot_detail_items(response, lot_item)

        return self.parse_mixed_lot_detail_items(response, lot_item)

    def parse_mixed_lot_detail_items(self, response, lot_item):
        first_run = True
        lot_detail_items = []
        volume = 0
        lot_type = None
        region = None
        sub_region = None
        country = None
        wine_htmls = response.css("div.row.lot_mixte_item")
        for wine_html in wine_htmls:
            vintage = wine_html.xpath(".//div[@class='information_label' and text()='Vintage']").xpath("following-sibling::*[1]/text()").get()
            producer = wine_html.xpath(".//div[@class='information_label' and text()='Producer']").xpath("following-sibling::*[1]/text()").get()
            format = wine_html.xpath(".//div[@class='information_label' and text()='Format']").xpath("following-sibling::*[1]/text()").get()
            format = re.sub(r'\([^)]*\)', '', format).replace(":", "").lower().strip()
            type = wine_html.xpath(".//div[@class='information_label' and text()='Type']").xpath("following-sibling::*[1]/text()").get()
            quantity = wine_html.xpath(".//div[@class='information_label' and text()='Quantity']").xpath("following-sibling::*[1]/text()").get()

            lot_detail_item = LotDetailItem(
                lot_id=lot_item["external_id"],
                lot_producer=producer,
                vintage=normalize_baghera_vintage(vintage),
                unit_format=format,
                wine_colour=type,
            )

            try:
                volume += int(quantity) * unit_format_to_volume(format)
            except NoPreDefinedVolumeIdentifierException as e:
                self.logger.error(e)

            lot_detail_items.append(lot_detail_item)

            if first_run:
                lot_type = wine_html.xpath(".//div[@class='information_label' and text()='Nature']").xpath("following-sibling::*[1]/text()").get()
                region = wine_html.xpath(".//div[@class='information_label' and text()='Area']").xpath("following-sibling::*[1]/text()").get()
                sub_region = wine_html.xpath(".//div[@class='information_label' and text()='Subdivision']").xpath("following-sibling::*[1]/text()").get()
                country = wine_html.xpath(".//div[@class='information_label' and text()='Country of origin']").xpath("following-sibling::*[1]/text()").get()
                first_run = False

        lot_item["volume"] = volume
        lot_item["lot_type"] = [lot_type] if lot_type else []
        lot_item["region"] = region if region else None
        lot_item["country"] = country if country else None
        lot_item["sub_region"] = sub_region if sub_region else None

        return lot_detail_items

    def sale_date(self, auction_info):
        text = (auction_info.css("li:nth-child(2) span::text").get() or "").strip()
        return parser.parse(text.split(" (")[0].strip()).date() if text else None

    def parse_auction(self, auction_info, auction_title, url, auction_id):
        # li 2: "03 July 2024 01:00 PM (Europe/Paris)" -- the bracket is a time zone, not the venue.
        auction_time_text = auction_info.css("li:nth-child(2) span::text").get().strip()
        auction_time = parser.parse(auction_time_text.split(" (")[0].strip())
        # li 3: venue, e.g. "LIVESTREAMED ONLINE AUCTION, FROM GENEVA", "Singapore", "ONLINE"
        location = auction_info.css("li:nth-child(3)").xpath("normalize-space(.)").get()
        city, continent = parse_auction_city(location, auction_title)

        auction_item = AuctionItem(
            external_id=auction_id,
            auction_title=auction_title,
            auction_house="Baghera",
            city=city,
            continent=continent,
            start_date=auction_time,
            year=auction_time.year,
            quarter=(auction_time.month - 1) // 3 + 1,
            auction_type="PAST",
            url=url,
        )

        yield auction_item
