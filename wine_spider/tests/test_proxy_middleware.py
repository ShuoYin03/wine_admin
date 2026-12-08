from unittest.mock import MagicMock

from scrapy.http import HtmlResponse, Request

from shared.proxy import ProxyPool, parse_proxy_list
from wine_spider.middlewares.proxy_middleware import META_KEY, ProxyPoolMiddleware


def make(max_retries=2, max_blocks=50, contexts=None):
    pool = ProxyPool(parse_proxy_list("a:1:u:p b:2:u:p c:3:u:p"), cooldown_seconds=600)
    crawler = MagicMock()
    mw = ProxyPoolMiddleware(pool, crawler, max_retries=max_retries,
                             max_consecutive_blocks=max_blocks, playwright_contexts=contexts)
    spider = MagicMock()
    spider.name = "site"
    return mw, pool, crawler, spider


def resp(req, status):
    return HtmlResponse(url=req.url, status=status, body=b"", request=req)


def test_plain_request_gets_proxy_url():
    mw, _, _, spider = make()
    req = Request("https://example.com")
    mw.process_request(req, spider)
    assert req.meta["proxy"].startswith("http://u:p@")
    assert req.meta[META_KEY].label in {"a:1", "b:2", "c:3"}


def test_playwright_request_gets_context_per_proxy():
    mw, _, _, spider = make(contexts={"wa": {"storage_state": "s.json"}})
    req = Request("https://example.com", meta={"playwright": True, "playwright_context": "wa"})
    mw.process_request(req, spider)
    proxy = req.meta[META_KEY]
    assert req.meta["playwright_context"] == f"wa__proxy_{proxy.label}"
    kwargs = req.meta["playwright_context_kwargs"]
    assert kwargs["storage_state"] == "s.json"
    assert kwargs["proxy"]["server"] == f"http://{proxy.label}"
    assert "proxy" not in req.meta


def test_blocked_response_retries_with_other_proxy():
    mw, pool, _, spider = make()
    req = Request("https://example.com")
    mw.process_request(req, spider)
    first = req.meta[META_KEY]
    retry = mw.process_response(req, resp(req, 406), spider)
    assert isinstance(retry, Request) and retry.dont_filter
    mw.process_request(retry, spider)
    assert retry.meta[META_KEY] != first
    assert pool.available_count("site") == 2


def test_gives_up_after_max_retries():
    mw, _, _, spider = make(max_retries=1)
    req = Request("https://example.com")
    mw.process_request(req, spider)
    retry = mw.process_response(req, resp(req, 429), spider)
    mw.process_request(retry, spider)
    final = mw.process_response(retry, resp(retry, 429), spider)
    assert final.status == 429


def test_ok_response_passes_and_resets_counter():
    mw, _, _, spider = make()
    req = Request("https://example.com")
    mw.process_request(req, spider)
    mw.consecutive_blocks = 5
    out = mw.process_response(req, resp(req, 200), spider)
    assert out.status == 200 and mw.consecutive_blocks == 0


def test_closes_spider_after_consecutive_blocks():
    mw, _, crawler, spider = make(max_blocks=2)
    for _ in range(2):
        req = Request("https://example.com")
        mw.process_request(req, spider)
        mw.process_response(req, resp(req, 406), spider)
    crawler.engine.close_spider.assert_called_once_with(spider, "proxy_pool_blocked")


def test_explicit_proxy_and_skip_are_respected():
    mw, _, _, spider = make()
    req = Request("https://example.com", meta={"proxy": "http://mine:1"})
    mw.process_request(req, spider)
    assert req.meta["proxy"] == "http://mine:1" and META_KEY not in req.meta
    req2 = Request("https://example.com", meta={"proxy_pool_skip": True})
    mw.process_request(req2, spider)
    assert "proxy" not in req2.meta
