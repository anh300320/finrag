import logging
from datetime import date

import typer
from finrag_core.config import get_settings
from finrag_core.db import init_db as _init_db

from ingestion.pipeline import Indexer, download_source, parse_downloaded
from ingestion.sources import SecEdgarSource

app = typer.Typer(help="FinRAG ingestion CLI", no_args_is_help=True)


@app.callback()
def _setup(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@app.command("init-db")
def init_db() -> None:
    """Apply database migrations and create the vector collection."""
    from finrag_core.vectorstore import get_vector_store

    _init_db()
    get_vector_store().ensure_collection()
    typer.echo("Database and vector collection ready.")


def _parse_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise typer.BadParameter(f"{value!r} is not a YYYY-MM-DD date", param_hint=name) from e


@app.command()
def download(
    start_date: str = typer.Option(..., "--start-date", help="First filing date, YYYY-MM-DD"),
    end_date: str = typer.Option(..., "--end-date", help="Last filing date (inclusive)"),
    forms: list[str] = typer.Option(["10-K", "10-Q"], "--forms", "-f", help="Repeatable"),
    ticker: list[str] | None = typer.Option(
        None, "--ticker", "-t", help="Only these tickers instead of all companies (repeatable)"
    ),
    force: bool = typer.Option(False, help="Download again even if already on disk"),
    then_index: bool = typer.Option(False, "--index", help="Run the index step afterwards"),
) -> None:
    """Step 1: download SEC EDGAR filings filed between two dates into raw storage."""
    start = _parse_date(start_date, "--start-date")
    end = _parse_date(end_date, "--end-date")
    if start > end:
        raise typer.BadParameter("must not be after --end-date", param_hint="--start-date")

    s = get_settings()
    src = SecEdgarSource(s.sec_user_agent, s.sec_max_rps)
    try:
        tickers = [t.upper() for t in ticker] if ticker else None
        for t in tickers or []:
            try:
                src.resolve_cik(t)
            except ValueError as e:
                raise typer.BadParameter(str(e), param_hint="--ticker") from e
        who = ", ".join(tickers) if tickers else "all companies"
        typer.echo(f"Filings from {start} to {end}, forms {forms}, {who}")
        stats = download_source(
            src, force=force, start_date=start, end_date=end, forms=forms, tickers=tickers
        )
        typer.echo(f"download: {stats}")
    finally:
        src.close()
    if then_index:
        index()


@app.command()
def parse(
    ticker: str | None = typer.Option(None, "--ticker", "-t"),
    form: str | None = typer.Option(None, "--form", "-f", help="e.g. 10-K"),
    limit: int | None = typer.Option(None),
    workers: int | None = typer.Option(None, help="Parallel processes (default: up to 8)"),
) -> None:
    """Parse downloaded filings and save them as JSON under <FORM>_PARSED; no indexing.

    For checking the parser: open the JSON files, or compare runs after a change.
    """
    stats = parse_downloaded(ticker=ticker, form_type=form, limit=limit, workers=workers)
    typer.echo(f"parsed {stats.parsed}, failed {stats.failed}")
    typer.echo("layouts: " + ", ".join(f"{k} {v}" for k, v in stats.layouts.most_common()))
    if stats.warnings:
        typer.echo("warnings:")
        for w, count in stats.warnings.most_common(15):
            typer.echo(f"  {count:6}  {w}")
    for e in stats.errors[:20]:
        typer.echo(f"  error: {e}")


@app.command()
def index(
    ticker: str | None = typer.Option(None, "--ticker", "-t"),
    form: str | None = typer.Option(None, "--form", "-f", help="e.g. 10-K"),
    retry_failed: bool = typer.Option(False, help="Also retry documents that failed before"),
    reindex: bool = typer.Option(False, help="Also re-index documents already indexed"),
    limit: int | None = typer.Option(None),
) -> None:
    """Step 2: parse, chunk, embed and index downloaded documents from raw storage."""
    stats = Indexer(get_settings()).index_pending(
        ticker=ticker, form_type=form, retry_failed=retry_failed, reindex=reindex, limit=limit
    )
    typer.echo(f"index: {stats}")


@app.command()
def datasets(
    report_type: str | None = typer.Argument(None, help="e.g. 10-K"),
    on: str | None = typer.Option(None, "--date", help="YYYY-MM-DD"),
) -> None:
    """List dataset folders under DATASET_ROOT, or one report type's files for a date."""
    from pathlib import Path

    from finrag_core.storage.raw import get_sec_report_storage

    if report_type is None:
        root = Path(get_settings().dataset_root).expanduser().resolve()
        typer.echo(f"DATASET_ROOT = {root}")
        for p in sorted(root.iterdir() if root.is_dir() else []):
            if p.is_dir():
                typer.echo(f"  {p.name}")
        return
    if on is None:
        raise typer.BadParameter("--date is required when a report type is given")
    files = list(get_sec_report_storage(report_type).load_for_date(date.fromisoformat(on)))
    for f in files:
        typer.echo(f"{f.ts:%Y-%m-%d}  {f.ticker:6}  {f.accession}  {len(f.content()):>10,} bytes")
    typer.echo(f"{len(files)} file(s)")


if __name__ == "__main__":
    app()
