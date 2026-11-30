import re
from urllib.parse import urlencode

# The catalogue serves a fixed 50 lots per page at /catalogue/voir/<id>/<page>;
# the old per_page=1000 parameter is ignored.
_PAGE_SUFFIX = re.compile(r"(/voir/\d+)(?:/\d+)?/?$")


class BagheraClient:
    def get_auction_url(self, base_url, page=1, filters=None):
        """Catalogue listing URL for ``page``, optionally narrowed by ``{param: value}`` filters.

        Filters use the site's array form (``region[]=Bordeaux``); the plain form returns
        HTTP 500 or is silently ignored.
        """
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
        """True when the pager links to ``page + 1`` of the same catalogue."""
        pattern = re.compile(rf"/voir/\d+/{page + 1}(?:[?#]|$)")
        return any(pattern.search(href) for href in response.css("a::attr(href)").getall())
