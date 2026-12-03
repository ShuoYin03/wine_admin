"""Christie's results calendar (/en/results/YYYY/MM?category=14), a Next.js page whose sale
cards are in the streamed `self.__next_f.push([1, "..."])` payload."""
from __future__ import annotations

import json
import re

_JSON_STRING = r'"(?:[^"\\]|\\.)*"'
_CHUNK_RE = re.compile(rf'self\.__next_f\.push\(\[1,({_JSON_STRING})\]\)', re.S)
_CARD_SPLIT = '"data-qa":"calendar-auction-card"'
_URL_RE = re.compile(rf'"auctionUrl":({_JSON_STRING})')
_TITLE_RE = re.compile(rf'"primaryTitle":({_JSON_STRING})')
_META_RE = re.compile(r'"followAnalyticsMetadata":(\{[^{}]*\})')


def _payload(html: str) -> str:
    return "".join(json.loads(chunk) for chunk in _CHUNK_RE.findall(html))


def _sale_url(path: str, sale_id: str, sale_number: str) -> str:
    if "onlineonly" in path:
        return f"https://onlineonly.christies.com/sso?SaleID={sale_id}&SaleNumber={sale_number}"
    return f"https://www.christies.com/en/auction/auction-{sale_id}"


def parse_results_cards(html: str) -> list[dict] | None:
    """One dict per sale card; None when the page has no calendar payload at all."""
    payload = _payload(html)
    if "calendar-auction-card" not in payload and '"monthGroups"' not in payload:
        return None
    cards = {}
    for segment in payload.split(_CARD_SPLIT)[1:]:
        url, title, meta = _URL_RE.search(segment), _TITLE_RE.search(segment), _META_RE.search(segment)
        if not (url and meta):
            continue
        meta = json.loads(meta.group(1))
        sale_id, sale_number = meta.get("saleId"), meta.get("saleNumber")
        cards[sale_id] = {
            "sale_id": sale_id,
            "sale_number": sale_number,
            "title": json.loads(title.group(1)).strip() if title else None,
            "location": meta.get("location"),
            "start_date": meta.get("startDate"),
            "end_date": meta.get("endDate"),
            "url": _sale_url(json.loads(url.group(1)), sale_id, sale_number),
        }
    return list(cards.values())
