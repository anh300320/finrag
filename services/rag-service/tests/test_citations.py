from finrag_core.schemas import RetrievedChunk
from rag_service.generation.citations import extract_citations


def _c(i: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"c{i}", text=f"body {i}", context_header="hdr", score=1.0, ticker="AAPL"
    )


def test_maps_markers_and_ignores_out_of_range():
    chunks = [_c(1), _c(2), _c(3)]
    cites = extract_citations("Sales rose [2]. Margins fell [1, 3]. Bogus [9].", chunks)
    assert [c.index for c in cites] == [1, 2, 3]
    assert cites[0].snippet == "body 1"
