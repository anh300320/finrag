from rag_service.retrieval import parse_query

KNOWN = {"AAPL", "MSFT", "NVDA"}


def test_extracts_ticker_year_form():
    f = parse_query("What risk factors did AAPL list in its 2023 10-K?", KNOWN).filters
    assert f.tickers == ["AAPL"]
    assert f.fiscal_years == [2023]
    assert f.form_types == ["10-K"]


def test_ignores_unknown_uppercase_words():
    f = parse_query("How does the CEO view AI spending at MSFT?", KNOWN).filters
    assert f.tickers == ["MSFT"]


def test_quarter_and_short_fy():
    f = parse_query("NVDA data center revenue Q3 FY25", KNOWN).filters
    assert f.fiscal_period == "Q3"
    assert f.fiscal_years == [2025]


def test_no_filters():
    assert parse_query("explain free cash flow", KNOWN).filters.is_empty()
