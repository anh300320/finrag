from finrag_core.schemas import Citation
from finrag_core.vectorstore import SearchFilters
from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    filters: SearchFilters | None = Field(
        default=None, description="Explicit filters; override what's parsed from the question"
    )
    top_k: int | None = Field(default=None, ge=1, le=30)


class QueryResponse(BaseModel):
    answer: str
    citations: list[Citation]
    filters: SearchFilters
