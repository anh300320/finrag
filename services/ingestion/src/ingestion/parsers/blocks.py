"""Filing HTML (or plain text) -> a flat list of paragraphs and tables in reading order.

SEC filings have no semantic markup: a heading is a <div> or <span> that is
bold, upper-case or alone on its line, and layout is done with tables. So this
module only records what the later steps need to tell headings from body text:
the text, whether it is bold, and which XBRL note (TextBlock) it belongs to.
"""

import re
from dataclasses import dataclass

from lxml import html as lhtml

BLOCK_TAGS = {
    "p", "div", "table", "li", "ul", "ol", "dl", "dt", "dd", "blockquote", "center",
    "section", "article", "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "pre",
    "body", "html", "form", "hr",
}  # fmt: skip
_SKIP_TAGS = {"script", "style", "head", "title", "noscript", "ix:header"}
_BOLD_ON = re.compile(r"font-weight\s*:\s*(bold|bolder|[6-9]00)", re.I)
_BOLD_OFF = re.compile(r"font-weight\s*:\s*(normal|lighter|[1-5]00)", re.I)
_HIDDEN = re.compile(r"display\s*:\s*none", re.I)
_BREAK_BEFORE = re.compile(r"(page-)?break-before\s*:\s*(always|page)", re.I)
_BREAK_AFTER = re.compile(r"(page-)?break-after\s*:\s*(always|page)", re.I)
_NOTE_SKIP_PREFIXES = ("dei:", "ecd:", "cyd:")  # cover page, exec comp, cybersecurity
_WS = re.compile(r"\s+")


@dataclass
class RawBlock:
    kind: str  # "text" | "table"
    text: str
    bold: bool = False  # nearly all of the text is bold
    note: str | None = None  # id of the outermost XBRL TextBlock containing it
    sheet: int = 0  # physical page: number of page breaks before it
    page: int | None = None  # printed page number, when it can be read from footers


@dataclass
class HtmlContent:
    blocks: list[RawBlock]
    notes: dict[str, str]  # note id -> XBRL concept, e.g. "us-gaap:DebtDisclosureTextBlock"
    dei: dict[str, str]  # cover page facts, e.g. "DocumentFiscalPeriodFocus" -> "Q2"
    has_xbrl: bool


def clean(text: str) -> str:
    return _WS.sub(" ", text.replace("\xa0", " ")).strip()


def _bold(el, inherited: bool) -> bool:
    if el.tag in ("b", "strong"):
        return True
    style = el.get("style")
    if style:
        if _BOLD_ON.search(style):
            return True
        if _BOLD_OFF.search(style):
            return False
    return inherited


def _skipped(el) -> bool:
    return el.tag in _SKIP_TAGS or bool(_HIDDEN.search(el.get("style") or ""))


class _Walker:
    def __init__(self, root):
        self.blocks: list[RawBlock] = []
        self.notes: dict[str, str] = {}
        self._note_at: dict = {}  # element -> note id (TextBlock starts and continuations)
        self._contains_block: set = set()
        self.sheet = 0
        self._index_notes(root)
        self._index_block_ancestors(root)

    def _index_notes(self, root) -> None:
        continuations = {c.get("id"): c for c in root.iter("ix:continuation") if c.get("id")}
        for i, nn in enumerate(root.iter("ix:nonnumeric")):
            concept = nn.get("name") or ""
            if not concept.endswith("TextBlock") or concept.startswith(_NOTE_SKIP_PREFIXES):
                continue
            key = nn.get("id") or f"note-{i}"
            self.notes[key] = concept
            self._note_at[nn] = key
            cont_id, seen = nn.get("continuedat"), set()
            while cont_id and cont_id in continuations and cont_id not in seen:
                seen.add(cont_id)
                self._note_at[continuations[cont_id]] = key
                cont_id = continuations[cont_id].get("continuedat")

    def _index_block_ancestors(self, root) -> None:
        for el in root.iter(*BLOCK_TAGS):
            for anc in el.iterancestors():
                if anc in self._contains_block:
                    break
                self._contains_block.add(anc)

    def _is_block(self, el) -> bool:
        return el.tag in BLOCK_TAGS or el in self._contains_block

    def walk(self, el, bold: bool = False, note: str | None = None) -> None:
        bold = _bold(el, bold)
        note = note or self._note_at.get(el)
        pieces: list[tuple[str, bool]] = []
        if el.text:
            pieces.append((el.text, bold))
        for child in el:
            if not isinstance(child.tag, str):  # comment / processing instruction
                pass
            elif _skipped(child):
                pass
            elif child.tag == "table" or self._is_block(child):
                self._flush(pieces, note)
                style = child.get("style") or ""
                self.sheet += bool(_BREAK_BEFORE.search(style))
                if child.tag == "table":
                    self._table(child, note)
                else:
                    self.walk(child, bold, note)
                self.sheet += bool(_BREAK_AFTER.search(style))
            else:
                self._inline(child, bold, pieces)
            if child.tail:
                pieces.append((child.tail, bold))
        self._flush(pieces, note)

    def _inline(self, el, bold: bool, out: list[tuple[str, bool]]) -> None:
        if _skipped(el):
            return
        bold = _bold(el, bold)
        if el.tag == "br":
            out.append((" ", bold))
        if el.text:
            out.append((el.text, bold))
        for child in el:
            if isinstance(child.tag, str):
                self._inline(child, bold, out)
            if child.tail:
                out.append((child.tail, bold))

    def _flush(self, pieces: list[tuple[str, bool]], note: str | None) -> None:
        if not pieces:
            return
        text = clean("".join(t for t, _ in pieces))
        if text:
            letters = sum(sum(ch.isalnum() for ch in t) for t, _ in pieces)
            bold_letters = sum(sum(ch.isalnum() for ch in t) for t, b in pieces if b)
            is_bold = letters > 0 and bold_letters >= 0.8 * letters
            self.blocks.append(RawBlock("text", text, bold=is_bold, note=note, sheet=self.sheet))
        pieces.clear()

    def _table(self, table, note: str | None) -> None:
        rows: list[list[tuple[str, bool]]] = []
        for tr in table.iter("tr"):
            cells = []
            for td in tr:
                if td.tag not in ("td", "th"):
                    continue
                pieces: list[tuple[str, bool]] = []
                self._inline(td, _bold(table, False), pieces)
                text = clean("".join(t for t, _ in pieces))
                if text and text not in {"$", ")", "%", "(", "%)"}:
                    cells.append((text, any(b for _, b in pieces)))
            if cells:
                rows.append(cells)
        if not rows:
            return
        # Layout tables: a heading or bullet laid out in cells ("ITEM 7. | MD&A",
        # "• | text"), or one cell per row. Read them as text, row by row.
        if len(rows) == 1 or all(len(r) == 1 for r in rows):
            for r in rows:
                text = " ".join(t for t, _ in r)
                if text not in {"•", "●", "◦", "▪", "-", "–"}:
                    bold = all(b for _, b in r)
                    self.blocks.append(RawBlock("text", text, bold, note, self.sheet))
            return
        width = max(len(r) for r in rows)
        grid = [[t for t, _ in r] + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(grid[0]) + " |", "|" + " --- |" * width]
        lines += ["| " + " | ".join(r) + " |" for r in grid[1:]]
        self.blocks.append(RawBlock("table", "\n".join(lines), note=note, sheet=self.sheet))


def _dei(root) -> dict[str, str]:
    out: dict[str, str] = {}
    for el in root.iter("ix:nonnumeric"):
        name = el.get("name") or ""
        if name.startswith("dei:"):
            out.setdefault(name[4:], clean(el.text_content()))
    return out


def parse_html(content: bytes) -> HtmlContent:
    parser = lhtml.HTMLParser(huge_tree=True, recover=True)
    root = lhtml.fromstring(content, parser=parser)
    dei = _dei(root)
    has_xbrl = next(root.iter("ix:nonfraction", "ix:nonnumeric"), None) is not None
    body = root.find("body")
    walker = _Walker(root)
    walker.walk(body if body is not None else root)
    return HtmlContent(walker.blocks, walker.notes, dei, has_xbrl)


def parse_text(content: bytes) -> list[RawBlock]:
    """Old plain-text filings: the <TEXT> part, one block per paragraph."""
    text = content.decode("utf-8", errors="replace")
    m = re.search(r"<TEXT>(.*?)(</TEXT>|$)", text, re.S | re.I)
    body = m.group(1) if m else text
    blocks = []
    for para in re.split(r"\n\s*\n", body):
        cleaned = clean(para)
        if cleaned:
            blocks.append(RawBlock("text", cleaned, bold=cleaned.isupper()))
    return blocks


__all__ = ["HtmlContent", "RawBlock", "clean", "parse_html", "parse_text"]
