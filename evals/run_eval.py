"""Retrieval eval: does top-k contain chunks from the expected ticker/section?

    uv run python evals/run_eval.py

Extend with answer-quality grading (LLM judge vs reference_answer) once
retrieval hit-rate is stable.
"""

import json
from pathlib import Path

from finrag_core.config import get_settings
from rag_service.api.deps import get_known_tickers, get_retriever
from rag_service.retrieval import parse_query

GOLDEN = Path(__file__).parent / "golden.jsonl"


def main() -> None:
    retriever, known = get_retriever(), get_known_tickers()
    k = get_settings().retrieval_top_k
    cases = [json.loads(line) for line in GOLDEN.read_text().splitlines() if line.strip()]
    hits = 0
    for case in cases:
        pq = parse_query(case["question"], known)
        chunks = retriever.retrieve(case["question"], pq.filters, k)
        ok = any(
            c.ticker in case["expected_tickers"]
            and any((c.section or "").startswith(s) for s in case["expected_sections"])
            for c in chunks
        )
        hits += ok
        shown = pq.filters.model_dump(exclude_none=True)
        print(f"{'PASS' if ok else 'FAIL'}  {case['id']}  filters={shown}")
    print(f"\nhit@{k}: {hits}/{len(cases)}")


if __name__ == "__main__":
    main()
