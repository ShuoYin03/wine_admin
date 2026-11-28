from scrapy import Request

from wine_spider.middlewares.curl_cffi_middleware import CurlCffiDownloadMiddleware


class FakeHeaders:
    def __init__(self, items):
        self._items = items

    def multi_items(self):
        return list(self._items)


class FakeResponse:
    url = "https://example.com/final"
    status_code = 200
    content = b"<html><body>ok</body></html>"
    encoding = "utf-8"
    headers = FakeHeaders([
        ("Content-Type", "text/html"),
        ("Content-Encoding", "br"),
        ("Set-Cookie", "a=1"),
        ("Set-Cookie", "b=2"),
    ])


def test_build_headers_drops_fingerprint_headers_and_keeps_cookies():
    request = Request(
        "https://example.com",
        headers={"User-Agent": "x", "sec-ch-ua": "y", "Referer": "https://example.com/r", "Cookie": "s=1"},
    )
    headers = CurlCffiDownloadMiddleware().build_headers(request)
    lowered = {k.lower(): v for k, v in headers.items()}
    assert "user-agent" not in lowered and "sec-ch-ua" not in lowered
    assert lowered["referer"] == "https://example.com/r"
    assert lowered["cookie"] == "s=1"


def test_download_passes_proxy_and_converts_response():
    mw = CurlCffiDownloadMiddleware(impersonate="chrome")
    calls = {}

    def fake_request(method, url, **kwargs):
        calls.update(kwargs, method=method, url=url)
        return FakeResponse()

    mw.request_func = fake_request
    request = Request("https://example.com", meta={"curl_cffi": True, "proxy": "http://h:1"})
    response = mw._download(request)

    assert calls["impersonate"] == "chrome"
    assert calls["proxies"] == {"http": "http://h:1", "https": "http://h:1"}
    assert response.status == 200 and response.text.endswith("ok</body></html>")
    assert b"Content-Encoding" not in response.headers
    assert response.headers.getlist("Set-Cookie") == [b"a=1", b"b=2"]


def test_ignores_requests_without_flag_or_with_playwright():
    assert not CurlCffiDownloadMiddleware.wants(Request("https://example.com"))
    assert not CurlCffiDownloadMiddleware.wants(Request("https://example.com", meta={"curl_cffi": True, "playwright": True}))
    assert CurlCffiDownloadMiddleware.wants(Request("https://example.com", meta={"curl_cffi": True}))


def test_paces_requests_and_counts_blocks():
    mw = CurlCffiDownloadMiddleware(delay=2.0, max_consecutive_blocks=2)
    slept = []
    mw.sleep = slept.append
    resp = FakeResponse()
    mw.request_func = lambda *a, **k: resp
    mw._download(Request("https://example.com", meta={"curl_cffi": True}))
    mw._download(Request("https://example.com", meta={"curl_cffi": True}))
    assert len(slept) == 1 and 0.9 <= slept[0] <= 3.1

    mw._track_block(403)
    assert mw.consecutive_blocks == 1 and not mw.closing
    mw._track_block(200)
    assert mw.consecutive_blocks == 0
    mw._track_block(406)
    mw._track_block(406)
    assert mw.closing


def _rotating_mw(tmp_path, statuses):
    from shared.proxy import Proxy
    from shared.proxy.browser_warmup import WarmSession, WarmSessionStore
    from wine_spider.middlewares.curl_cffi_middleware import ExitRotator

    proxies = [Proxy("10.0.0.1", 1, "u", "p"), Proxy("10.0.0.2", 2, "u", "p")]
    store = WarmSessionStore("t", path=tmp_path / "w.json")
    mw = CurlCffiDownloadMiddleware(
        rotator=ExitRotator(proxies), store=store, warmup_url="https://x", exit_cooldown=60,
    )
    warmed = []
    mw.warm_func = lambda proxy, *a, **k: warmed.append(proxy.label) or WarmSession(
        cookies={"bunny_shield": "B-" + proxy.label, "other": "o"}, user_agent="UA-" + proxy.label)
    calls = []

    class Resp(FakeResponse):
        def __init__(self, status):
            self.status_code = status
            self.headers = FakeHeaders([("Set-Cookie", "bunny_shield=NEW; Path=/"), ("Set-Cookie", "SESS=keep")])

    seq = iter(statuses)

    def fake_request(method, url, **kw):
        calls.append(kw)
        return Resp(next(seq))

    mw.request_func = fake_request
    return mw, warmed, calls, store


def test_rotation_uses_per_exit_session_and_keeps_login_cookie(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [200])
    req = Request("https://x/lot", headers={"Cookie": "SESS=login; bunny_shield=stale"}, meta={"curl_cffi": True})
    resp = mw._download(req)
    sent = calls[0]
    label = warmed[0]
    assert sent["proxies"]["https"].endswith(label)
    assert f"bunny_shield=B-{label}" in sent["headers"]["Cookie"]
    assert "SESS=login" in sent["headers"]["Cookie"] and "stale" not in sent["headers"]["Cookie"]
    assert sent["headers"]["User-Agent"] == "UA-" + label
    # challenge cookie kept per exit, not leaked into Scrapy's jar
    assert resp.headers.getlist("Set-Cookie") == [b"SESS=keep"]
    assert store.get(label).cookies["bunny_shield"] == "NEW"


def test_block_invalidates_session_and_switches_exit(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [403, 200])
    resp = mw._download(Request("https://x/lot", meta={"curl_cffi": True}))
    assert resp.status == 200
    first, second = warmed
    assert first != second
    assert store.get(first) is None
    assert any(e.cooldown_until > 0 for e in mw.rotator.exits if e.label == first)


def test_cleared_and_unprefixed_bunny_cookies(tmp_path):
    from shared.proxy.browser_warmup import WarmSession, WarmSessionStore
    store = WarmSessionStore("t", path=tmp_path / "w.json")
    store.put("a", WarmSession(cookies={"bunny_shield_bd_1": "x", "bunny_shield": "k"}, user_agent="UA"))
    store.update_cookies("a", {"bunny_shield_bd_1": "", "bunny_shield": "k2"})
    assert store.get("a").cookies == {"bunny_shield": "k2"}
    mw = CurlCffiDownloadMiddleware()
    assert mw._is_challenge_cookie("bunnyshield_bd") and mw._is_challenge_cookie("bunny_shield_id_1")
    assert not mw._is_challenge_cookie("SESSabc")


def test_failed_warmups_back_off_exponentially(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [200])
    mw.max_attempts = 1
    mw.exit_cooldown = 30
    mw.warm_func = lambda *a, **k: None
    for expected in (30, 60, 120):
        for e in mw.rotator.exits:
            e.cooldown_until = 0
        try:
            mw._download(Request("https://x/lot", meta={"curl_cffi": True}))
        except IOError:
            pass
    assert max(mw._warm_failures.values()) >= 2


def test_on_demand_warmup_only_after_challenge(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [200, 403, 200])
    mw.warmup_on_demand = True
    mw.exit_cooldown = 0
    mw.rotator.exits = mw.rotator.exits[:1]
    mw._download(Request("https://x/a", meta={"curl_cffi": True}))
    assert warmed == []  # no Chrome while the site lets us through
    mw._download(Request("https://x/b", meta={"curl_cffi": True}))
    assert warmed == ["10.0.0.1:1"]  # challenged once -> warmed -> retried
    assert len(calls) == 3


def test_plain_403_is_not_a_block_when_markers_set(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [403])
    mw.block_markers = (b"Establishing a secure connection",)
    resp = mw._download(Request("https://x/lots?page=16", meta={"curl_cffi": True}))
    assert resp.status == 403 and len(calls) == 1  # handed to the spider, no retry/rewarm
    assert mw.consecutive_blocks == 0


def test_bunny_pow_difficulty_check_and_extract():
    from shared.proxy import bunny_pow
    assert bunny_pow.meets_difficulty(bytes.fromhex("00" + "ff" * 31))
    assert not bunny_pow.meets_difficulty(bytes.fromhex("01" + "00" * 31))
    assert not bunny_pow.meets_difficulty(bytes.fromhex("10" + "00" * 31))
    assert bunny_pow.extract_pow(b'<body data-pow="u#c#1#s">') == "u#c#1#s"
    assert bunny_pow.extract_pow(b"<html>real page</html>") is None
    nonce = bunny_pow.solve("salt1234salt1234#chal", max_nonce=5000)
    assert nonce is not None and bunny_pow.meets_difficulty(bunny_pow.pow_hash("salt1234salt1234", "chal", nonce))


def test_challenge_is_solved_with_pow_instead_of_chrome(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [200])
    mw.pow_solve = True
    mw.warmup_on_demand = True
    mw.block_markers = (b"bunny-shield",)
    mw.rotator.exits = mw.rotator.exits[:1]
    mw.pow_solver = lambda pow_value: 7
    sent = []

    class R:
        def __init__(self, status, body=b"ok", cookies=()):
            self.status_code, self.content, self.url, self.encoding = status, body, "https://x/lot", "utf-8"
            self.headers = FakeHeaders([("Set-Cookie", c) for c in cookies])

    replies = iter([
        R(403, b'<script src="/.bunny-shield/x.js"></script><body data-pow="u#c#9#s">', ["bunny_shield_id_1=ID; Path=/"]),
        R(200, b"", ["bunny_shield=PASS; Path=/"]),  # verify-pow
        R(200, b"<html>lot</html>"),
    ])

    def fake_request(method, url, **kw):
        sent.append((method, url, kw["headers"]))
        return next(replies)

    mw.request_func = fake_request
    resp = mw._download(Request("https://x/lot", meta={"curl_cffi": True}))
    assert resp.status == 200 and warmed == []  # no Chrome
    method, url, headers = sent[1]
    assert (method, url) == ("POST", "https://x/.bunny-shield/verify-pow")
    assert headers["BunnyShield-Challenge-Response"] == "u#c#9#s#7"
    assert "bunny_shield_id_1=ID" in headers["Cookie"]
    assert "bunny_shield=PASS" in sent[2][2]["Cookie"]
    assert mw.consecutive_blocks == 0


def test_failed_pow_benches_exit_and_switches(tmp_path):
    mw, warmed, calls, store = _rotating_mw(tmp_path, [403, 200])
    mw.pow_solve = True
    mw.warmup_on_demand = True
    mw.block_markers = (b"bunny-shield",)
    mw.pow_solver = lambda pow_value: None  # unsolvable / verify fails
    sent = []

    class R:
        def __init__(self, status, body):
            self.status_code, self.content, self.url, self.encoding = status, body, "https://x/lot", "utf-8"
            self.headers = FakeHeaders([])

    replies = iter([R(403, b'/.bunny-shield/ data-pow="u#c#9#s"'), R(200, b"<html>lot</html>")])
    mw.request_func = lambda method, url, **kw: sent.append(kw.get("proxies")) or next(replies)
    resp = mw._download(Request("https://x/lot", meta={"curl_cffi": True}))
    assert resp.status == 200 and warmed == []  # no Chrome fallback
    assert sent[0] != sent[1]  # switched to the other exit
    benched = [e for e in mw.rotator.exits if e.cooldown_until > 0]
    assert len(benched) == 1 and benched[0].cooldown_until - mw.rotator.clock() > 500


def test_direct_slots_run_in_parallel_with_one_label():
    from wine_spider.middlewares.curl_cffi_middleware import ExitRotator
    rot = ExitRotator([], include_direct=True, direct_slots=3)
    got = [rot.acquire(timeout=0.1) for _ in range(3)]
    assert all(got) and {e.label for e in got} == {"direct"}
    assert rot.acquire(timeout=0.05) is None  # all three busy
