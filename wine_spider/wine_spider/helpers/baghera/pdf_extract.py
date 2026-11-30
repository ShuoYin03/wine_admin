"""Parse lot results out of Baghera "Sale results" PDFs (text as extracted by PDFParser).

Formats seen across 2016-2026 sales:
    "1 Domaine Raveneau, Chablis - 1988 793.00"          apostrophe thousands, dot decimals
    "1 Domaine Jean-Yves Bizot, Échézeaux 2003 3 ’ 904"   spaced apostrophe
    "1 La Tâche 1999 - Domaine de la Romanée-Conti 18 000 CHF"   space thousands + currency
    "1 Domaine Leroy, Richebourg 2009  134 200,00"        space thousands + comma decimals
    "11 Penfolds, G3 Unsold" / "12 ... – 2003 0" / "22 ... 0 CHF"   not sold
    "100 ... 1996 48’000Domaine de la Romanée-Conti, ..."   page footer glued to the price
    "87 ... Dist. 1953, Bottl." + next line "196611'590.00"   wrapped line, year glued to price
"""
import re

_CURRENCY = r"(?:CHF|EUR|USD|SGD|HKD)"
_SEP = r"['’]"
_APOSTROPHE_AMOUNT = rf"\d+(?:\s*{_SEP}\s*\d{{3}})+|\d+"
_SPACED_AMOUNT = rf"\d+(?:(?:\s*{_SEP}\s*|[   ])\d{{3}})+|\d+"
_DECIMALS = r"(?:[.,]\d{0,2})?"

# Spaces count as thousands separators only when the line clearly ends with a money amount
# (a currency, or comma decimals); otherwise "Bin 707 600" would read as 707'600.
_SPACED_CONTEXT = re.compile(rf"(?:\b{_CURRENCY}|,\d{{2}})\s*$")


def _amount_at_end(amount):
    # The amount ends the line (a currency may follow) and does not start inside another
    # number, so "2014 610" is 610 and never 14'610.
    return re.compile(rf"(?<![\d'’,])({amount}){_DECIMALS}\s*{_CURRENCY}?\s*$")


_LAST_APOSTROPHE_AMOUNT = _amount_at_end(_APOSTROPHE_AMOUNT)
_LAST_SPACED_AMOUNT = _amount_at_end(_SPACED_AMOUNT)

# Footer text glued straight onto the price ("48’000Domaine…", "4'270.00A beautiful day",
# "21.00\"Once upon…") or onto the currency ("216 000 CHFOrigins,"). Volume units such as
# "75CL"/"1.5L" are not footers.
_GLUED_AFTER_AMOUNT = re.compile(
    rf"(?<![\d'’])(?:\d{{1,3}}(?:{_SEP}\d{{3}})+|\d{{2,}}){_DECIMALS}"
    r"(?=[A-Z\"“])(?!(?:L|ML|CL|CC)\b)"
)
_GLUED_AFTER_CURRENCY = re.compile(rf"\b{_CURRENCY}(?=[A-Za-z\"“])")
# ... or onto the unsold marker ("2015 UnsoldKipling #8 ...").
_GLUED_AFTER_UNSOLD = re.compile(r"(?:Unsold|UNSOLD|unsold|Invendu|Passed|Withdrawn)(?=[A-Z\"“])")
_PAGE_MARKER = re.compile(r"(?i)\s*page \d+ of \d+\s*$")

_LOT_NUMBER = re.compile(r"^(\d+)\b")
# No leading \b: the word can be glued to the description ("...CollectionUnsold").
_UNSOLD_WORD = re.compile(r"(?i)(?:unsold|invendu|passed|withdrawn|retir[ée])\s*$")
_ZERO_RESULT = re.compile(rf"(?<![\d'’.,])0(?:[.,]0{{1,2}})?\s*{_CURRENCY}?\s*$")
_GLUED_YEAR = re.compile(r"^(?:1[6-9]|20)\d{2}(?=\d)")


def _lot_rest(line):
    """(lot number, text after it, same text with a glued footer cut off), or (None, "", "")."""
    line = (line or "").strip()
    lot_match = _LOT_NUMBER.match(line)
    if not lot_match:
        return None, "", ""
    rest = _PAGE_MARKER.sub("", line[lot_match.end():]).strip()
    unsold = _GLUED_AFTER_UNSOLD.search(rest)
    if unsold:
        rest = rest[:unsold.end()]
    trimmed = rest
    for glued in (_GLUED_AFTER_CURRENCY, _GLUED_AFTER_AMOUNT):
        match = glued.search(rest)
        if match:
            trimmed = rest[:match.end()]
            break
    return lot_match.group(1), rest, trimmed


def is_unsold_line(line: str) -> bool:
    """A lot line whose result says the lot did not sell ("Unsold", "Passed", a result of 0)."""
    number, rest, trimmed = _lot_rest(line)
    # Check the untrimmed text first: "...2015Unsold" must not be cut down to "...2015".
    return number is not None and bool(
        _UNSOLD_WORD.search(rest) or _ZERO_RESULT.search(rest) or _ZERO_RESULT.search(trimmed)
    )


def _strip_glued_year(amount):
    """'196634'160' -> '34'160': a wrapped vintage glued in front of the price."""
    head = re.split(rf"\s*{_SEP}\s*|[   ]", amount, maxsplit=1)[0]
    has_groups = head != amount
    if (has_groups and len(head) > 3) or (not has_groups and len(head) >= 6):
        return _GLUED_YEAR.sub("", amount, count=1)
    return amount


def extract_lot_part(line: str) -> str:
    """"<lot number> <price>" from a results-PDF line, or "" if the line has no lot/price.

    The price must end the line (a currency may follow); decimals are dropped ("439.20" -> "439").
    """
    number, _, rest = _lot_rest(line)
    if number is None or is_unsold_line(line):
        return ""
    pattern = _LAST_SPACED_AMOUNT if _SPACED_CONTEXT.search(rest) else _LAST_APOSTROPHE_AMOUNT
    price_match = pattern.search(rest)
    if not price_match:
        return ""
    return f"{number} {_strip_glued_year(price_match.group(1))}"


# Some PDFs extract without line breaks: "...Unsold2Winegut ... - 2015366.003Weingut ...".
# A result (2-decimal amount or "Unsold") directly followed by "<lot number><Capital>" ends a lot.
_RUN_TOGETHER_LOT_END = re.compile(
    r"(?i:unsold)(?=\d{1,4}[A-Z\"“])"         # "...2015Unsold2Winegut"
    r"|(?<=\.\d{2})(?=\d{1,4}[A-Z\"“])"       # "...2015366.003Weingut"
    r"|(?<=RESULT \([A-Z]{3}\))(?=\d{1,4}[A-Z\"“])"  # header "RESULT (SGD)1Assortment"
    r"|(?<=taxes and fees\.)(?=\d{1,4}\s)"     # page header "...taxes and fees.298 Bouchard ..."
)
_LOT_NUMBER_GLUED_TO_TEXT = re.compile(r"(?m)^(\d{1,4})(?=[A-Z\"“])")


def _split_run_together(text):
    text = _RUN_TOGETHER_LOT_END.sub(lambda m: m.group(0) + "\n", text)
    return _LOT_NUMBER_GLUED_TO_TEXT.sub(r"\1 ", text)


def iter_result_lines(text, lot_numbers):
    """Join wrapped lines: a line opens a lot only if it starts with one of ``lot_numbers``;
    following lines are appended while the lot still has no result."""
    current = None
    for raw in _split_run_together(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.split(None, 1)[0] in lot_numbers:
            if current:
                yield current
            current = line
        elif current and not extract_lot_part(current) and not is_unsold_line(current):
            current = f"{current} {line}"
    if current:
        yield current
