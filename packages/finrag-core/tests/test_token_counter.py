import pytest
from finrag_core.embeddings.base import TokenCounter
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
