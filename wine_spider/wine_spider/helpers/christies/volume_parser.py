import re
from wine_spider.exceptions import UnknownWineVolumeFormatException
from ..static import VOLUME_IDENTIFIER

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}


def normalize_quantity_text(title: str) -> str:
    """Rewrite Christie's quantity phrasings into "<qty> <size><unit> ..." form.

    "Six 700ml bottles" -> "6 700ml bottles", "4x70 cl" -> "4 70cl",
    "Above12 bottles" -> "12 bottles", "1x9L salmanazar" -> "1 9l salmanazar".
    """
    title = title.strip().lower()
    title = re.sub(r"\babove\s*(?=\d)", "", title)
    title = re.sub(
        r"\b(" + "|".join(NUMBER_WORDS) + r")\b",
        lambda m: str(NUMBER_WORDS[m.group(1)]),
        title,
    )
    title = re.sub(r"\b(\d+)\s*x\s*(?=\d)", r"\1 ", title)
    title = re.sub(r"(\d(?:\.\d+)?)\s+(cl|ml|l)\b", r"\1\2", title)
    return title


def parse_qty_and_unit_from_secondary_title(title: str):
    title = normalize_quantity_text(title)
    default_unit = 'bottle'

    qty_match = re.search(r"\b(\d+)\b", title)
    if not qty_match and re.search(r"\bper lot\b", title) and any(
        re.search(rf"\b{re.escape(k)}\b", title) for k in VOLUME_IDENTIFIER
    ):
        # "magnum per lot": one container, no number written
        title = "1 " + title
        qty_match = re.search(r"\b(\d+)\b", title)
    if not qty_match:
        raise UnknownWineVolumeFormatException(title)
    qty = int(qty_match.group(1))
    # "1 dozen bottles per lot" means 12 bottles, not 1.
    if re.search(rf"\b{qty}\s+dozen\b", title):
        qty *= 12

    candidates = []

    m = re.search(r'\((.*?)\)', title)
    if m:
        candidates.append(m.group(1).strip())

    m2 = re.search(r'(\d+(?:\.\d+)?)(cl|ml|l|oz)', title)
    if m2:
        candidates.append(m2.group(0).strip())

    for unit_key in VOLUME_IDENTIFIER:
        if unit_key in title:
            candidates.append(unit_key)

    for c in candidates:
        c = c.replace(" ", "").replace("-", "").lower()

        m = re.match(r'(\d+(?:\.\d+)?)([a-z]+)', c)
        if m:
            num = float(m.group(1))
            unit = m.group(2)
            if unit in VOLUME_IDENTIFIER:
                single_volume = num * VOLUME_IDENTIFIER[unit]
                volume = qty * single_volume
                return volume, qty

        if c in VOLUME_IDENTIFIER:
            volume = qty * VOLUME_IDENTIFIER[c]
            return volume, qty

    volume = qty * VOLUME_IDENTIFIER[default_unit]
    return volume, qty

# print(parse_qty_and_unit_from_secondary_title("3 Double-Magnums (300cl) per lot"))