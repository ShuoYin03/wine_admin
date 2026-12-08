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
    text = re.sub(r"\s+", " ", (size or "").strip().lower())
    if text in _EMPTY:
        return None
    count, bottle = 1, text
    counted = _COUNT_RE.match(text)
    if counted:
        count, bottle = int(counted.group(1)), counted.group(2)
    ml = bottle_size_ml(bottle)
    return count, ml, f"{ml}ml" if ml else bottle
