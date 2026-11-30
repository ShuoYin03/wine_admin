"""Auction- and lot-level field helpers for Baghera catalogue pages."""
import re

# Where Baghera holds (or streams) its sales. The "(Europe/Paris)" next to the date is
# only the time zone, so it must not be used as the location.
KNOWN_CITIES = (
    ("geneva", "Geneva", "Europe"),
    ("genève", "Geneva", "Europe"),
    ("singapore", "Singapore", "Asia"),
    ("hong kong", "Hong Kong", "Asia"),
    ("paris", "Paris", "Europe"),
)


VINTAGE_MAX_LENGTH = 20  # lot_items.vintage is varchar(20)


def normalize_baghera_vintage(text):
    """Vintage as stored: "2005", "1960-1965", "NV"; free text such as
    "Dist. 1993, bottled in 2004" becomes its first year (the distillation/harvest year)."""
    value = " ".join((text or "").split())
    if not value:
        return None
    if re.fullmatch(r"(?i)nv|n\.v\.|non[- ]?vintage|sans mill[ée]sime", value):
        return "NV"
    if len(value) <= VINTAGE_MAX_LENGTH:
        return value
    year = re.search(r"\b(1[6-9]\d{2}|20\d{2})\b", value)
    return year.group(1) if year else value[:VINTAGE_MAX_LENGTH]


def build_auction_external_id(catalogue_id):
    """Stable, globally unique id. Baghera's own "sale #" labels are reused across series."""
    if not catalogue_id:
        raise ValueError("catalogue_id is required to build a Baghera auction external_id")
    return f"baghera_{catalogue_id}"


def parse_auction_city(location, title):
    """(city, continent) from the location line, falling back to the title; (None, None) if unknown."""
    for text in (location, title):
        lowered = (text or "").lower()
        for needle, city, continent in KNOWN_CITIES:
            if needle in lowered:
                return city, continent
    return None, None
