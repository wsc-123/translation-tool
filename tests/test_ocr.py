from ocr import language_tag, normalize_ocr_text


def test_normalize_removes_spaces_between_cjk():
    assert normalize_ocr_text('这 是 中 文') == '这是中文'
    assert normalize_ocr_text('这 是 OCR 识 别') == '这是 OCR 识别'
    assert normalize_ocr_text('Hello world') == 'Hello world'


def test_normalize_keeps_lines_and_cleans_punctuation():
    assert normalize_ocr_text('第一 行\n\n第二 行') == '第一行\n第二行'
    assert normalize_ocr_text('你 好 ， 世 界 ！') == '你好，世界！'
    assert normalize_ocr_text('（ 测 试 ）') == '（测试）'


def test_language_tag_mapping():
    assert language_tag('') == ''
    assert language_tag('auto') == ''
    assert language_tag('zh') == 'zh-Hans'
    assert language_tag('en') == 'en-US'
    assert language_tag('zh-Hant') == 'zh-Hant'
