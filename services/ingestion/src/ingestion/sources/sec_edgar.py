"""SEC EDGAR filings (10-K, 10-Q, 8-K), discovered from EDGAR's daily index.

Discovery for a date range:
  1. For each quarter in the range, list its daily-index folder (index.json) to
     see which daily files exist (no files on weekends/holidays).
  2. Read each day's master.YYYYMMDD.idx: every filing made that day, for all
     companies. Keep the requested forms (and tickers, if given).
  3. For each company that filed something, read its submissions JSON once for
     what the index lacks: primary document, period of report, ticker.

So a run costs ~1 request per day + 1 per filing company, instead of 1 per
company in the market.

SEC fair-access rules: max 10 req/s and a descriptive User-Agent with
contact info. https://www.sec.gov/os/accessing-edgar-data
"""

import logging
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time
from functools import cached_property
from pathlib import PurePosixPath

from finrag_core.schemas import DocumentMetadata, FormType, RawDocument, SourceType
from finrag_core.storage.raw import SecReportFile, get_sec_report_storage

from ingestion.sources.base import BaseSource

log = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
DAILY_INDEX_DIR = "https://www.sec.gov/Archives/edgar/daily-index/{year}/QTR{qtr}/"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{doc}"

_FORM_MAP = {"10-K": FormType.TEN_K, "10-Q": FormType.TEN_Q, "8-K": FormType.EIGHT_K}
# master.20261123.idx (current); master.941003.idx (1990s naming)
_MASTER_FILE_RE = re.compile(r"^master\.(\d{8}|\d{6})\.idx$")


@dataclass(frozen=True)
class IndexEntry:
    """One row of a daily master index."""

    cik: str  # zero-padded to 10 digits
    company: str
    form: str
    filing_date: date
    accession: str


def parse_master_index(text: str) -> Iterator[IndexEntry]:
    """Rows look like `320193|Apple Inc.|10-K|20261123|edgar/data/320193/0000320193-26-000123.txt`.
    Header lines don't have 5 fields with a numeric CIK, so they're skipped."""
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) != 5 or not parts[0].strip().isdigit():
            continue
        cik, company, form, filed, filename = (p.strip() for p in parts)
        filed = filed.replace("-", "")  # quarterly indexes use YYYY-MM-DD
        yield IndexEntry(
            cik=cik.zfill(10),
            company=company,
            form=form,
            filing_date=datetime.strptime(filed, "%Y%m%d").date(),
            accession=PurePosixPath(filename).stem,
        )


def _quarters(start: date, end: date) -> Iterator[tuple[int, int]]:
    year, qtr = start.year, (start.month - 1) // 3 + 1
    while (year, qtr) <= (end.year, (end.month - 1) // 3 + 1):
        yield year, qtr
        year, qtr = (year + 1, 1) if qtr == 4 else (year, qtr + 1)


def _index_file_date(name: str) -> date | None:
    m = _MASTER_FILE_RE.match(name)
    if not m:
        return None
    digits = m.group(1)
    if len(digits) == 6:  # YYMMDD
        yy = int(digits[:2])
        digits = f"{1900 + yy if yy >= 90 else 2000 + yy}{digits[2:]}"
    return datetime.strptime(digits, "%Y%m%d").date()


@dataclass
class _CompanyFilings:
    ticker: str | None
    name: str | None
    rows: dict[str, dict]  # accession -> {"primaryDocument", "reportDate"}


class SecEdgarSource(BaseSource):
    name = "sec_edgar"

    def __init__(self, user_agent: str, max_rps: float = 8.0):
        if not user_agent or "@" not in user_agent:
            raise ValueError(
                "SEC_USER_AGENT must be set to '<App name> <contact email>' "
                "(SEC rejects requests without it)"
            )
        super().__init__(user_agent=user_agent, max_rps=min(max_rps, 10.0))

    # ---------- tickers ----------

    @cached_property
    def _ticker_index(self) -> dict[str, dict]:
        data = self._get(TICKERS_URL).json()
        return {row["ticker"].upper(): row for row in data.values()}

    def resolve_cik(self, ticker: str) -> tuple[str, str]:
        row = self._ticker_index.get(ticker.upper())
        if not row:
            raise ValueError(f"Unknown ticker: {ticker}")
        return str(row["cik_str"]).zfill(10), row["title"]

    # ---------- daily index ----------

    def iter_index(self, start_date: date, end_date: date) -> Iterator[IndexEntry]:
        """Every filing (all companies, all forms) filed in the date range."""
        for year, qtr in _quarters(start_date, end_date):
            folder = DAILY_INDEX_DIR.format(year=year, qtr=qtr)
            items = self._get(folder + "index.json").json()["directory"]["item"]
            days = sorted(
                (d, item["name"])
                for item in items
                if (d := _index_file_date(item["name"])) and start_date <= d <= end_date
            )
            for _, name in days:
                text = self._get(folder + name).content.decode("latin-1")
                yield from parse_master_index(text)

    # ---------- per-company details ----------

    def _company_filings(self, cik: str, start_date: date, end_date: date) -> _CompanyFilings:
        """What the index lacks, from the company's submissions JSON. Older filings
        are in extra pages; only pages overlapping the date range are fetched."""
        data = self._get(SUBMISSIONS_URL.format(cik=cik)).json()
        tables = [data["filings"]["recent"]]
        for page in data["filings"].get("files", []):
            if (
                date.fromisoformat(page["filingFrom"]) <= end_date
                and date.fromisoformat(page["filingTo"]) >= start_date
            ):
                tables.append(self._get(SUBMISSIONS_PAGE_URL.format(name=page["name"])).json())

        rows: dict[str, dict] = {}
        for t in tables:
            for i, acc in enumerate(t["accessionNumber"]):
                rows[acc] = {
                    "primaryDocument": t["primaryDocument"][i],
                    "reportDate": t["reportDate"][i],
                }
        tickers = data.get("tickers") or []
        return _CompanyFilings(
            ticker=tickers[0].upper() if tickers else None, name=data.get("name"), rows=rows
        )

    # ---------- BaseSource ----------

    def discover(
        self,
        start_date: date,
        end_date: date,
        forms: list[str] | None = None,
        tickers: list[str] | None = None,
    ) -> Iterator[DocumentMetadata]:
        """Filings with start_date <= filing date <= end_date, for all companies, or
        only `tickers` if given."""
        if start_date > end_date:
            raise ValueError(f"start_date {start_date} is after end_date {end_date}")
        wanted_forms = set(forms or ["10-K", "10-Q"])
        # cik -> the ticker the caller asked for
        wanted_ciks = {self.resolve_cik(t)[0]: t.upper() for t in tickers} if tickers else None

        by_cik: dict[str, list[IndexEntry]] = defaultdict(list)
        for e in self.iter_index(start_date, end_date):
            if e.form in wanted_forms and (wanted_ciks is None or e.cik in wanted_ciks):
                by_cik[e.cik].append(e)
        log.info(
            "index: %d filings from %d companies",
            sum(len(v) for v in by_cik.values()),
            len(by_cik),
        )

        for cik, entries in by_cik.items():
            try:
                company = self._company_filings(cik, start_date, end_date)
            except Exception:  # one company's lookup failing shouldn't stop the run
                log.exception("submissions lookup failed for CIK %s; skipping its filings", cik)
                continue
            ticker = wanted_ciks[cik] if wanted_ciks else company.ticker
            for e in entries:
                row = company.rows.get(e.accession)
                if row is None:
                    log.warning("%s (CIK %s) not in submissions JSON; skipping", e.accession, cik)
                    continue
                yield self._metadata(e, row, ticker, company.name or e.company)

    def _metadata(
        self, e: IndexEntry, row: dict, ticker: str | None, company: str
    ) -> DocumentMetadata:
        report_date = row["reportDate"] or None
        period = date.fromisoformat(report_date) if report_date else None
        return DocumentMetadata(
            source=SourceType.SEC_EDGAR,
            source_doc_id=e.accession,
            ticker=ticker,
            cik=e.cik,
            company_name=company,
            form_type=_FORM_MAP.get(e.form, FormType.OTHER),
            fiscal_year=period.year if period else None,
            fiscal_period=_fiscal_period(e.form, period),
            period_of_report=period,
            filing_date=e.filing_date,
            url=ARCHIVE_URL.format(
                cik_int=int(e.cik),
                acc_nodash=e.accession.replace("-", ""),
                doc=row["primaryDocument"],
            ),
            title=f"{company} {e.form} ({report_date or e.filing_date})",
        )

    def fetch(self, meta: DocumentMetadata) -> RawDocument:
        assert meta.url
        resp = self._get(meta.url)
        ctype = resp.headers.get("content-type", "text/html").split(";")[0]
        return RawDocument(metadata=meta, content=resp.content, content_type=ctype)

    def store(self, raw: RawDocument) -> tuple[str, str]:
        """DATASET_ROOT/10K_REPORT/2026/11/23/10k_report.20261123.AAPL.<accession>
        (companies without a ticker use their CIK: ...20261123.CIK0001234567.<accession>)."""
        m = raw.metadata
        if m.filing_date is None:
            raise ValueError(f"{m.source_doc_id}: no filing date, can't place it in storage")
        storage = get_sec_report_storage(m.form_type.value)
        path = storage.save(
            SecReportFile(
                ts=datetime.combine(m.filing_date, time()),
                ticker=m.ticker or f"CIK{m.cik}",
                accession=m.source_doc_id,
                report_type=m.form_type.value,
                content=raw.content,
            )
        )
        return storage.dataset, storage.relative(path)


def _fiscal_period(form: str, period: date | None) -> str | None:
    if form == "10-K":
        return "FY"
    if form == "10-Q" and period:
        # Calendar-quarter approximation; companies with non-calendar fiscal
        # years (e.g. AAPL) need the XBRL `DocumentFiscalPeriodFocus` instead.
        return f"Q{(period.month - 1) // 3 + 1}"
    return None
