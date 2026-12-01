"""The "Size" field of a Wineauctioneer lot page: "75cl", "12 x 75cl", "2 x 1.5 Litres", "6 x Full Size"."""
from __future__ import annotations

import re

from wine_spider.helpers.static import VOLUME_IDENTIFIER

_COUNT_RE = re.compile(r"^(\d+)\s*[x*]\s*(.+)$")
_MEASURE_RE = re.compile(
    r"^(\d+(?:\.\d+)?)\s*(ml|cl|l|ltr|ltrs|litres?|liters?)\.?$"
)
_ML_PER = {"ml": 1, "cl": 10}
_EMPTY = {"", "n/a", "na", "none"}


def bottle_size_ml(text: str) -> int | None:
    """Millilitres for one bottle: "75cl" -> 750, "1.5 Litres" -> 1500, "Magnum" -> 1500."""
    text = re.sub(r"\s+", " ", text.strip().lower())
    if text == "full size":
        return 750
    measure = _MEASURE_RE.match(text)
    if measure:
        number, unit = measure.groups()
        return round(float(number) * _ML_PER.get(unit, 1000))
    named = VOLUME_IDENTIFIER.get(text)
    return int(named) if named else None


def parse_size(size: str | None) -> tuple[int, int | None, str] | None:
    """(bottle count, ml per bottle or None, unit format) from the Size field, or None if empty.

    "12 x 75cl" -> (12, 750, "750ml"); "Magnum" -> (1, 1500, "1500ml"); "Odd size" -> (1, None, "odd size").
    """
    text = re.sub(r"\s+", " ", (size or "").strip().lower())
    if text in _EMPTY:
        return None
    count, bottle = 1, text
    counted = _COUNT_RE.match(text)
    if counted:
        count, bottle = int(counted.group(1)), counted.group(2)
    ml = bottle_size_ml(bottle)
    return count, ml, f"{ml}ml" if ml else bottle
