"""SEC 10-K / 10-Q -> ParsedDocument with one section per Item of the form.

1. blocks:   HTML -> paragraphs and tables in reading order (parsers.blocks)
2. headings: blocks that look like "Item 7. Management's Discussion..." or
             "PART II" are candidates. Mentions inside sentences are not:
             a heading is a short block of its own.
3. align:    choose the candidates that best match the form's template
             (parsers.sec_templates) *in order*. The table of contents also
             lists every Item in order, but its entries sit next to each
             other with no text between them, so they score low.
4. status:   short Items are "Not applicable", "incorporated by reference"
             or a pointer ("see page F-1") rather than content.
5. financials: when Item 8 is a pointer, the statements are at the end
             ("F-pages"): move them back under Item 8. Notes come from the
             XBRL TextBlock tags, one section per note.

Filings with no usable structure (asset-backed issuers, which follow a
different template, or anything where too few Items are found) are returned
as one "Full Document" section, to be chunked by word count.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

from finrag_core.schemas import (
    Block,
    BlockKind,
    DocLayout,
    DocumentMetadata,
    ParsedDocument,
    RawDocument,
    Section,
    SectionStatus,
)

from ingestion.parsers.blocks import RawBlock, parse_html, parse_text
from ingestion.parsers.sec_index import OTHER, map_from_index, read_page_numbers
from ingestion.parsers.sec_templates import TEMPLATES, Slot, Template, title_words

# "Item 1A.", "ITEM 1 A RISK FACTORS", "ITEM 1Financial Statements"; not "ITEM 1 BUSINESS" as 1B
_ITEM_RE = re.compile(
    r"^items?\s+(\d{1,2})(?:\s?([A-C])(?![A-Za-z]))?(?!\d)[\s.:\-–—|]*(.*)$", re.I
)
_PART_RE = re.compile(r"^part\s+(iv|i{1,3})\b[\s.:\-–—|]*(.*)$", re.I)
_MAX_HEADING = 250
_MIN_ITEMS = 3  # fewer matched Items than this: treat the filing as unstructured
_MAX_COVER_SHARE = 0.3  # more text than this before the first Item: the headings miss most of it

_PAGE_NUMBER = re.compile(r"^(page\s+)?([a-z]-?)?\d{1,3}$|^[ivxl]{1,6}$", re.I)
_TOC_LINK = re.compile(r"^(table of contents|index|back to (table of )?contents)$", re.I)

_NOT_APPLICABLE = re.compile(
    r"\b(not applicable|none|not required|reserved|omitted|n/a|no disclosure)\b", re.I
)
_BY_REFERENCE = re.compile(r"incorporated\s+(herein\s+)?by\s+reference|proxy statement", re.I)
_POINTER = re.compile(
    r"\bF-\d|\bitem\s+15\b|index to (the )?(consolidated )?financial statements|"
    r"begin(s|ning)? on page|see page|(are|is) (included|set forth|filed|presented) "
    r"(in|at|as|beginning|following)",
    re.I,
)
_F_PAGES_START = re.compile(
    r"^(index to (the )?(consolidated )?financial statements|"
    r"reports? of independent registered public accounting firm)",
    re.I,
)
_STATEMENT_TITLE = re.compile(
    r"^((unaudited|interim|condensed|consolidated|combined)\s+)*(balance sheets?|statements? of "
    r"(financial (condition|position)|operations|income|comprehensive|loss|"
    r"assets and liabilities|cash flows))",
    re.I,
)
_SIGNATURES = re.compile(r"^signatures?$", re.I)
_ABS = re.compile(r"\bRegulation AB\b")  # asset-backed issuers cite it throughout


@dataclass
class _Candidate:
    idx: int  # block index of the heading
    number: str  # "7", "1A"
    title: str
    body_start: int  # first block after the heading (and its title block, if split)
    part: str | None  # last "PART X" heading seen before it


# ---------- 1. noise ----------


def _drop_noise(blocks: list[RawBlock]) -> list[RawBlock]:
    """Page numbers, "Table of Contents" links and running page headers/footers."""

    def key(b: RawBlock) -> str:
        return re.sub(r"\d+", "#", b.text.lower())

    counts: dict[str, int] = {}
    for b in blocks:
        if b.kind == "text" and len(b.text) <= 100 and not b.bold:
            counts[key(b)] = counts.get(key(b), 0) + 1
    out = []
    for b in blocks:
        if b.kind == "text":
            if _PAGE_NUMBER.match(b.text) or _TOC_LINK.match(b.text):
                continue
            short_repeat = len(b.text) <= 100 and not b.bold and counts.get(key(b), 0) >= 5
            if short_repeat and not _ITEM_RE.match(b.text):
                continue
        out.append(b)
    return out


# ---------- 2. heading candidates ----------


def _candidates(blocks: list[RawBlock]) -> tuple[list[_Candidate], set[int]]:
    """Item headings, plus the indexes of all heading blocks (items, parts, split titles)."""
    cands: list[_Candidate] = []
    heading_blocks: set[int] = set()
    part = None
    for i, b in enumerate(blocks):
        if b.kind != "text" or len(b.text) > _MAX_HEADING:
            continue
        if m := _PART_RE.match(b.text):
            part = m.group(1).upper()
            heading_blocks.add(i)
            if not (m.group(2) and _ITEM_RE.match(m.group(2))):  # "PART I – ITEM 1. ..."
                continue
            text = m.group(2)
        else:
            text = b.text
        m = _ITEM_RE.match(text)
        if not m:
            continue
        number = (m.group(1) + (m.group(2) or "")).upper()
        title, body_start = m.group(3).strip(), i + 1
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        if (
            not title
            and nxt is not None
            and nxt.kind == "text"
            and len(nxt.text) <= 200
            and not _ITEM_RE.match(nxt.text)
            and not _PART_RE.match(nxt.text)
        ):
            title, body_start = nxt.text, i + 2  # "ITEM 7." and its title in two blocks
            heading_blocks.add(i + 1)
        title = re.sub(r"\(?continued\)?\s*$", "", title, flags=re.I).strip(" .:-–—")
        cands.append(_Candidate(i, number, title, body_start, part))
        heading_blocks.add(i)
    return cands, heading_blocks


# ---------- 3. align with the template ----------


def _title_score(title: str, slot: Slot) -> float:
    if not title:
        return 0.5
    overlap = len(title_words(title) & slot.keywords)
    score = min(1.0, overlap / min(3, len(slot.keywords)))
    if len(title) > len(slot.title) + 60:  # a sentence that mentions the item, not its heading
        score *= 0.5
    return score


def _align(
    blocks: list[RawBlock], cands: list[_Candidate], template: Template
) -> list[tuple[_Candidate, Slot]]:
    """Best in-order assignment of candidates to template slots (weighted longest chain)."""
    prefix = [0]
    for b in blocks:
        prefix.append(prefix[-1] + len(b.text))

    def chars_between(a: _Candidate, b_idx: int) -> int:
        return prefix[b_idx] - prefix[min(a.body_start, b_idx)]

    def content_weight(a: _Candidate, b_idx: int) -> float:
        return 0.2 + 0.8 * min(1.0, chars_between(a, b_idx) / 300)

    # Table-of-contents entries: other candidates right next to them.
    crowded = set()
    for i, c in enumerate(cands):
        near = 0
        for j in (i - 2, i - 1, i + 1, i + 2):
            if 0 <= j < len(cands):
                a, b = (cands[j], c) if j < i else (c, cands[j])
                near += chars_between(a, b.idx) < 100
        if near >= 2:
            crowded.add(i)

    slot_pos = {s.code: k for k, s in enumerate(template.slots)}
    pairs: list[tuple[int, Slot, float]] = []
    for i, c in enumerate(cands):
        for s in template.slots:
            if s.number != c.number:
                continue
            w = 0.2 + 0.8 * _title_score(c.title, s)
            if c.part and c.part != s.part:
                w *= 0.4
            if i in crowded:
                w *= 0.3
            pairs.append((i, s, w))

    best: list[float] = []
    prev: list[int | None] = []
    for p, (ci, s, w) in enumerate(pairs):
        best_p, prev_p = w, None
        for q in range(p):
            qi, qs, _ = pairs[q]
            if qi < ci and slot_pos[qs.code] < slot_pos[s.code]:
                score = best[q] + content_weight(cands[qi], cands[ci].idx) + w
                if score > best_p:
                    best_p, prev_p = score, q
        best.append(best_p)
        prev.append(prev_p)
    if not pairs:
        return []
    end = len(blocks)
    last = max(range(len(pairs)), key=lambda p: best[p] + content_weight(cands[pairs[p][0]], end))
    chain = []
    cur: int | None = last
    while cur is not None:
        chain.append((cands[pairs[cur][0]], pairs[cur][1]))
        cur = prev[cur]
    return chain[::-1]


# ---------- 4. status ----------


def _status(title: str, blocks: list[RawBlock], financial: bool) -> SectionStatus:
    text = " ".join(b.text for b in blocks)
    if not text:
        return SectionStatus.NOT_APPLICABLE
    if len(text) < 400 and (_NOT_APPLICABLE.search(text) or "reserved" in title.lower()):
        return SectionStatus.NOT_APPLICABLE
    # "...beginning on page F-1 and is incorporated herein by reference": a pointer
    if financial and len(text) < 1500 and _POINTER.search(text):
        return SectionStatus.POINTER
    if len(text) < 1500 and _BY_REFERENCE.search(text):
        return SectionStatus.BY_REFERENCE
    if len(text) < 1500 and _POINTER.search(text):
        return SectionStatus.POINTER
    return SectionStatus.PRESENT


# ---------- 5. assemble ----------


def _names_statement(b: RawBlock) -> bool:
    """A statement's title, alone or after the company name ("ACME, INC. CONSOLIDATED
    BALANCE SHEETS"), as a line of its own or as the first row of its table (but
    not of a table of contents: rows ending in page numbers)."""
    if b.kind == "table" and len(re.findall(r"\| \d{1,3} \|$", b.text, re.M)) >= 3:
        return False
    text = b.text.split("\n", 1)[0] if b.kind == "table" else b.text
    if len(text) > 200:
        return False
    return any(_STATEMENT_TITLE.match(text[m.start() :]) for m in re.finditer(r"\b\w", text))


def _is_subheading(b: RawBlock) -> bool:
    if b.kind != "text":
        return False
    letters = [ch for ch in b.text if ch.isalpha()]
    upper = len(letters) >= 4 and sum(ch.isupper() for ch in letters) >= 0.9 * len(letters)
    return (b.bold and len(b.text) <= 300) or (upper and len(b.text) <= 120)


def _to_blocks(raw: list[RawBlock]) -> list[Block]:
    """Consecutive paragraphs under the same subheading become one text block
    (paragraphs separated by a blank line); tables stay separate blocks."""
    out: list[Block] = []
    sub = None
    for b in raw:
        if _is_subheading(b):
            sub = b.text
            continue
        if b.kind == "table":
            out.append(Block(kind=BlockKind.TABLE, text=b.text, subheading=sub))
        elif out and out[-1].kind == BlockKind.TEXT and out[-1].subheading == sub:
            out[-1].text += "\n\n" + b.text
        else:
            out.append(Block(kind=BlockKind.TEXT, text=b.text, subheading=sub))
    return out


def _note_title(concept: str) -> str:
    name = concept.split(":", 1)[-1]
    name = re.sub(r"(Disclosure)?TextBlock$", "", name)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


def _find_f_pages(
    blocks: list[RawBlock], chain: list[tuple[_Candidate, Slot]], after: int
) -> tuple[int, int] | None:
    """[start, stop) of the financial statements printed at the end of the filing.

    The first "Index to Financial Statements" may just be the list in Item 15,
    so take the first start whose range holds statements (tables or notes)."""
    n = len(blocks)
    for start in range(after, n):
        b = blocks[start]
        if not (
            b.kind == "text"
            and len(b.text) <= 150
            and (b.bold or b.text.isupper())
            and (_F_PAGES_START.match(b.text) or _STATEMENT_TITLE.match(b.text))
        ):
            continue
        next_item = min((c.idx for c, _ in chain if c.idx > start), default=n)
        stop = next(
            (i for i in range(start + 1, next_item) if _SIGNATURES.match(blocks[i].text)),
            next_item,
        )
        if any(blocks[i].kind == "table" or blocks[i].note for i in range(start, stop)):
            return start, stop
    return None


def _add_financial(
    chain: list[tuple[_Candidate, Slot]], cands: list[_Candidate], template: Template
) -> list[tuple[_Candidate, Slot]]:
    """Banks often print the financial statements after MD&A, out of template order.
    If the in-order chain has no financial Item, add its best heading anyway."""
    fin = template.slot(template.financial_code)
    if not chain or any(s.code == fin.code for _, s in chain):
        return chain
    first = chain[0][0].idx  # before this: cover and table of contents
    later_parts = [c.idx for c, s in chain if s.part != fin.part]
    part_end = min(later_parts, default=None)
    used = {c.idx for c, _ in chain}
    options = [
        c
        for c in cands
        if c.number == fin.number
        and c.idx > first
        and c.idx not in used
        and (part_end is None or c.idx < part_end)
        and c.part in (None, fin.part)
        and _title_score(c.title, fin) >= 0.6
    ]
    if not options:
        return chain
    return sorted(chain + [(options[0], fin)], key=lambda cs: cs[0].idx)


def _structured(
    blocks: list[RawBlock],
    notes: dict[str, str],
    template: Template,
    chain: list[tuple[_Candidate, Slot]],
    heading_blocks: set[int],
) -> tuple[list[Section], list[str]]:
    n = len(blocks)
    owner: list[str | None] = [None] * n  # section key per block
    first = chain[0][0].idx
    for i in range(first):
        b = blocks[i]
        if i not in heading_blocks and b.kind == "text":  # the cover; drop the ToC table
            owner[i] = "cover"
    ranges: dict[str, tuple[int, int]] = {}
    for k, (cand, slot) in enumerate(chain):
        end = chain[k + 1][0].idx if k + 1 < len(chain) else n
        ranges[slot.code] = (cand.body_start, end)
        for i in range(cand.body_start, end):
            owner[i] = slot.code
    # Headings in use are structure, not content. Other "Item N" lines inside a
    # section stay as text (cross-references such as "Item 7 of this report...").
    used_headings = {i for i in heading_blocks if _PART_RE.match(blocks[i].text)}
    for cand, _ in chain:
        used_headings.update(range(cand.idx, cand.body_start))
    for i in used_headings:
        owner[i] = None

    titles = {slot.code: cand.title for cand, slot in chain}
    status: dict[str, SectionStatus] = {}
    fin = template.financial_code
    for code in ranges:
        own = [blocks[i] for i in range(n) if owner[i] == code and not blocks[i].note]
        status[code] = _status(titles[code], own, financial=code == fin)

    # No heading for the financial Item, but it comes before the first Item found
    # (10-Q: statements right after "PART I", MD&A is the first heading).
    warnings: list[str] = []
    slot_pos = {s.code: k for k, s in enumerate(template.slots)}
    if fin not in ranges and slot_pos[fin] < slot_pos[chain[0][1].code]:
        parts = [i for i in heading_blocks if i < first and _PART_RE.match(blocks[i].text)]
        stmts = [i for i in range(first) if _names_statement(blocks[i])]
        start = max(parts) + 1 if parts else (stmts[0] if stmts else None)
        region = range(start, first) if start is not None else range(0)
        if any(blocks[i].note or blocks[i].kind == "table" for i in region):
            for i in region:
                if i not in used_headings:
                    owner[i] = fin
            ranges[fin] = (region.start, first)
            titles[fin] = template.slot(fin).title
            status[fin] = SectionStatus.PRESENT

    # Financial statements at the end of the filing ("F-pages"): Item 8 points
    # there, or is too short to hold them (it may still carry quarterly data).
    fin_text = " ".join(blocks[i].text for i in range(n) if owner[i] == fin and not blocks[i].note)
    if (
        status.get(fin) != SectionStatus.PRESENT
        or len(fin_text) < 1500
        or _POINTER.search(fin_text[:600])
    ):
        found = _find_f_pages(blocks, chain, ranges[fin][1] if fin in ranges else first)
        if found is not None:
            start, stop = found
            for i in range(start, stop):
                if i not in used_headings:
                    owner[i] = fin
            status[fin] = SectionStatus.PRESENT
            ranges.setdefault(fin, (start, stop))
            titles.setdefault(fin, blocks[start].text)
        elif status.get(fin) != SectionStatus.PRESENT or len(fin_text) < 1500:
            # (a full Item 8 that merely opens with its own index needs no F-pages)
            warnings.append(f"{fin} is {status.get(fin, SectionStatus.MISSING)}; no F-pages found")

    # Signatures, power of attorney and the like after the last Item: not content.
    last_code, last_start = chain[-1][1].code, chain[-1][0].body_start
    sig = next((i for i in range(last_start, n) if _SIGNATURES.match(blocks[i].text)), None)
    if sig is not None:
        for i in range(sig, n):
            if owner[i] == last_code:
                owner[i] = None

    fin_start = min((i for i in range(n) if owner[i] == fin), default=n)
    sections = _sections(blocks, owner, notes, template, titles, status, notes_from=fin_start)
    return sections, warnings


def _sections(
    blocks: list[RawBlock],
    owner: list[str | None],
    notes: dict[str, str],
    template: Template,
    titles: dict[str, str],
    status: dict[str, SectionStatus],
    notes_from: int,
) -> list[Section]:
    """Sections from each block's owner. Notes to the financial statements (from
    notes_from on) become one section per XBRL TextBlock, after the financial Item."""
    n = len(blocks)
    fin = template.financial_code
    note_blocks: dict[str, list[RawBlock]] = {}
    for i, b in enumerate(blocks):
        if b.note and owner[i] not in (None, "cover") and i >= notes_from:
            note_blocks.setdefault(b.note, []).append(b)
            owner[i] = f"note:{b.note}"

    fin_name = template.name(template.slot(fin))
    note_sections = []
    for key, nb in note_blocks.items():
        title = _note_title(notes.get(key, ""))
        if nb and nb[0].kind == "text" and len(nb[0].text) <= 200:
            title, nb = nb[0].text, nb[1:]
        if nb:
            note_sections.append(
                Section(
                    name=f"{fin_name} › {title}",
                    code=f"{fin}.note",
                    title=title,
                    blocks=_to_blocks(nb),
                )
            )

    def blocks_of(code: str) -> list[Block]:
        return _to_blocks([blocks[i] for i in range(n) if owner[i] == code])

    sections = [Section(name="Cover", code="cover", blocks=blocks_of("cover"))]
    for slot in template.slots:
        if slot.code not in status:
            sections.append(
                Section(name=template.name(slot), code=slot.code, status=SectionStatus.MISSING)
            )
        else:
            sections.append(
                Section(
                    name=template.name(slot),
                    code=slot.code,
                    title=titles.get(slot.code),
                    status=status[slot.code],
                    blocks=blocks_of(slot.code),
                )
            )
        if slot.code == fin:
            sections.extend(note_sections)
    if other := blocks_of(OTHER):
        sections.append(Section(name="Other", code=OTHER, blocks=other))
    return sections


def _from_index(
    raw: list[RawBlock], blocks: list[RawBlock], notes: dict[str, str], template: Template
) -> list[Section] | None:
    """Filings with an index of Items and pages instead of Item headings (sec_index)."""
    if not read_page_numbers(raw):
        return None
    layout = map_from_index(blocks, template)
    if layout is None:
        return None
    fin = template.financial_code
    status: dict[str, SectionStatus] = {}
    for code, title in layout.titles.items():
        mine = [b for b, o in zip(blocks, layout.owner, strict=True) if o == code]
        own = [b for b in mine if not b.note]
        if code == fin and len(own) < len(mine):
            status[code] = SectionStatus.PRESENT  # statements and notes
        elif not own:
            status[code] = SectionStatus.POINTER  # e.g. Legal Proceedings: "see Note 12"
        else:
            status[code] = _status(title, own, financial=code == fin)
    for code in layout.not_applicable:
        status[code] = SectionStatus.NOT_APPLICABLE
    return _sections(blocks, layout.owner, notes, template, layout.titles, status, notes_from=0)


def _cover_share(sections: list[Section]) -> float:
    total = sum(len(b.text) for s in sections for b in s.blocks)
    cover = sum(len(b.text) for s in sections if s.code == "cover" for b in s.blocks)
    return cover / (total or 1)


def _unstructured(blocks: list[RawBlock]) -> list[Section]:
    out = [
        Block(kind=BlockKind.TABLE if b.kind == "table" else BlockKind.TEXT, text=b.text)
        for b in blocks
    ]
    return [Section(name="Full Document", blocks=out)]


# ---------- cover page data (XBRL dei:) ----------


def _parse_date(text: str) -> date | None:
    t = re.sub(r"\s+", " ", text.replace(",", ", ")).replace(" ,", ",").strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y", "%d %B %Y", "%B %d %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def _apply_dei(meta: DocumentMetadata, dei: dict[str, str]) -> DocumentMetadata:
    """Fiscal year/period as the company reports them (non-calendar fiscal years)."""
    update: dict = {}
    fy = dei.get("DocumentFiscalYearFocus", "")
    if re.fullmatch(r"\d{4}", fy):
        update["fiscal_year"] = int(fy)
    fp = dei.get("DocumentFiscalPeriodFocus", "").upper()
    if fp in {"FY", "Q1", "Q2", "Q3", "Q4"}:
        update["fiscal_period"] = fp
    if end := _parse_date(dei.get("DocumentPeriodEndDate", "")):
        update["period_of_report"] = end
    return meta.model_copy(update=update) if update else meta


# ---------- entry points ----------


def _build(
    meta: DocumentMetadata,
    raw: list[RawBlock],
    notes: dict[str, str],
    has_xbrl: bool,
) -> ParsedDocument:
    blocks = _drop_noise(raw)
    template = TEMPLATES.get(meta.form_type.value)

    def unstructured(warnings: list[str]) -> ParsedDocument:
        return ParsedDocument(
            metadata=meta,
            layout=DocLayout.UNSTRUCTURED,
            sections=_unstructured(blocks),
            warnings=warnings,
        )

    if template is None:
        return unstructured([])

    def structured(sections: list[Section], warnings: list[str]) -> ParsedDocument:
        missing = [
            s.code for s in sections if s.status == SectionStatus.MISSING and s.code in template.key
        ]
        if missing:
            warnings = [*warnings, "missing: " + ", ".join(missing)]
        return ParsedDocument(
            metadata=meta, layout=DocLayout.SEC_ITEMS, sections=sections, warnings=warnings
        )

    if not has_xbrl and sum(len(_ABS.findall(b.text)) for b in blocks) >= 2:
        return unstructured(["asset-backed issuer (Regulation AB): no standard Items"])

    # 1. Item headings, when they cover the filing.
    cands, heading_blocks = _candidates(blocks)
    chain = _add_financial(_align(blocks, cands, template), cands, template)
    by_heading = None
    if len(chain) >= _MIN_ITEMS:
        by_heading = _structured(blocks, notes, template, chain, heading_blocks)
        if _cover_share(by_heading[0]) <= _MAX_COVER_SHARE:
            return structured(*by_heading)
    # 2. An index of Items and page numbers (GE, banks, combined utility filings).
    if (sections := _from_index(raw, blocks, notes, template)) is not None:
        return structured(sections, ["sections mapped from the filing's index"])
    if by_heading is not None:
        sections, warnings = by_heading
        note = f"Items cover little of the filing ({_cover_share(sections):.0%} in cover)"
        return structured(sections, [*warnings, note])
    return unstructured([f"only {len(chain)} {template.form} Items found"])


def parse_sec_html(raw: RawDocument) -> ParsedDocument:
    content = parse_html(raw.content)
    meta = _apply_dei(raw.metadata, content.dei)
    return _build(meta, content.blocks, content.notes, content.has_xbrl)


def parse_sec_text(raw: RawDocument) -> ParsedDocument:
    return _build(raw.metadata, parse_text(raw.content), {}, has_xbrl=False)
