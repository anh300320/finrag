import re

from finrag_core.schemas import Citation, RetrievedChunk

_CITE_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
SNIPPET_CHARS = 300


def extract_citations(answer: str, chunks: list[RetrievedChunk]) -> list[Citation]:
    """Map [n] markers in the answer back to the retrieved chunks."""
    used: list[int] = []
    for group in _CITE_RE.findall(answer):
        for n in group.split(","):
            idx = int(n)
            if 1 <= idx <= len(chunks) and idx not in used:
                used.append(idx)
    out = []
    for idx in sorted(used):
        c = chunks[idx - 1]
        body = c.text.split("\n", 1)[-1]  # drop the "[Company | 10-K | ...]" header
        out.append(
            Citation(
                index=idx,
                chunk_id=c.chunk_id,
                ticker=c.ticker,
                form_type=c.form_type,
                fiscal_year=c.fiscal_year,
                section=c.section,
                url=c.url,
                snippet=body[:SNIPPET_CHARS],
            )
        )
    return out
