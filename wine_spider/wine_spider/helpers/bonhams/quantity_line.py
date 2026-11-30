"""Bottle counts from the closing line of a Bonhams ``catalogDesc``.

Catalogues up to 2024 put the formats only there, not in the title ("... (12)"):
    "1 dozen bottles owc"        -> [(12, "bottles")]
    "1 dozen & 6 bottles oc"     -> [(18, "bottles")]
    "4 bottles and 1 magnum"     -> [(4, "bottles"), (1, "magnum")]
    "The above 24 bottles"       -> [(24, "bottles")]
"""
import re

from wine_spider.helpers.bonhams.lot_parser import unique_lot_descriptions
from wine_spider.helpers.static import VOLUME_IDENTIFIER

# Measures are not containers: "70 cl. 40% volume" is a bottle size, not 70 items.
_MEASURE_WORDS = {
    "ml", "cl", "l", "lit", "liter", "liters", "litr", "litre", "litres", "litrs", "ltr",
    "oz", "ounces", "gallon", "gallons", "half-gallon", "half-gallons", "pint", "pints",
    "half-pint", "half-pints", "qt", "quart", "quarts",
}
_UNIT_WORDS = sorted(
    (
        unit for unit in VOLUME_IDENTIFIER
        if re.fullmatch(r"[a-z][a-z -]*", unit) and unit not in _MEASURE_WORDS
    ),
    key=len,
    reverse=True,
)
_PART = re.compile(
    rf"(?P<count>\d+)\s+(?:(?P<dozen>dozen)\s+(?:(?P<unit_after_dozen>{'|'.join(map(re.escape, _UNIT_WORDS))})\b)?"
    rf"|(?P<unit>{'|'.join(map(re.escape, _UNIT_WORDS))})\b)",
    re.IGNORECASE,
)
_SEPARATOR = re.compile(r"^\s*(?:&|and|,)?\s*$", re.IGNORECASE)
_LINE_START = re.compile(r"^(?:the above\s+)?\d+\s+(?:dozen\b|[a-z-]+)", re.IGNORECASE)


def _text_lines(catalog_desc):
    text = re.sub(r"<br\s*/?>|</div>|</B>|</I>", "\n", catalog_desc or "", flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return [line.strip() for line in text.splitlines() if line.strip()]


def _parse_line(line):
    text = re.sub(r"(?i)^the above\s+", "", line)
    # "1 jeroboam (5 litres) & 15 bottles": an aside must not end the list
    text = re.sub(r"\s*\([^()]*\)", "", text)
    parts, position, pending_dozen = [], 0, 0
    for match in _PART.finditer(text):
        if not _SEPARATOR.match(text[position:match.start()]):
            break
        position = match.end()
        count = int(match.group("count"))
        if match.group("dozen"):
            unit = match.group("unit_after_dozen")
            if unit:
                parts.append((count * 12, unit.lower()))
            else:  # "1 dozen & 6 bottles": the dozen takes the next part's unit
                pending_dozen += count * 12
            continue
        parts.append((count + pending_dozen, match.group("unit").lower()))
        pending_dozen = 0
    return parts if parts and not pending_dozen else []


_UNIT_PATTERN = "|".join(map(re.escape, _UNIT_WORDS))
# 2005-2012 US catalogues: "2004 Sine Qua Non White, ...,  (2 Bottles);2003 ...,  (3 Half-Bottles)"
_BRACKETED = re.compile(rf"\((\d+)\s+({_UNIT_PATTERN})\)", re.IGNORECASE)
# 2003-2006 titles: "Chateau Clinet 1989 - 2 bottles"
_TITLE_TAIL = re.compile(rf"\s-\s*(\d+)\s+({_UNIT_PATTERN})\s*$", re.IGNORECASE)


def parse_bracketed_quantities(catalog_desc):
    """[(count, unit word)] from every "(n Unit)" group in the catalogue, or []."""
    text = re.sub(r"<[^>]+>", " ", catalog_desc or "")
    return [(int(count), unit.lower()) for count, unit in _BRACKETED.findall(text)]


def parse_title_quantity(title):
    """[(count, unit word)] from a title ending "- n bottles", or []."""
    match = _TITLE_TAIL.search(title or "")
    return [(int(match.group(1)), match.group(2).lower())] if match else []


def parse_lot_quantities(title, catalog_desc):
    """The lot's [(count, unit word)] from whichever catalogue convention it uses, or []."""
    catalog_desc = unique_lot_descriptions(catalog_desc or "")
    return (
        parse_quantity_line(catalog_desc)
        or parse_bracketed_quantities(catalog_desc)
        or parse_title_quantity(title)
        # titles are cut at 50 characters; the catalogue's LotName line holds the full name
        or next(filter(None, map(parse_title_quantity, _text_lines(catalog_desc))), [])
    )


_STATED_SIZE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(ml|cl|litres?|liters?|ltr)\b", re.IGNORECASE)
_ML_PER = {"ml": 1, "cl": 10}


def stated_bottle_size_ml(catalog_desc):
    """The one bottle size the catalogue states ("700ml", "70cl", "1 litre"), or None if none or several."""
    sizes = {
        round(float(number) * _ML_PER.get(unit.lower(), 1000))
        for number, unit in _STATED_SIZE.findall(re.sub(r"<[^>]+>", " ", catalog_desc or ""))
    }
    # "Accompanied by a 50ml miniature": a miniature beside the bottle is not its size
    sizes = {size for size in sizes if size >= 100}
    return sizes.pop() if len(sizes) == 1 else None


_JEROBOAM_STATED = re.compile(
    r"jeroboams?\s*\(\s*(\d+(?:\.\d+)?)\s*(ml|cl|l|litres?|liters?|ltr)\b", re.IGNORECASE
)
_BORDEAUX_APPELLATIONS = re.compile(
    r"\b(?:bordeaux|claret|pauillac|margaux|pomerol|lalande-de-pomerol|graves|pessac|sauternes|barsac|"
    r"m[eé]doc|fronsac|(?:saint|st\.?)[ -](?:[eé]milion|julien|est[eè]phe))\b",
    re.IGNORECASE,
)
_CHAMPAGNE_OR_BURGUNDY = re.compile(
    r"\b(?:champagne|burgundy|bourgogne|c[oô]te d'or|c[oô]te de (?:nuits|beaune)|chablis|beaune|"
    r"nuits|gevrey|chambolle|vosne|meursault|puligny|chassagne|montrachet|corton|pommard|volnay)\b",
    re.IGNORECASE,
)
JEROBOAM_UNITS = ("jeroboam", "jeroboams")


def jeroboam_size_ml(catalog_desc):
    """A jeroboam is 3L in Champagne/Burgundy but 4.5L in Bordeaux.

    The size the catalogue states ("1 jeroboam (5 litres)") wins; otherwise Bordeaux-only
    lots get 4500ml and everything else (Champagne, Burgundy, unknown, mixed) 3000ml.
    """
    text = re.sub(r"<[^>]+>", " ", catalog_desc or "")
    stated = _JEROBOAM_STATED.search(text)
    if stated:
        number, unit = stated.groups()
        return round(float(number) * _ML_PER.get(unit.lower(), 1000))
    if _BORDEAUX_APPELLATIONS.search(text) and not _CHAMPAGNE_OR_BURGUNDY.search(text):
        return 4500
    return 3000


def parse_quantity_line(catalog_desc):
    """[(count, unit word)] from the last line that states the lot's quantity, or []."""
    for line in reversed(_text_lines(catalog_desc)):
        if _LINE_START.match(line):
            parts = _parse_line(line)
            if parts:
                return parts
    return []
