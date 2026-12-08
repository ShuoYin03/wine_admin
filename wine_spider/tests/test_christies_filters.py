from wine_spider.spiders.christies import ChristiesSpider


def _apply(*filters):
    spider = ChristiesSpider.__new__(ChristiesSpider)
    lot_item = {"region": None, "country": None}
    info = {"lot_producer": [], "wine_colour": [], "unit_format": []}
    for f in filters:
        spider.add_data(f, lot_item, info)
    return lot_item, info


def test_filter_values_are_url_decoded():
    _, info = _apply("CoaArtists{Ch%c3%a2teau+d%27Yquem}", "CoaArtists{Sine+Qua+Non}")
    assert info["lot_producer"] == ["Château d'Yquem", "Sine Qua Non"]


def test_origin_country_goes_to_country_not_region():
    lot_item, _ = _apply("CoaOrigins{France}", "CoaOrigins{Bordeaux}")
    assert lot_item == {"region": "Bordeaux", "country": "France"}
    lot_item, _ = _apply("CoaOrigins{Bordeaux}", "CoaOrigins{France}")
    assert lot_item == {"region": "Bordeaux", "country": "France"}


def test_country_from_region_when_origin_names_no_country():
    lot_item, _ = _apply("CoaOrigins{Cote+de+Nuits}", "CoaOrigins{Burgundy}")
    assert lot_item == {"region": "Burgundy", "country": "France"}
    lot_item, _ = _apply("CoaOrigins{USA}")
    assert lot_item == {"region": None, "country": "United States"}


def test_filter_retries_back_off():
    from wine_spider.spiders.christies import filter_retry_delay

    assert [filter_retry_delay(n) for n in range(0, 7)] == [0, 30, 60, 120, 240, 480, 600]


def test_retry_request_carries_its_delay():
    spider = ChristiesSpider.__new__(ChristiesSpider)
    spider.client = type("C", (), {"lots_query": staticmethod(lambda *a, **k: "https://example.test/q")})()
    (request,) = spider.yield_request(False, "1#2", 1, 2, [], "Producer{X}", {}, None, filter_retry_count=2)
    assert request.meta["delay_seconds"] == 60
    assert request.dont_filter


def test_delay_middleware_waits_without_blocking():
    import asyncio, time
    import scrapy
    from wine_spider.middlewares.request_delay_middleware import RequestDelayMiddleware

    mw = RequestDelayMiddleware()
    requests = [scrapy.Request("https://example.test", meta={"delay_seconds": 0.2}) for _ in range(5)]

    async def run_all():
        await asyncio.gather(*(mw.process_request(r) for r in requests))

    start = time.monotonic()
    asyncio.run(run_all())
    assert time.monotonic() - start < 0.5
