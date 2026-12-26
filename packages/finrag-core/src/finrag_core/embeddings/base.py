from functools import lru_cache
from typing import Protocol

from tokenizers import Tokenizer

from finrag_core.config import get_settings


class Embedder(Protocol):
    dim: int
    max_tokens: int  # most tokens one input may have, as count_tokens counts them

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...

    def count_tokens(self, text: str) -> int: ...


class TokenCounter:
    """Counts tokens the way the embedding model sees them.

    Counts leave out the special tokens the model adds to every input
    ([CLS] and [SEP] for BERT-style models), and max_tokens is the model's
    input limit minus those, so `count_tokens(text) <= max_tokens` means the
    model reads all of `text`. Inputs longer than that are cut off silently
    when embedded.
    """

    def __init__(self, tokenizer: Tokenizer) -> None:
        truncation = tokenizer.truncation
        if not truncation:
            raise ValueError("tokenizer has no truncation set, so its input limit is unknown")
        # A copy: the model's own tokenizer must keep truncating, but counting
        # must not, or nothing would ever count as more than the limit.
        self._tokenizer = Tokenizer.from_str(tokenizer.to_str())
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()
        specials = len(self._tokenizer.encode("").ids)
        self.max_tokens: int = truncation["max_length"] - specials

    def count(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)


class FastEmbedEmbedder:
    """Local ONNX embeddings via fastembed (no GPU, no API key).

    Swap for another implementation (Voyage, OpenAI, etc.) by implementing
    the `Embedder` protocol. Re-index everything if you change models.
    """

    def __init__(self, model_name: str, dim: int):
        from fastembed import TextEmbedding

        self.model_name = model_name
        self.dim = dim
        self._model = TextEmbedding(model_name=model_name)
        # fastembed has no public accessor for the tokenizer it embeds with.
        self._counter = TokenCounter(self._model.model.tokenizer)  # type: ignore[attr-defined]
        self.max_tokens = self._counter.max_tokens

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.passage_embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()

    def count_tokens(self, text: str) -> int:
        """Tokens of `text` as this model sees it, without the special tokens."""
        return self._counter.count(text)


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    return FastEmbedEmbedder(s.embedding_model, s.embedding_dim)
