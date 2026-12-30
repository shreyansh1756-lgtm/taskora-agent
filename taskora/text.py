"""Plain-text helpers: speakers, quote checking and duplicate detection."""
import re

SPEAKER = re.compile(r"^\s*([A-Z][\w.'-]*(?: [A-Z][\w.'-]*){0,2})\s*:", re.M)
STOP = set("a an the to of for and or in on by with our we will is be it that this all new up".split())


def speakers(transcript: str) -> list[str]:
    return sorted(set(SPEAKER.findall(transcript)))


def _flat(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def quote_in(quote: str, transcript: str) -> bool:
    """True if the quote really appears in the transcript, ignoring case, spacing and punctuation."""
    q = _flat(quote)
    return bool(q) and f" {q} " in f" {_flat(transcript)} "


def _words(text: str) -> set[str]:
    return {re.sub(r"(ing|ed|es|s)$", "", w) for w in re.findall(r"\w+", text.lower()) if w not in STOP}


def same_task(a: str, b: str, threshold: float = 0.7) -> bool:
    x, y = _words(a), _words(b)
    return bool(x and y) and len(x & y) / len(x | y) >= threshold
