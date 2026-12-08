import datetime

from scrapy.http import HtmlResponse

from wine_spider.spiders.baghera import BagheraSpider


def test_sale_date_from_auction_info():
    html = '<ul class="infos text-uppercase"><li>x</li><li><span>03 July 2024 01:00 PM (Europe/Paris)</span></li></ul>'
    response = HtmlResponse(url="https://x", body=html.encode(), encoding="utf-8")
    spider = BagheraSpider.__new__(BagheraSpider)
    assert spider.sale_date(response.css("ul.infos")) == datetime.date(2024, 7, 3)
