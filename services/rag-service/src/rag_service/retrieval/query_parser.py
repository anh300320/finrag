"""Turn a natural-language question into metadata filters.

Most financial questions ("AAPL risk factors in the 2023 10-K") are filter
problems before they're similarity problems. Rules first; swap in an LLM
extractor (structured outputs) later if the rules miss too much.
"""

import re

from finrag_core.vectorstore import SearchFilters
from pydantic import BaseModel

_YEAR_RE = re.compile(r"\b(?:FY\s?)?((?:19|20)\d{2})\b", re.IGNORECASE)
_FY_SHORT_RE = re.compile(r"\bFY\s?'?(\d{2})\b", re.IGNORECASE)
_QUARTER_RE = re.compile(r"\b(Q[1-4])\b", re.IGNORECASE)
_TICKER_RE = re.compile(r"\$?\b([A-Z]{1,5})\b")
_FORM_PATTERNS = {
    "10-K": re.compile(r"\b10-?K\b|\bannual report\b", re.IGNORECASE),
    "10-Q": re.compile(r"\b10-?Q\b|\bquarterly report\b", re.IGNORECASE),
    "8-K": re.compile(r"\b8-?K\b", re.IGNORECASE),
}


class ParsedQuery(BaseModel):
    text: str
    filters: SearchFilters


def parse_query(question: str, known_tickers: set[str] | None = None) -> ParsedQuery:
    known = {t.upper() for t in (known_tickers or set())}
    tickers = sorted({m for m in _TICKER_RE.findall(question) if m in known})

    years = {int(y) for y in _YEAR_RE.findall(question)}
    years |= {2000 + int(y) for y in _FY_SHORT_RE.findall(question)}

    forms = [f for f, rx in _FORM_PATTERNS.items() if rx.search(question)]
    quarter = _QUARTER_RE.search(question)

    return ParsedQuery(
        text=question,
        filters=SearchFilters(
            tickers=tickers or None,
            form_types=forms or None,
            fiscal_years=sorted(years) or None,
            fiscal_period=quarter.group(1).upper() if quarter else None,
        ),
    )
