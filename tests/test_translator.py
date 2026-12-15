import time

import pytest

from translator import ERROR_HINTS, BaiduTranslator, RateLimiter, TranslationError


def test_split_text_keeps_short_text_intact():
    assert BaiduTranslator.split_text("hello world", 100) == ["hello world"]


def test_translator_accepts_config_dict(tmp_path):
    translator = BaiduTranslator(
        config_path=str(tmp_path / 'config.json'),
        config={
            'baidu': {'app_id': 'app', 'secret_key': 'secret'},
            'translation': {'from_lang': 'zh', 'to_lang': 'en'},
        },
    )

    assert translator.app_id == 'app'
    assert translator.from_lang == 'zh'
    assert translator.max_chunk_chars == 1400


def test_split_text_returns_empty_for_blank_text():
    assert BaiduTranslator.split_text("   \n  ", 100) == []


def test_split_text_respects_max_chars_and_keeps_content():
    paragraph = "This is a sentence for testing the splitter. " * 40
    chunks = BaiduTranslator.split_text(paragraph, 200)

    assert len(chunks) > 1
    assert all(len(chunk) <= 200 for chunk in chunks)
    assert "".join(chunks).replace("\n", "").replace(" ", "") == paragraph.replace(" ", "")


def test_split_paragraph_splits_chinese_sentences_without_spaces():
    paragraph = "这是第一句话。" * 30
    pieces = BaiduTranslator.split_paragraph(paragraph, 50)

    assert len(pieces) > 1
    assert all(len(piece) <= 50 for piece in pieces)
    assert all(piece.endswith("。") for piece in pieces)


def test_split_paragraph_keeps_english_sentences_with_spaces():
    paragraph = "The quick brown fox jumps over the lazy dog. " * 10
    pieces = BaiduTranslator.split_paragraph(paragraph, 120)

    assert len(pieces) > 1
    assert all(len(piece) <= 120 for piece in pieces)
    assert all(piece.strip() for piece in pieces)


def test_split_long_sentence_hard_splits_unbroken_text():
    text = "a" * 250
    pieces = BaiduTranslator.split_long_sentence(text, 100)

    assert all(len(piece) <= 100 for piece in pieces)
    assert "".join(pieces) == text


def test_translate_attaches_partial_result_on_failure():
    translator = object.__new__(BaiduTranslator)
    translator.from_lang = "zh"
    translator.to_lang = "en"
    translator.max_chunk_chars = 5

    calls = []

    def fake_translate_chunk(chunk, source_lang, target_lang):
        calls.append(chunk)
        if len(calls) == 2:
            raise TranslationError("boom")
        return "OK"

    translator.translate_chunk = fake_translate_chunk

    with pytest.raises(TranslationError) as excinfo:
        translator.translate("一二三四\n五六七八")

    assert excinfo.value.partial == "OK"


def test_error_hints_mark_transient_errors_retryable():
    assert ERROR_HINTS["52001"][1] is True
    assert ERROR_HINTS["54003"][1] is True
    assert ERROR_HINTS["54001"][1] is False
    assert ERROR_HINTS["54004"][1] is False


def test_rate_limiter_enforces_min_interval():
    limiter = RateLimiter(0.05)
    limiter.wait()
    start = time.monotonic()
    limiter.wait()
    assert time.monotonic() - start >= 0.04


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


def make_translator():
    from translator import HTTP_SESSION

    translator = object.__new__(BaiduTranslator)
    translator.app_id = "app-id"
    translator.secret_key = "secret-key"
    translator.api_url = "https://example.invalid/translate"
    translator.timeout = 1
    translator.max_retries = 2
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = HTTP_SESSION
    return translator


def test_translate_chunk_retries_rate_limited_error(monkeypatch):
    responses = [
        FakeResponse({"error_code": "54003", "error_msg": "limit"}),
        FakeResponse({"trans_result": [{"dst": "你好"}]}),
    ]
    calls = []

    def fake_post(url, data, timeout):
        calls.append(data)
        return responses.pop(0)

    monkeypatch.setattr("translator.HTTP_SESSION.post", fake_post)

    translator = make_translator()
    assert translator.translate_chunk("hello", "en", "zh") == "你好"
    assert len(calls) == 2


def test_translate_chunk_does_not_retry_signature_error(monkeypatch):
    calls = []

    def fake_post(url, data, timeout):
        calls.append(data)
        return FakeResponse({"error_code": "54001", "error_msg": "sign error"})

    monkeypatch.setattr("translator.HTTP_SESSION.post", fake_post)

    translator = make_translator()
    with pytest.raises(TranslationError) as excinfo:
        translator.translate_chunk("hello", "en", "zh")

    assert excinfo.value.code == "54001"
    assert excinfo.value.retryable is False
    assert len(calls) == 1
