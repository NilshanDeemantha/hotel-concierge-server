"""Pure text normalization, sanitization, fuzzy matching, and deterministic ID hashing helpers."""

import difflib
import hashlib
import re
import unicodedata
from typing import Callable, TypeVar

T = TypeVar("T")

NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def normalize_key(text: object) -> str:
    """Normalizes text for comparison: strips accents, lowercases, and collapses punctuation."""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(ch))
    return " ".join(NON_ALNUM_RE.sub(" ", plain.lower()).split())


def clean_single_line(text: object, max_chars: int) -> str:
    """Removes non-printable characters, collapses whitespace to one line, and truncates to max_chars."""
    printable = "".join(ch for ch in str(text or "") if ch.isprintable() or ch.isspace())
    return " ".join(printable.split())[:max_chars]


def collapse_whitespace(text: object, max_chars: int) -> str:
    """Collapses whitespace to single spaces and truncates to max_chars."""
    return " ".join(str(text or "").split())[:max_chars]


def stable_sha1_id(*parts: str, length: int = 20) -> str:
    """Creates a deterministic SHA-1 hex prefix from pipe-separated parts."""
    payload = "|".join(parts).encode()
    return hashlib.sha1(payload).hexdigest()[:length]


def fuzzy_find(
    query: str,
    candidates: list[T],
    *,
    get_id: Callable[[T], str],
    get_name: Callable[[T], str],
    min_ratio: float = 0.8,
    min_gap: float = 0.05,
) -> tuple[T | None, list[str]]:
    """Matches `query` against `candidates` by exact ID/normalized name first, then clear fuzzy match.

    Returns (matched_candidate_or_None, ambiguous_candidate_names).
    """
    key = normalize_key(query)
    for item in candidates:
        if query == get_id(item) or normalize_key(get_name(item)) == key:
            return item, []

    scored = sorted(
        ((difflib.SequenceMatcher(None, key, normalize_key(get_name(item))).ratio(), item) for item in candidates),
        key=lambda pair: -pair[0],
    )
    close = [pair for pair in scored if pair[0] >= min_ratio]
    if not close:
        return None, []
    if len(close) > 1 and close[0][0] - close[1][0] < min_gap:
        return None, [get_name(close[0][1]), get_name(close[1][1])]
    return close[0][1], []
