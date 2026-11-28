import pytest

from shared.proxy import ProxyPool, load_proxies, parse_proxy_entry, parse_proxy_list
from shared.proxy import proxy_pool as pp


def test_parse_webshare_format():
    p = parse_proxy_entry("1.2.3.4:6754:user:p@ss")
    assert (p.host, p.port, p.username, p.password) == ("1.2.3.4", 6754, "user", "p@ss")
    assert p.url == "http://user:p%40ss@1.2.3.4:6754"
    assert p.playwright == {"server": "http://1.2.3.4:6754", "username": "user", "password": "p@ss"}
    assert p.label == "1.2.3.4:6754"


def test_parse_url_and_plain_formats():
    assert parse_proxy_entry("socks5://u:p@h:1080").scheme == "socks5"
    assert parse_proxy_entry("h:8080").url == "http://h:8080"
    with pytest.raises(ValueError):
        parse_proxy_entry("bad")


def test_parse_list_skips_invalid_and_dedupes():
    proxies = parse_proxy_list("a:1:u:p\nbad\na:1:u:p, b:2")
    assert [p.label for p in proxies] == ["a:1", "b:2"]


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_pool_sticky_cooldown_is_per_site():
    clock = Clock()
    a, b = parse_proxy_list("a:1 b:2")
    pool = ProxyPool([a, b], cooldown_seconds=60, clock=clock)
    first = pool.get("x")
    assert pool.get("x") == first  # sticky
    pool.mark_bad(first, "x")
    other = pool.get("x")
    assert other != first
    assert pool.available_count("y") == 2  # other site unaffected
    pool.mark_bad(other, "x")
    assert pool.get("x") is None  # all cooling down
    clock.t = 61
    assert pool.get("x") in (a, b)
    assert pool.stats("x")[first.label]["failed"] == 1


def test_load_falls_back_to_cache_then_inline(tmp_path, monkeypatch):
    cache = tmp_path / "proxies.txt"

    def boom(url, timeout=20.0):
        raise ValueError("Invalid download token")

    monkeypatch.setattr(pp, "download_proxy_list", boom)
    assert [p.label for p in load_proxies("http://x", cache, "c:3")] == ["c:3"]
    cache.write_text("d:4:u:p")
    assert [p.label for p in load_proxies("http://x", cache, "c:3")] == ["d:4"]


def test_download_writes_cache(tmp_path, monkeypatch):
    cache = tmp_path / "sub" / "proxies.txt"
    monkeypatch.setattr(pp, "download_proxy_list", lambda url, timeout=20.0: parse_proxy_list("e:5:u:p"))
    assert [p.label for p in load_proxies("http://x", cache, "")] == ["e:5"]
    assert "e:5" in cache.read_text()


def test_download_rejects_json_error(monkeypatch):
    class R:
        text = '{"download_token":[{"message":"Invalid download token"}]}'
        def raise_for_status(self):
            pass
    monkeypatch.setattr(pp.requests, "get", lambda *a, **k: R())
    with pytest.raises(ValueError):
        pp.download_proxy_list("http://x")
