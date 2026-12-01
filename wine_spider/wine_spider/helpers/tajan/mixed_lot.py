"""Split a Tajan mixed lot ("Ensemble de 8 bouteilles 6 bouteilles X 2009 2 bouteilles Y 2010")
into one text per wine, so each wine gets its own producer and vintage."""
from __future__ import annotations

import re

_NUMBER = r"(?:\d+|un|une|deux|trois|quatre|cinq|six|douze)"
_CONTAINER = (
    r"(?:demi-bouteilles?|demi\s+bouteilles?|demies?|bouteilles?|bouteiles?|btlles?|btles?|btls?|"
    r"magnums?|double[s]?-magnums?|j[ée]roboams?|r[ée]hoboams?|mathusalems?|imp[ée]riales?|"
    r"flacons?|fillettes?|clavelins?|pots?)"
)
_QUANTITY = rf"{_NUMBER}\s+{_CONTAINER}"
# "Ensemble de 10 bouteilles et 2 demi-bouteilles :" -- the header only states the total
_HEADER_RE = re.compile(
    rf"^\s*(?:ensemble|lot)\s+de\s+{_QUANTITY}(?:\s*(?:,|et|&)\s*{_QUANTITY})*\s*:?\s*",
    re.IGNORECASE,
)
# a component starts at "6 bouteilles", optionally followed by a stated size "de 50 cL"
_COMPONENT_START_RE = re.compile(
    rf"(?<![\w-]){_QUANTITY}(?:\s+de\s+\d+(?:[.,]\d+)?\s*cl)?\s+",
    re.IGNORECASE,
)
_VINTAGE_RE = re.compile(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)")


def is_mixed_lot(description: str | None) -> bool:
    return bool(_HEADER_RE.match(description or ""))


def split_components(description: str | None) -> list[str]:
    """One text per wine of a mixed lot; [] when the lot is not mixed or lists no wines.

    "Ensemble de 2 bouteilles 1 bouteille Château A 1989 1 bouteille Château B 1990"
    -> ["Château A 1989", "Château B 1990"]
    """
    header = _HEADER_RE.match(description or "")
    if not header:
        return []
    body = description[header.end():]
    starts = list(_COMPONENT_START_RE.finditer(body))
    if not starts:
        body = body.strip(" ,;:")
        return [body] if re.search(r"[A-Za-zÀ-ÿ]{3}", body) else []
    components = []
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(body)
        text = re.sub(r"\s+", " ", body[start.end():end]).strip(" ,;:")
        # "1 bouteille X et 1 demie Y": a trailing "et" belongs to the next component
        text = re.sub(r"\s+(?:et|&)$", "", text, flags=re.IGNORECASE)
        if re.search(r"[A-Za-zÀ-ÿ]{3}", text):
            components.append(text)
    return components


def component_vintage(component: str) -> str | None:
    match = _VINTAGE_RE.search(component)
    return match.group(0) if match else None


# Tajan writes the appellation or wine in capitals and the producer in mixed case:
# "VOLNAY, 1° cru Les Angles, Lucien Boillot 2006", "Château LES GRAVIERES, Grand cru Saint-Emilion".
_ESTATE_RE = re.compile(
    r"(?<![\w])(?:Ch[aâ]teau|CH[AÂ]TEAU|Ch\.|CH\.|Domaine|DOMAINE|Dom\.|Clos|Maison|Hospices)\s+"
    r"(?:(?:de|du|des|d['’]|la|le|les|l['’])\s*)?"
    r"[A-ZÀ-Þ0-9'’\-\.]{2,}(?![a-zà-ÿ])"
    r"(?:\s+(?:(?:de|du|des|d['’]|la|le|les|l['’]|et|&)(?=\s)|[A-ZÀ-Þ0-9'’\-\.]{2,}(?![a-zà-ÿ])))*",
)
_NOT_PRODUCER_RE = re.compile(
    r"^(?:\d|[\"“«(])|\b(?:cru|crus|blanc|rouge|ros[ée]|villages?|brut|sec|demi-sec|ans|years?|"
    r"v\.?s\.?o\.?p|x\.?o|hors\s+d.[âa]ge|r[ée]serve\s+sp[ée]ciale|mill[ée]sim[ée]|cuv[ée]e)\b",
    re.IGNORECASE,
)
# "BAS-ARMAGNAC, Hors d'Âge Château de Laubade": an estate written in mixed case
_MIXED_ESTATE_RE = re.compile(
    r"(?<![\w])(?:Ch[aâ]teau|Domaine|Clos|Maison)\s+(?:(?:de|du|des|d['’]|la|le|les|l['’])\s*)*"
    r"[A-ZÀ-Þ][\w'’\-]+(?:\s+(?:(?:de|du|des|la|le|les)\s+)?[A-ZÀ-Þ][\w'’\-]+)*"
)
# Bordeaux appellations follow the château in mixed case: "LA ROSERAIE DE GRUAUD-LAROSE, Saint-Julien"
_APPELLATION_RE = re.compile(
    r"^(?:(?:montagne|lalande|lussac|puisseguin|saint-georges)[\s-](?:de[\s-])?)?(?:(?:saint|st)[\s.-]+(?:julien|[ée]milion|est[èe]phe)|"
    r"pauillac|margaux|sauternes|barsac|graves|pomerol|haut[\s-]m[ée]doc|m[ée]doc|pessac[\s-]l[ée]ognan|"
    r"moulis(?:[\s-]en[\s-]m[ée]doc)?|list?rac(?:[\s-]m[ée]doc)?|fronsac|canon[\s-]fronsac|bordeaux(?:\s+sup[ée]rieur)?)$",
    re.IGNORECASE,
)
# "Louis Fournier 1 de 1988 et 2 de 1989": the "1 de" belongs to the vintage list
# "Chapoutier 200?" and "19??" are vintages the catalogue could not read
_VINTAGE_START_RE = re.compile(r"(?:\s\d+\s+de\s+)?(?<!\d)(?:18|19|20)(?:\d{2}|\d\?|\?\?)(?!\d)")
_ESTIMATE_RE = re.compile(r"€\s*[\d\s.,]+(?:-\s*[\d\s.,]+)?")


def _has_lowercase_word(text: str) -> bool:
    return bool(re.search(r"\b[A-ZÀ-Þ]?[a-zà-ÿ]{2,}", text))


def _display(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    # packaging words and capital condition codes after the name: "Glenlivet TLB", "Laubade Coffret"
    text = re.sub(r"(?:\s+(?:[Cc]offret|[Cc]arafe|[ÉéEe]tui|[Ll]ivre|[Cc]aisse)\b.*|(?:\s+[A-Z]{1,4}(?:/[A-Z]{1,4})?)+)$", "", text)
    return re.sub(r"\s+", " ", text).strip(" ,;:-»«\"“”").title()


def component_producer(component: str) -> str | None:
    """Producer of one wine of a mixed lot, or None when the text names only the wine."""
    text = re.sub(r"^\(\s*[\d.,]+\s*cl\s*\)\s*", "", component, flags=re.IGNORECASE)
    vintage = _VINTAGE_START_RE.search(text)
    text = _ESTIMATE_RE.sub(" ", text[: vintage.start()] if vintage else text)
    estate = _ESTATE_RE.search(text)
    if estate:
        return _display(estate.group(0))
    parts = [part.strip(" ;:") for part in text.split(",") if part.strip(" ;:")]
    if not parts:
        return None
    for part in reversed(parts[1:]):
        if _has_lowercase_word(part) and not _NOT_PRODUCER_RE.search(part) and not _APPELLATION_RE.match(part):
            return _display(part)
    mixed_estate = _MIXED_ESTATE_RE.search(text)
    if mixed_estate:
        return _display(mixed_estate.group(0))
    # "NUITS-SAINT-GEORGES E. Delaunay": capitals for the appellation, then the producer
    split = re.match(r"^((?:[A-ZÀ-Þ0-9'’\-]{2,}[A-ZÀ-Þ0-9'’\-\.]*\s*)+?)\s+(\S.*)$", parts[0])
    tail = split.group(2).strip() if split else ""
    if tail and _has_lowercase_word(tail) and not _NOT_PRODUCER_RE.search(tail) and not _APPELLATION_RE.match(tail):
        return _display(tail)
    return None
