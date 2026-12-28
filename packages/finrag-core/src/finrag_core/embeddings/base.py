from dataclasses import dataclass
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
        self.specials: int = len(self._tokenizer.encode("").ids)
        self.max_tokens: int = truncation["max_length"] - self.specials

    def count(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)

    def input_length(self, text: str) -> int:
        """Tokens the model actually runs on for `text`: special tokens
        included, and no more than the limit, since longer input is cut off."""
        return min(self.count(text), self.max_tokens) + self.specials


@dataclass(frozen=True)
class TextToEmbed:
    """One text to embed, with what batching needs to know about it."""

    position: int  # where its vector goes in the result
    text: str
    tokens: int  # TokenCounter.input_length(text)


def length_sorted_batches(
    inputs: list[TextToEmbed], max_batch_tokens: int
) -> list[list[TextToEmbed]]:
    """Batches of `inputs` that waste little work on padding.

    A batch is padded to its longest input, so inputs are sorted by token
    count (equal counts keep their order) and each batch holds as many as fit
    in `max_batch_tokens` once padded: batch size x longest. An input over the
    budget gets a batch of its own.
    """
    batches: list[list[TextToEmbed]] = []
    batch: list[TextToEmbed] = []
    for x in sorted(inputs, key=lambda x: x.tokens):
        # Sorted ascending, so x is the longest in the batch it joins.
        if batch and x.tokens * (len(batch) + 1) > max_batch_tokens:
            batches.append(batch)
            batch = []
        batch.append(x)
    if batch:
        batches.append(batch)
    return batches


class FastEmbedEmbedder:
    """Local ONNX embeddings via fastembed (no GPU, no API key).

    Swap for another implementation (Voyage, OpenAI, etc.) by implementing
    the `Embedder` protocol. Re-index everything if you change models.
    """

    def __init__(self, model_name: str, dim: int, batch_tokens: int = 2048):
        from fastembed import TextEmbedding

        self.model_name = model_name
        self.dim = dim
        self.batch_tokens = batch_tokens
        self._model = TextEmbedding(model_name=model_name)
        # fastembed has no public accessor for the tokenizer it embeds with.
        self._counter = TokenCounter(self._model.model.tokenizer)  # type: ignore[attr-defined]
        self.max_tokens = self._counter.max_tokens

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Vectors for `texts`, in the same order. Inputs are embedded in
        batches of similar length (see length_sorted_batches): on CPU, padding
        short chunks up to long ones was most of the cost of batching."""
        inputs = [TextToEmbed(i, t, self._counter.input_length(t)) for i, t in enumerate(texts)]
        vectors: list[list[float]] = [[] for _ in texts]
        for batch in length_sorted_batches(inputs, self.batch_tokens):
            embedded = self._model.passage_embed([x.text for x in batch], batch_size=len(batch))
            for x, v in zip(batch, embedded, strict=True):
                vectors[x.position] = v.tolist()
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()

    def count_tokens(self, text: str) -> int:
        """Tokens of `text` as this model sees it, without the special tokens."""
        return self._counter.count(text)


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    return FastEmbedEmbedder(s.embedding_model, s.embedding_dim, s.embedding_batch_tokens)
