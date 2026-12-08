from scrapy.http import HtmlResponse, Request

from wine_spider.spiders.wineauctioneer import WineAuctioneerSpider

HTML = """<html><body>
<h1 class="page-title">La Rioja Alta 904 2011</h1><div class="mb-1">5047883</div>
<div class="field field--name-field-region-wine"><div class="field__label visually-hidden">Region</div>
<div class="field__item"><a href="/learn/explore-wine/geography/rioja">Rioja</a></div></div>
<div class="field field--name-field-country-wine"><div class="field__label visually-hidden">Flag</div>
<div class="field__item"><a href="/learn/explore-wine/geography/spain">Spain</a></div></div>
<div class="auction-info hstack gap-4"><div><div>11 Sep 2023</div></div></div>
</body></html>"""


def _parse(html):
    url = "https://wineauctioneer.com/wine-lot/5047883/la-rioja-alta-904-2011"
    req = Request(url, meta={"auction_id": "september-2023-auction"})
    resp = HtmlResponse(url=url, body=html.encode(), encoding="utf-8", request=req)
    spider = WineAuctioneerSpider.__new__(WineAuctioneerSpider)
    return next(iter(spider.parse_lot(resp)))


def test_region_and_country_parsed():
    lot = _parse(HTML)
    assert lot["region"] == "Rioja"
    assert lot["country"] == "Spain"


def test_region_and_country_missing_fall_back_to_lwin(monkeypatch):
    from wine_spider.spiders import wineauctioneer

    monkeypatch.setattr(wineauctioneer, "match_lot_info", lambda *a, **k: (None, None, None, None))
    html = HTML.split('<div class="field field--name-field-region-wine">')[0] + '<div class="auction-info hstack gap-4"><div><div>11 Sep 2023</div></div></div></body></html>'
    lot = _parse(html)
    assert lot["region"] is None
    assert lot["country"] is None

    monkeypatch.setattr(wineauctioneer, "match_lot_info", lambda *a, **k: ("X", "Rioja", "Alta", "Spain"))
    lot = _parse(html)
    assert (lot["region"], lot["sub_region"], lot["country"]) == ("Rioja", "Alta", "Spain")


def _price_response(bid_html):
    from scrapy.http import HtmlResponse
    return HtmlResponse(url="https://wineauctioneer.com/wine-lot/1/x", body=f"<html><body>{bid_html}</body></html>".encode(), encoding="utf-8")


def test_parse_hammer_price_from_span():
    from wine_spider.spiders.wineauctioneer import parse_hammer_price
    html = '<div class="bid bid__reserve--met"><div class="bid__current"><div class="bid__stat--text">\n <span aria-label="Hammer price £1,241.00">£1,241.00</span></div></div>' \
           '<span class="bid__stat--text">11</span></div>'
    assert parse_hammer_price(_price_response(html)) == ("GBP", 1241.0)


def test_parse_hammer_price_missing_when_logged_out():
    from wine_spider.spiders.wineauctioneer import parse_hammer_price
    assert parse_hammer_price(_price_response('<span class="bid__stat--text">11</span>')) == (None, None)


def test_normalize_vintage():
    from wine_spider.spiders.wineauctioneer import normalize_vintage
    assert normalize_vintage("Non-Vintage") == "NV"
    assert normalize_vintage(" 1998 ") == "1998"
    assert normalize_vintage(None) is None
