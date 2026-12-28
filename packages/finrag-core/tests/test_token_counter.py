import numpy as np
import pytest
from finrag_core.embeddings.base import (
    FastEmbedEmbedder,
    TextToEmbed,
    TokenCounter,
    length_sorted_batches,
)
from tokenizers import Tokenizer, models, normalizers, pre_tokenizers, processors

VOCAB = ["[UNK]", "[CLS]", "[SEP]", "net", "sales", "41", "##6", ",", "161", "|"]


def _bert_like(max_length: int | None = 8) -> Tokenizer:
    """A tiny WordPiece tokenizer set up like bge's: lowercases, splits on
    punctuation, adds [CLS] and [SEP], truncates at max_length."""
    vocab = {t: i for i, t in enumerate(VOCAB)}
    tok = Tokenizer(models.WordPiece(vocab, unk_token="[UNK]"))
    tok.normalizer = normalizers.BertNormalizer(lowercase=True)
    tok.pre_tokenizer = pre_tokenizers.BertPreTokenizer()
    tok.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 1), ("[SEP]", 2)]
    )
    if max_length:
        tok.enable_truncation(max_length)
    return tok


def test_counts_word_pieces_and_punctuation_without_special_tokens():
    counter = TokenCounter(_bert_like())
    assert counter.count("Net sales") == 2
    assert counter.count("| Net sales | 416,161 |") == 9  # | net sales | 41 ##6 , 161 |
    assert counter.count("") == 0


def test_max_tokens_is_the_input_limit_minus_special_tokens():
    assert TokenCounter(_bert_like(max_length=8)).max_tokens == 6


def test_counts_past_the_limit_and_leaves_the_model_tokenizer_truncating():
    model_tokenizer = _bert_like(max_length=8)
    counter = TokenCounter(model_tokenizer)
    text = " ".join(["sales"] * 20)
    assert counter.count(text) == 20
    assert len(model_tokenizer.encode(text).ids) == 8  # still cut off when embedding


def test_rejects_a_tokenizer_without_an_input_limit():
    with pytest.raises(ValueError, match="input limit"):
        TokenCounter(_bert_like(max_length=None))


def test_input_length_adds_special_tokens_and_stops_at_the_limit():
    counter = TokenCounter(_bert_like(max_length=8))
    assert counter.input_length("net sales") == 4  # [CLS] net sales [SEP]
    assert counter.input_length(" ".join(["sales"] * 20)) == 8  # cut off at the limit


def _inputs(tokens: list[int]) -> list[TextToEmbed]:
    """Inputs with these token counts, named a, b, c... in order."""
    return [TextToEmbed(i, "abcdefgh"[i], n) for i, n in enumerate(tokens)]


def _texts(batches: list[list[TextToEmbed]]) -> list[list[str]]:
    return [[x.text for x in b] for b in batches]


@pytest.mark.parametrize(
    "tokens, budget, expected",
    [
        ([], 100, []),
        ([30, 10, 20], 100, [["b", "c", "a"]]),  # 3 x 30 = 90 fits
        ([30, 10, 20, 40], 100, [["b", "c", "a"], ["d"]]),  # 4 x 40 = 160 does not
        ([10, 10, 10, 10], 20, [["a", "b"], ["c", "d"]]),  # equal counts keep their order
        ([500, 10], 100, [["b"], ["a"]]),  # over the budget: a batch of its own
    ],
)
def test_length_sorted_batches(tokens, budget, expected):
    assert _texts(length_sorted_batches(_inputs(tokens), budget)) == expected


def test_length_sorted_batches_keep_every_input_once_and_stay_in_budget():
    inputs = [TextToEmbed(i, str(i), ((i * 37) % 500) + 3) for i in range(300)]
    batches = length_sorted_batches(inputs, 2048)
    assert sorted((x for b in batches for x in b), key=lambda x: x.position) == inputs
    assert all(max(x.tokens for x in b) * len(b) <= 2048 for b in batches)


class _FakeModel:
    """Embeds each text as [its length, the how-manyth text embedded]."""

    def __init__(self):
        self.batches: list[list[str]] = []
        self.embedded = 0

    def passage_embed(self, texts, batch_size):
        assert batch_size == len(texts)
        self.batches.append(texts)
        out = []
        for t in texts:
            out.append(np.array([float(len(t)), float(self.embedded)]))
            self.embedded += 1
        return out


def _embedder(model: _FakeModel, batch_tokens: int) -> FastEmbedEmbedder:
    embedder = FastEmbedEmbedder.__new__(FastEmbedEmbedder)  # without loading a real model
    embedder._model = model  # type: ignore[assignment]
    embedder._counter = TokenCounter(_bert_like(max_length=64))
    embedder.batch_tokens = batch_tokens
    return embedder


def test_embed_documents_batches_by_length_and_keeps_the_input_order():
    model = _FakeModel()
    embedder = _embedder(model, batch_tokens=12)
    texts = ["sales " * 5, "net", "sales " * 2, "net sales"]
    vectors = embedder.embed_documents(texts)
    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]
    # Input lengths 7, 3, 4, 4 -> sorted 3, 4, 4 (3 x 4 = 12 fits), then 7 alone
    assert model.batches == [["net", "sales " * 2, "net sales"], ["sales " * 5]]


def test_embed_documents_gives_identical_texts_a_vector_each():
    vectors = _embedder(_FakeModel(), batch_tokens=100).embed_documents(["net", "net", "sales"])
    assert sorted(v[1] for v in vectors) == [0.0, 1.0, 2.0]  # each embedded once, none dropped
    assert vectors[0][0] == vectors[1][0] == 3.0
