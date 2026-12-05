from wine_spider.services.steinfels_client import category_regions
import os
import scrapy
from shared.database.auctions_client import AuctionsClient
from wine_spider.spiders.base_auction_spider import BaseAuctionSpider
from wine_spider.services.steinfels_client import SteinfelsClient


class SteinfelsSpider(BaseAuctionSpider):
    name = "steinfels_spider"
    allowed_domains = [
        "auktionen.steinfelsweine.ch"
    ]

    custom_settings = BaseAuctionSpider.build_custom_settings(
        "steinfels.log",
        extra={
            # "JOBDIR": "wine_spider/crawl_state/steinfels",
        },
    )

    custom_headers = {
        "X-API-Version": "2.3",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.steinfels_client = SteinfelsClient()
        self.auction_client = AuctionsClient()
        self.backfill_auction_ids = {
            auction_id.strip()
            for auction_id in os.getenv("BACKFILL_AUCTION_IDS", "").split(",")
            if auction_id.strip()
        }

    def start_requests(self):
        yield scrapy.Request(
            url=self.steinfels_client.auction_api_url,
            headers=self.custom_headers,
            callback=self.parse
        )

    def parse(self, response):
        auctions, auction_catalog_ids = self.steinfels_client.parse_auction_api_response(response.json())
        for i in range(len(auctions)):
            auction = auctions[i]
            auction_catalog_id = auction_catalog_ids[i]
            if self.backfill_auction_ids and auction["external_id"] not in self.backfill_auction_ids:
                self.logger.debug(f"Auction {auction['external_id']} is not in BACKFILL_AUCTION_IDS. Skipping...")
                continue

            if self.should_skip_existing_auction(auction["external_id"], self.auction_client):
                continue

            yield auction

            yield scrapy.Request(
                url=self.steinfels_client.get_category_api_url(auction['url'].split('=')[-1]),
                headers=self.custom_headers,
                callback=self.parse_categories,
                meta={
                    'auction_catalog_id': auction_catalog_id,
                    'lot_catalog_id': auction['url'].split('=')[-1],
                }
            )

    def parse_categories(self, response):
        auction_catalog_id = response.meta.get('auction_catalog_id')
        yield scrapy.Request(
            url=self.steinfels_client.get_lot_api_url(response.meta.get('lot_catalog_id')),
            headers=self.custom_headers,
            callback=self.parse_lots,
            meta={
                'auction_catalog_id': auction_catalog_id,
                'regions': category_regions(response.json()),
            }
        )

    def parse_lots(self, response):
        auction_catalog_id = response.meta.get('auction_catalog_id')
        current_page = response.meta.get('page', 1)

        results = self.steinfels_client.parse_lot_api_response(
            response=response.json(),
            auction_catalog_id=auction_catalog_id,
            url=response.url,
            regions=response.meta.get('regions'),
        )

        for result in results:
            yield result[0]

            for lot_detail_item in result[1]:
                yield lot_detail_item

        if results:
            yield scrapy.Request(
                url=self.steinfels_client.get_lot_api_url(auction_catalog_id, page=current_page + 1),
                headers=self.custom_headers,
                callback=self.parse_lots,
                meta={
                    'auction_catalog_id': auction_catalog_id,
                    'regions': response.meta.get('regions'),
                    'page': current_page + 1
                }
            )
