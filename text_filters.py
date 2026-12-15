"""剪贴板文本过滤：判断一段文本是否值得自动翻译。"""

import re

CJK_RE = re.compile(r'[\u4e00-\u9fff]')
URL_RE = re.compile(r'^(https?://|www\.)', re.IGNORECASE)
WINDOWS_PATH_RE = re.compile(r'^[A-Za-z]:[\\/]')
WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def normalize_text(text):
    """整理剪贴板文本，减少重复空白导致的误判。"""
    if not isinstance(text, str):
        return ""

    return re.sub(r'\s+', ' ', text).strip()


def contains_cjk(text):
    """文本里是否包含常用中日韩汉字。"""
    return isinstance(text, str) and bool(CJK_RE.search(text))


def detect_direction(text, cjk_target='en', other_target='zh'):
    """根据文本是否含中文自动决定翻译方向。

    非中文文本把源语言交给服务自动识别，避免日语、韩语等被误当成英文。
    """
    if contains_cjk(text):
        return 'zh', cjk_target
    return 'auto', other_target


def is_probably_english_text(text, min_length=10, min_words=2, min_letter_ratio=0.45):
    """用保守规则判断文本是否适合自动英文翻译。"""
    if not isinstance(text, str):
        return False

    compact = normalize_text(text)
    if len(compact) < int(min_length):
        return False

    if CJK_RE.search(compact):
        return False

    if looks_like_url_or_path(compact):
        return False

    # 代码判断要看原始文本，换行是多行代码的重要特征
    if looks_like_code(text):
        return False

    letters = sum(1 for ch in compact if ch.isascii() and ch.isalpha())
    if letters / max(len(compact), 1) < float(min_letter_ratio):
        return False

    if len(WORD_RE.findall(compact)) < int(min_words):
        return False

    return True


def looks_like_url_or_path(text):
    """排除网址和常见文件路径。"""
    if URL_RE.match(text):
        return True

    if WINDOWS_PATH_RE.match(text):
        return True

    if text.startswith(('\\\\', '/')) and ' ' not in text:
        return True

    slash_count = text.count('/') + text.count('\\')
    if slash_count >= 2 and ' ' not in text:
        return True

    return False


def looks_like_code(text):
    """排除明显像代码的文本。"""
    if not isinstance(text, str):
        return False

    code_symbols = sum(1 for ch in text if ch in '{}[]();=<>`|')
    strong_code_symbols = sum(1 for ch in text if ch in '{}[]=<>`|')
    if strong_code_symbols >= 3:
        return True

    code_keywords = r'\b(def|class|import|return|function|const|let|var)\b'
    if re.search(code_keywords, text) and code_symbols >= 2:
        return True

    # 控制关键字 + 分号只在多行文本里视为代码，避免误伤普通英文句子
    control_keywords = r'\b(if|else|for|while)\b'
    if '\n' in text and re.search(control_keywords, text) and (strong_code_symbols >= 1 or ';' in text):
        return True

    if ';' in text and re.search(r'[A-Za-z_][A-Za-z0-9_]*\s*=', text):
        return True

    if '\n' in text and any(line.strip().endswith(('{', ';')) for line in text.splitlines()):
        return True

    return False
