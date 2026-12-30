"""Turns spoken deadlines into dates. Done in code because models are unreliable at date arithmetic."""
import re
from datetime import date, timedelta

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
MONTH = (
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"(?:(?<=jan)uary|(?<=feb)ruary|(?<=mar)ch|(?<=apr)il|(?<=jun)e|(?<=jul)y|(?<=aug)ust|(?<=sep)t(?:ember)?"
    r"|(?<=oct)ober|(?<=nov)ember|(?<=dec)ember)?\b"
)


def _calendar(day: int, month: int, year: int | None, base: date) -> date | None:
    try:
        found = date(year or base.year, month, day)
        # "12 January" said in December means next January.
        return found if year or found >= base else date(base.year + 1, month, day)
    except ValueError:
        return None


def resolve(phrase: str | None, base: date) -> date | None:
    """Return the date a phrase means when said on `base`, or None if it isn't clear."""
    if not phrase:
        return None
    p = phrase.lower()

    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", p):
        return _calendar(int(m[3]), int(m[2]), int(m[1]), base)
    if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {MONTH}(?:,? (\d{{4}}))?", p):
        return _calendar(int(m[1]), MONTHS.index(m[2]) + 1, int(m[3]) if m[3] else None, base)
    if m := re.search(rf"{MONTH} (\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (\d{{4}}))?", p):
        return _calendar(int(m[2]), MONTHS.index(m[1]) + 1, int(m[3]) if m[3] else None, base)

    if "day after tomorrow" in p:
        return base + timedelta(days=2)
    if "tomorrow" in p:
        return base + timedelta(days=1)
    if re.search(r"\b(today|tonight|eod|end of (the )?day)\b", p):
        return base
    if m := re.search(r"\b(?:in|within) (\d+|a|an|one|two|three|four|five|six) (day|week)s?\b", p):
        n = int(m[1]) if m[1].isdigit() else NUMBERS[m[1]]
        return base + timedelta(days=n * (7 if m[2] == "week" else 1))
    for i, day in enumerate(DAYS):
        if re.search(rf"\b{day}\b", p):
            return base + timedelta(days=(i - base.weekday() - 1) % 7 + 1)  # the next such day, never today
    if "next week" in p:
        return base + timedelta(days=7)
    if re.search(r"\bend of (the )?week\b|\bthis week\b", p):
        return base + timedelta(days=(4 - base.weekday()) % 7)  # Friday
    return None
