from text_filters import (
    contains_cjk,
    detect_direction,
    is_probably_english_text,
    looks_like_code,
    looks_like_url_or_path,
    normalize_text,
)


def test_normalize_text_collapses_whitespace():
    assert normalize_text("  hello\n\nworld  ") == "hello world"
    assert normalize_text(None) == ""


def test_detect_direction_uses_script():
    assert detect_direction("你好，世界") == ('zh', 'en')
    assert detect_direction("Hello world") == ('auto', 'zh')
    assert contains_cjk("你好")
    assert not contains_cjk("hello")


def test_accepts_normal_english_sentence():
    assert is_probably_english_text("The quick brown fox jumps over the lazy dog.")


def test_rejects_chinese_text():
    assert not is_probably_english_text("这是一段中文，不应该触发自动翻译。")


def test_rejects_urls_and_paths():
    assert looks_like_url_or_path("https://github.com/wsc-123/translation-tool")
    assert looks_like_url_or_path(r"C:\Users\test\Documents\report.docx")
    assert not is_probably_english_text("https://github.com/wsc-123/translation-tool")
    assert not is_probably_english_text(r"C:\Users\test\Documents\report.docx")


def test_rejects_short_text_by_default():
    assert not is_probably_english_text("hello")


def test_rejects_multiline_code():
    code = "def translate(text):\n    if text:\n        return text;\n"
    assert looks_like_code(code)
    assert not is_probably_english_text(code)


def test_single_line_sentence_with_semicolon_is_not_code():
    text = "If you want to join us, sign up today; for details, email the team."
    assert not looks_like_code(text)
    assert is_probably_english_text(text)


def test_multi_line_code_with_braces_is_code():
    code = "const x = 1;\nif (x) {\n  return x;\n}"
    assert looks_like_code(code)
