import re
from urllib.parse import urlencode

_PAGE_SUFFIX = re.compile(r"(/voir/\d+)(?:/\d+)?/?$")


class BagheraClient:
    def get_auction_url(self, base_url, page=1, filters=None):
        base = _PAGE_SUFFIX.sub(r"\1", base_url.split("?", 1)[0].split("#", 1)[0])
        if page > 1:
            base = f"{base}/{page}"
        params = [("search", "1")]
        params += [(f"{name}[]", value) for name, value in (filters or {}).items()]
        return f"{base}?{urlencode(params)}"

    def get_filtered_auction_url(self, base_url, filter_name, data, page=1):
        return self.get_auction_url(base_url, page=page, filters={filter_name: data})

    @staticmethod
    def catalogue_id(url):
        match = re.search(r"/voir/(\d+)", url or "")
        return match.group(1) if match else None

    @staticmethod
    def has_next_page(response, page):
        pattern = re.compile(rf"/voir/\d+/{page + 1}(?:[?#]|$)")
        return any(pattern.search(href) for href in response.css("a::attr(href)").getall())
