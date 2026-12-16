"""The Items each SEC form must contain, in order (Form 10-K / 10-Q instructions,
Regulation S-K). The parser looks for these headings in the filing; the
template fixes the order, the filing only has to roughly match the titles."""

import re
from dataclasses import dataclass, field

_STOPWORDS = {"and", "of", "the", "for", "in", "on", "to", "a", "an", "about", "with", "by", "s"}


def title_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if w not in _STOPWORDS}


@dataclass(frozen=True)
class Slot:
    code: str  # "10K.7", "10Q.P1.2"
    part: str  # "I".."IV"
    number: str  # "7", "1A"
    title: str
    aliases: tuple[str, ...] = ()  # extra words that identify the item, e.g. "md"
    keywords: frozenset[str] = field(init=False)

    def __post_init__(self):
        words = title_words(self.title) | set(self.aliases)
        object.__setattr__(self, "keywords", frozenset(words))


@dataclass(frozen=True)
class Template:
    form: str
    slots: tuple[Slot, ...]
    financial_code: str  # where the financial statements and notes belong
    key: frozenset[str]  # Items worth a warning when not found
    show_part: bool  # 10-Q item numbers repeat across parts, so names include the part

    def name(self, slot: Slot) -> str:
        item = f"Item {slot.number}. {slot.title}"
        return f"Part {slot.part}, {item}" if self.show_part else item

    def slot(self, code: str) -> Slot:
        return next(s for s in self.slots if s.code == code)


_MDNA = "Management's Discussion and Analysis of Financial Condition and Results of Operations"

TEN_K = Template(
    form="10-K",
    financial_code="10K.8",
    key=frozenset({"10K.1", "10K.1A", "10K.7", "10K.8"}),
    show_part=False,
    slots=tuple(
        Slot(f"10K.{n}", part, n, title, aliases)
        for part, n, title, aliases in [
            ("I", "1", "Business", ()),
            ("I", "1A", "Risk Factors", ()),
            ("I", "1B", "Unresolved Staff Comments", ()),
            ("I", "1C", "Cybersecurity", ("cyber", "security")),
            ("I", "2", "Properties", ()),
            ("I", "3", "Legal Proceedings", ()),
            ("I", "4", "Mine Safety Disclosures", ()),
            (
                "II",
                "5",
                "Market for Registrant's Common Equity, Related Stockholder Matters and "
                "Issuer Purchases of Equity Securities",
                (),
            ),
            ("II", "6", "[Reserved]", ("selected", "reserved")),
            ("II", "7", _MDNA, ("md",)),
            ("II", "7A", "Quantitative and Qualitative Disclosures About Market Risk", ()),
            ("II", "8", "Financial Statements and Supplementary Data", ()),
            (
                "II",
                "9",
                "Changes in and Disagreements with Accountants on Accounting and "
                "Financial Disclosure",
                (),
            ),
            ("II", "9A", "Controls and Procedures", ()),
            ("II", "9B", "Other Information", ()),
            ("II", "9C", "Disclosure Regarding Foreign Jurisdictions that Prevent Inspections", ()),
            ("III", "10", "Directors, Executive Officers and Corporate Governance", ()),
            ("III", "11", "Executive Compensation", ()),
            (
                "III",
                "12",
                "Security Ownership of Certain Beneficial Owners and Management and "
                "Related Stockholder Matters",
                (),
            ),
            (
                "III",
                "13",
                "Certain Relationships and Related Transactions, and Director Independence",
                (),
            ),
            ("III", "14", "Principal Accountant Fees and Services", ()),
            ("IV", "15", "Exhibits and Financial Statement Schedules", ()),
            ("IV", "16", "Form 10-K Summary", ()),
        ]
    ),
)

TEN_Q = Template(
    form="10-Q",
    financial_code="10Q.P1.1",
    key=frozenset({"10Q.P1.1", "10Q.P1.2"}),
    show_part=True,
    slots=tuple(
        Slot(f"10Q.P{1 if part == 'I' else 2}.{n}", part, n, title, aliases)
        for part, n, title, aliases in [
            ("I", "1", "Financial Statements", ()),
            ("I", "2", _MDNA, ("md",)),
            ("I", "3", "Quantitative and Qualitative Disclosures About Market Risk", ()),
            ("I", "4", "Controls and Procedures", ()),
            ("II", "1", "Legal Proceedings", ()),
            ("II", "1A", "Risk Factors", ()),
            ("II", "2", "Unregistered Sales of Equity Securities and Use of Proceeds", ()),
            ("II", "3", "Defaults Upon Senior Securities", ()),
            ("II", "4", "Mine Safety Disclosures", ()),
            ("II", "5", "Other Information", ()),
            ("II", "6", "Exhibits", ()),
        ]
    ),
)

TEMPLATES = {"10-K": TEN_K, "10-Q": TEN_Q}
