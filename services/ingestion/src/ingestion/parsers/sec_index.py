"""Filings organised by topic, with an index instead of Item headings.

GE, Intel, most large banks and the combined utility filings (Entergy, AEP)
print their content in their own order and map it to the form's Items in a
table of page numbers:

    | Item 2. | Management's Discussion and Analysis ... | 4-14 |       GE
    | Management's Discussion and Analysis ... (Item 2) | 3 |          Fifth Third
    | Management's Financial Discussion and Analysis | 129 |           Entergy (no Items)

1. pages:   the printed page number of every block, read from the running
            footers ("2026 3Q FORM 10-Q 5", "U.S. Bancorp 6") of each
            physical page (the HTML page breaks).
2. entries: the index rows: title, Item (stated in the row, or inherited from
            the row above; in an index with no Item numbers, matched from the
            title) and pages.
3. ranges:  an entry runs from its first page (from its heading, if the page
            has one) to the end of its stated range, or else to the next entry.
            Where ranges overlap the smaller one wins (GE: "Item 3: page 10"
            inside "MD&A: 4-14").
"""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from ingestion.parsers.blocks import RawBlock
from ingestion.parsers.sec_templates import Slot, Template, title_words

OTHER = "other"  # content the index does not assign to an Item

_DIGITS = re.compile(r"\d+")
_RANGE = r"\d{1,3}(?:\s*[-–—]\s*\d{1,3})?"
_PAGES = re.compile(rf"^(?:pages?\s*)?({_RANGE}(?:\s*(?:,\s|and\s|&\s)\s*{_RANGE})*)$", re.I)
_NOT_APPLICABLE = re.compile(r"^(not applicable|none|n/?a)\b", re.I)
_ITEM_REF = re.compile(r"\bitems?\s+(\d{1,2})\s?([A-C])?\b", re.I)
_PART_REF = re.compile(r"\bpart\s+(iv|i{1,3})\b", re.I)
_ITEM_CELL = re.compile(r"^(part\s+\w+,?\s*)?items?\s+\w+\.?$", re.I)  # "Item 1.", "Part I, Item 4"
_SIGNATURES = re.compile(r"^signatures?$", re.I)
_LABEL = re.compile(r"^\s*(\d{1,2}|[a-z])\)\s*")  # "1) ", "a) "
_FINANCIAL = re.compile(  # a statement, the notes or "Financial Statements"; not "Income Analysis"
    r"^(?!.*\banalysis\b)((unaudited|interim|condensed|consolidated|combined)\s+)*"
    r"(balance sheets?|income statements?|financial statements|notes to\b|statements? of "
    r"(operations|income|earnings|comprehensive|cash flows?|financial (position|condition)|"
    r"changes in|stockholders|shareholders|members?|assets and liabilities|loss))",
    re.I,
)
_GENERIC = {"part", "item", "i", "ii", "iii", "iv"}
# Paragraphs that open with their heading: "CONTROLS AND PROCEDURES. We...",
# "Item 1. Legal Proceedings — See the information..."
_RUN_IN = re.compile(r"^([A-Z][A-Z0-9 ,&'’()/\-]{3,100})\.\s|^(.{4,100}?)\s[—–]\s")
_EDGE = 0.15  # index tables sit in the first or last 15% of the filing
_MIN_COVERAGE = 0.5


# ---------- 1. printed page numbers ----------


def read_page_numbers(blocks: list[RawBlock]) -> bool:
    """Set RawBlock.page from the running headers/footers. False if there are none.

    A footer is a short text that repeats on many pages with exactly one number
    changing, mostly upwards. Its value minus the physical page gives an offset;
    each page takes the offset most of its neighbours agree on."""
    if not blocks or max(b.sheet for b in blocks) == 0:
        return False

    groups: dict[str, dict[int, RawBlock]] = defaultdict(dict)
    for b in blocks:
        if b.kind == "text" and len(b.text) <= 100 and _DIGITS.search(b.text):
            groups[_DIGITS.sub("#", b.text.lower())][b.sheet] = b  # last one per sheet
    votes: dict[int, Counter] = defaultdict(Counter)
    for per_sheet in groups.values():
        if len(per_sheet) < 5:
            continue
        sheets = sorted(per_sheet)
        nums = [[int(x) for x in _DIGITS.findall(per_sheet[s].text)] for s in sheets]
        varying = [j for j in range(len(nums[0])) if len({n[j] for n in nums}) > 1]
        if len(varying) != 1:
            continue
        vals = [n[varying[0]] for n in nums]
        if sum(b > a for a, b in zip(vals, vals[1:], strict=False)) < 0.7 * (len(vals) - 1):
            continue
        for s, v in zip(sheets, vals, strict=True):
            votes[s][v - s] += 1
    if not votes:
        return False

    last_sheet = max(b.sheet for b in blocks)
    offset: dict[int, int] = {}
    for s in range(last_sheet + 1):
        near: Counter = Counter()
        for t in range(s - 3, s + 4):
            near.update(votes.get(t, {}))
        if near:
            offset[s] = near.most_common(1)[0][0]
    known = sorted(offset)
    for b in blocks:
        s = b.sheet
        if s not in offset:  # take the nearest page that has one
            s = min(known, key=lambda k: (abs(k - s), k))
        b.page = b.sheet + offset[s]
    return True


# ---------- 2. index entries ----------


@dataclass
class _Entry:
    title: str
    code: str | None  # template slot; None: not part of any Item
    pages: list[tuple[int, int | None]]  # (first, last); last None: until the next entry
    stop: bool = False  # "Signatures": the content ends here


@dataclass
class _Index:
    table: int  # block index
    entries: list[_Entry]
    not_applicable: set[str]
    numbered: bool  # rows name their Items; else Items were matched from titles


def _page_spec(cell: str, ranged: bool) -> list[tuple[int, int | None]] | None:
    """Pages: "15-33" -> [(15, 33)]; "10, 29-30"; "Page 45". A single page in an index
    that uses ranges is that page only; otherwise it is where the entry starts."""
    m = _PAGES.match(cell.strip())
    if not m:
        return None
    out = []
    for part in re.split(r"\s*(?:,|and|&)\s*", m.group(1)):
        nums = [int(x) for x in _DIGITS.findall(part)]
        out.append((nums[0], nums[1] if len(nums) > 1 else (nums[0] if ranged else None)))
    return out


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split(" | ")]


def _slot_for(number: str, part: str | None, template: Template) -> Slot | None:
    options = [s for s in template.slots if s.number == number]
    if len(options) > 1 and part:
        options = [s for s in options if s.part == part] or options
    return options[0] if options else None


def _match_title(title: str, template: Template) -> str | None:
    """The Item a row's title names, near enough word for word: "Management's
    Narrative Discussion and Analysis" is MD&A, "Other Consolidated Information"
    is not Other Information."""
    if _FINANCIAL.match(title):
        return template.financial_code
    words = title_words(title) - _GENERIC
    for s in template.slots:
        hits, extra = len(words & s.keywords), len(words - s.keywords)
        if hits >= min(3, len(s.keywords)) and extra <= (1 if hits >= 3 else 0):
            return s.code
    return None


def _parse_index(table: RawBlock, idx: int, template: Template, last_page: int) -> _Index | None:
    rows = [_cells(line) for line in table.text.split("\n") if not line.startswith("| ---")]
    has_items = bool(_ITEM_REF.search(table.text))
    ranged = bool(re.search(r"\|\s*(pages?\s*)?\d{1,3}\s*[-–—]\s*\d{1,3}\s*\|", table.text, re.I))
    entries: list[_Entry] = []
    not_applicable: set[str] = set()
    part: str | None = None
    current: str | None = None
    paged = 0
    for cells in rows:
        text = " ".join(cells)
        if m := _PART_REF.search(text):
            part = m.group(1).upper()
        pages, page_cell = None, None
        for j in range(len(cells) - 1, -1, -1):
            if (pages := _page_spec(cells[j], ranged)) is not None:
                page_cell = j
                break
        na = pages is None and any(_NOT_APPLICABLE.match(c) for c in cells[1:])
        rest = [c for j, c in enumerate(cells) if j != page_cell]
        title_cells = [c for c in rest if re.search(r"[A-Za-z]", c) and not _ITEM_CELL.match(c)]
        label = _LABEL.match(" ".join(title_cells))
        title = re.sub(r"\(\s*items?\s+\w+\s*\)", "", " ".join(title_cells), flags=re.I)
        title = _LABEL.sub("", title).strip(" .:-–—")
        code = None
        if m := _ITEM_REF.search(" ".join(rest)):
            slot = _slot_for((m.group(1) + (m.group(2) or "")).upper(), part, template)
            code = current = slot.code if slot else None
        elif matched := _match_title(title, template):
            current = matched
        elif label and label.group(1).isdigit():
            current = None  # "3) Business Segment Review": a new top-level entry, no Item
        if na and code:
            not_applicable.add(code)
        if pages is None:
            continue
        paged += 1
        stop = bool(_SIGNATURES.match(title))
        entries.append(_Entry(title, None if stop else (code or current), pages, stop))
    if paged < 3 or not any(e.code for e in entries):
        return None
    # A table of numbers can look like an index ("Provision for credit losses | 571"):
    # an index points at pages of this filing and, unless it names Items, in order.
    firsts = [first for e in entries for first, _ in e.pages]
    if max(firsts) > last_page:
        return None
    if not has_items:
        rising = sum(b >= a for a, b in zip(firsts, firsts[1:], strict=False))
        if rising < 0.8 * (len(firsts) - 1) or sum(1 for e in entries if e.code) < 2:
            return None
    return _Index(idx, entries, not_applicable, has_items)


def _find_indexes(blocks: list[RawBlock], template: Template) -> list[_Index]:
    n = len(blocks)
    last_page = max((b.page for b in blocks if b.page is not None), default=0)
    out = []
    for i, b in enumerate(blocks):
        if b.kind != "table" or (_EDGE * n < i < (1 - _EDGE) * n):
            continue
        if (index := _parse_index(b, i, template, last_page)) is not None:
            out.append(index)
    return out


# ---------- 3. ranges ----------


@dataclass
class IndexLayout:
    owner: list[str | None]  # slot code, "cover", OTHER, or None (dropped)
    titles: dict[str, str]
    not_applicable: set[str]


def _heading_text(b: RawBlock) -> str | None:
    """A short line of its own, or the upper-case lead-in of a paragraph."""
    if b.kind != "text":
        return None
    if len(b.text) <= 150 and not b.text.endswith((".", ",", ";", ":")):
        return b.text
    m = _RUN_IN.match(b.text)
    return (m.group(1) or m.group(2)) if m else None


def map_from_index(blocks: list[RawBlock], template: Template) -> IndexLayout | None:
    """Sections from the index tables, or None if there is no usable index."""
    indexes = _find_indexes(blocks, template)
    if not indexes or not any(b.page is not None for b in blocks):
        return None
    n = len(blocks)
    toc = {ix.table for ix in indexes}
    first_of: dict[int, int] = {}
    end_of: dict[int, int] = {}
    for i, b in enumerate(blocks):
        if b.page is None or i in toc:
            continue
        first_of.setdefault(b.page, i)
        if first_of[b.page] == i or end_of.get(b.page) == i:  # first, contiguous run only
            end_of[b.page] = i + 1
    pages = sorted(first_of)

    headings: set[int] = set()  # entry titles printed as a line of their own

    def start(page: int, title: str) -> int | None:
        p = next((q for q in pages if q >= page), None)
        if p is None:
            return None
        lo, hi = first_of[p], end_of[p]
        words = title_words(title)
        if p == page and words:
            need = math.ceil(0.6 * min(3, len(words)))
            for i in range(lo, hi):
                head = _heading_text(blocks[i])
                if head and len(words & title_words(head)) >= need:
                    if head == blocks[i].text:
                        headings.add(i)
                    return i
        return lo

    def end(page: int) -> int:
        p = max((q for q in pages if q <= page), default=None)
        return end_of[p] if p is not None else 0

    intervals: list[tuple[bool, int, int, str | None]] = []
    for ix in indexes:
        starts = []
        for e in ix.entries:
            for first, last in e.pages:
                if (s := start(first, e.title)) is not None:
                    starts.append((s, last, e))
        bounds = sorted({s for s, _, _ in starts})
        for s, last, e in starts:
            stop = end(last) if last is not None else next((b for b in bounds if b > s), n)
            if stop > s and (e.stop or e.code):  # rows with no Item only mark boundaries
                intervals.append((ix.numbered, s, stop, None if e.stop else e.code))
    if not intervals:
        return None

    owner: list[str | None] = [OTHER] * n
    first = min(iv[1] for iv in intervals)
    for i in range(first):
        owner[i] = "cover" if blocks[i].kind == "text" else None
    # Applied in order, later ones overwrite: title-matched before numbered, then
    # larger ranges before the smaller ones nested in them.
    for _, s, e, code in sorted(intervals, key=lambda iv: (iv[0], iv[1] - iv[2], iv[1])):
        for i in range(s, e):
            owner[i] = code
    for i in toc | headings:
        owner[i] = None

    titles: dict[str, str] = {}
    owned = set(owner)
    for ix in indexes:
        for e in ix.entries:
            if e.code and e.code in owned:
                titles.setdefault(e.code, e.title)
    total = sum(len(b.text) for b in blocks) or 1
    unmapped = (None, OTHER, "cover")
    mapped = sum(len(b.text) for b, o in zip(blocks, owner, strict=True) if o not in unmapped)
    if len(titles) < 3 or mapped / total < _MIN_COVERAGE:
        return None
    not_applicable = set().union(*(ix.not_applicable for ix in indexes)) - set(titles)
    return IndexLayout(owner, titles, not_applicable)


__all__ = ["OTHER", "IndexLayout", "map_from_index", "read_page_numbers"]
