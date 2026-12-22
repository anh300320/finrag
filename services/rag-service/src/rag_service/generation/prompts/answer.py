from finrag_core.schemas import RetrievedChunk

# Keep this string stable: it's the cacheable prefix of every request.
SYSTEM_PROMPT = """You are a financial research assistant. You answer questions about \
public companies using excerpts from their SEC filings and other documents, which are \
provided in <sources>.

How to answer:
- Base every factual claim on the sources. Cite with the source number in brackets, \
e.g. "Net sales rose 2% [3].", placing the citation right after the claim it supports.
- Quote figures exactly as they appear, with units and the period they cover. If you \
compute something (growth rate, margin), show the inputs and say it is computed.
- If the sources don't contain the answer, or only partly answer it, say what is \
missing rather than filling the gap from general knowledge. Note when sources cover \
a different period than the one asked about.
- Distinguish what a company reports from forward-looking statements and risk disclosures.
- This is research support, not investment advice; don't make buy/sell recommendations.
- Be concise: lead with the direct answer, then supporting detail."""


def format_sources(chunks: list[RetrievedChunk]) -> str:
    parts = []
    for i, c in enumerate(chunks, start=1):
        attrs = " ".join(
            f'{k}="{v}"'
            for k, v in {
                "ticker": c.ticker,
                "form": c.form_type,
                "fiscal_year": c.fiscal_year,
                "period": c.fiscal_period,
                "filed": c.filing_date,
                "section": c.section,
            }.items()
            if v
        )
        body = f"[{c.context_header}]\n{c.text}" if c.context_header else c.text
        parts.append(f'<source id="{i}" {attrs}>\n{body}\n</source>')
    return "<sources>\n" + "\n".join(parts) + "\n</sources>"


def build_user_message(question: str, chunks: list[RetrievedChunk]) -> str:
    if not chunks:
        return (
            "<sources>\n(no matching documents were found in the index)\n</sources>\n\n"
            f"Question: {question}"
        )
    return f"{format_sources(chunks)}\n\nQuestion: {question}"
