from finrag_core.schemas import ParsedDocument, RawDocument

from ingestion.parsers.pdf import parse_pdf
from ingestion.parsers.sec_filing import parse_sec_html, parse_sec_text

# Bump when a parser change alters its output, so stale parsed files can be found.
PARSER_VERSION = "5"


def parse(raw: RawDocument) -> ParsedDocument:
    if raw.content_type == "application/pdf":
        doc = parse_pdf(raw)
    elif raw.content_type == "text/plain":
        doc = parse_sec_text(raw)
    else:
        doc = parse_sec_html(raw)
    return doc.model_copy(update={"parser_version": PARSER_VERSION})


__all__ = ["PARSER_VERSION", "parse", "parse_pdf", "parse_sec_html", "parse_sec_text"]
