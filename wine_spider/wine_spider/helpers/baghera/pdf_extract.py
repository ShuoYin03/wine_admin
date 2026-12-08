import re

_CURRENCY = r"(?:CHF|EUR|USD|SGD|HKD)"
_SEP = r"['’]"
_APOSTROPHE_AMOUNT = rf"\d+(?:\s*{_SEP}\s*\d{{3}})+|\d+"
_SPACED_AMOUNT = rf"\d+(?:(?:\s*{_SEP}\s*|[   ])\d{{3}})+|\d+"
_DECIMALS = r"(?:[.,]\d{0,2})?"

_SPACED_CONTEXT = re.compile(rf"(?:\b{_CURRENCY}|,\d{{2}})\s*$")


def _amount_at_end(amount):
    return re.compile(rf"(?<![\d'’,])({amount}){_DECIMALS}\s*{_CURRENCY}?\s*$")


_LAST_APOSTROPHE_AMOUNT = _amount_at_end(_APOSTROPHE_AMOUNT)
_LAST_SPACED_AMOUNT = _amount_at_end(_SPACED_AMOUNT)

_GLUED_AFTER_AMOUNT = re.compile(
    rf"(?<![\d'’])(?:\d{{1,3}}(?:{_SEP}\d{{3}})+|\d{{2,}}){_DECIMALS}"
    r"(?=[A-Z\"“])(?!(?:L|ML|CL|CC)\b)"
)
_GLUED_AFTER_CURRENCY = re.compile(rf"\b{_CURRENCY}(?=[A-Za-z\"“])")
_GLUED_AFTER_UNSOLD = re.compile(r"(?:Unsold|UNSOLD|unsold|Invendu|Passed|Withdrawn)(?=[A-Z\"“])")
_PAGE_MARKER = re.compile(r"(?i)\s*page \d+ of \d+\s*$")

_LOT_NUMBER = re.compile(r"^(\d+)\b")
_UNSOLD_WORD = re.compile(r"(?i)(?:unsold|invendu|passed|withdrawn|retir[ée])\s*$")
_ZERO_RESULT = re.compile(rf"(?<![\d'’.,])0(?:[.,]0{{1,2}})?\s*{_CURRENCY}?\s*$")
_GLUED_YEAR = re.compile(r"^(?:1[6-9]|20)\d{2}(?=\d)")


def _lot_rest(line):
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
    number, rest, trimmed = _lot_rest(line)
    return number is not None and bool(
        _UNSOLD_WORD.search(rest) or _ZERO_RESULT.search(rest) or _ZERO_RESULT.search(trimmed)
    )


def _strip_glued_year(amount):
    head = re.split(rf"\s*{_SEP}\s*|[   ]", amount, maxsplit=1)[0]
    has_groups = head != amount
    if (has_groups and len(head) > 3) or (not has_groups and len(head) >= 6):
        return _GLUED_YEAR.sub("", amount, count=1)
    return amount


def extract_lot_part(line: str) -> str:
    number, _, rest = _lot_rest(line)
    if number is None or is_unsold_line(line):
        return ""
    pattern = _LAST_SPACED_AMOUNT if _SPACED_CONTEXT.search(rest) else _LAST_APOSTROPHE_AMOUNT
    price_match = pattern.search(rest)
    if not price_match:
        return ""
    return f"{number} {_strip_glued_year(price_match.group(1))}"


_RUN_TOGETHER_LOT_END = re.compile(
    r"(?i:unsold)(?=\d{1,4}[A-Z\"“])"
    r"|(?<=\.\d{2})(?=\d{1,4}[A-Z\"“])"
    r"|(?<=RESULT \([A-Z]{3}\))(?=\d{1,4}[A-Z\"“])"
    r"|(?<=taxes and fees\.)(?=\d{1,4}\s)"
)
_LOT_NUMBER_GLUED_TO_TEXT = re.compile(r"(?m)^(\d{1,4})(?=[A-Z\"“])")


def _split_run_together(text):
    text = _RUN_TOGETHER_LOT_END.sub(lambda m: m.group(0) + "\n", text)
    return _LOT_NUMBER_GLUED_TO_TEXT.sub(r"\1 ", text)


def iter_result_lines(text, lot_numbers):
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
