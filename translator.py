import hashlib
import json
import random
import re
import threading
import time
from pathlib import Path

import requests


class ConfigError(RuntimeError):
    """Raised when the local configuration file is missing or invalid."""


class TranslationError(RuntimeError):
    """翻译失败时抛出，携带错误码、是否可重试以及已完成的译文。"""

    def __init__(self, message, code=None, retryable=False, partial=''):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.partial = partial


# 百度翻译错误码 -> (友好提示, 是否可重试)
ERROR_HINTS = {
    '52001': ('请求超时，请稍后重试', True),
    '52002': ('百度翻译系统错误，请稍后重试', True),
    '52003': ('未授权用户，请检查 config.json 中的 APP ID', False),
    '54000': ('必填参数为空', False),
    '54001': ('签名错误，请检查密钥是否正确', False),
    '54003': ('访问频率受限，请稍后重试', True),
    '54004': ('账户余额不足，请前往百度翻译开放平台充值', False),
    '54005': ('长文本请求过于频繁，请稍后重试', True),
    '58000': ('客户端 IP 非法，请检查网络', False),
    '58001': ('译文语言方向不支持', False),
    '58002': ('服务当前已关闭', False),
    '90107': ('认证未通过或未生效', False),
}


class RateLimiter:
    """线程安全的请求节流器，保证两次请求之间至少间隔 min_interval 秒。"""

    def __init__(self, min_interval=1.1):
        self.min_interval = max(float(min_interval), 0.0)
        self._lock = threading.Lock()
        self._last_request = 0.0

    def wait(self):
        """阻塞到可以发起下一次请求。"""
        with self._lock:
            delay = self._last_request + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last_request = time.monotonic()


class BaiduTranslator:
    def __init__(self, config_path='config.json', config=None):
        """初始化翻译器；传入 config 时直接使用该配置（用于设置页测试）。"""
        self.config_path = Path(config_path)
        if not self.config_path.is_absolute():
            self.config_path = Path(__file__).resolve().with_name(config_path)

        if config is None:
            config = self._read_config()

        self._apply_config(config)

    def _read_config(self):
        """从 config.json 读取配置。"""
        if not self.config_path.exists():
            raise ConfigError(
                "未找到 config.json。请先复制 config.example.json 为 config.json，"
                "并填写你的百度翻译 APP ID 和密钥。"
            )

        try:
            with self.config_path.open('r', encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"config.json 格式错误: {exc}") from exc

    def _apply_config(self, config):
        """校验并应用配置。"""
        try:
            self.app_id = config['baidu']['app_id']
            self.secret_key = config['baidu']['secret_key']
            self.from_lang = config['translation']['from_lang']
            self.to_lang = config['translation']['to_lang']
        except KeyError as exc:
            raise ConfigError(f"config.json 缺少配置项: {exc}") from exc

        if not self.app_id or not self.secret_key:
            raise ConfigError("请在 config.json 中填写有效的百度翻译 APP ID 和密钥。")

        translation_cfg = config.get('translation', {})
        self.api_url = 'https://fanyi-api.baidu.com/api/trans/vip/translate'
        self.max_chunk_chars = int(translation_cfg.get('max_chunk_chars', 1400))
        self.timeout = float(translation_cfg.get('timeout', 10))
        self.max_retries = int(translation_cfg.get('max_retries', 2))
        self.retry_backoff = float(translation_cfg.get('retry_backoff', 1.5))
        self.rate_limiter = RateLimiter(translation_cfg.get('min_interval', 1.1))

    def translate(self, text, from_lang=None, to_lang=None):
        """翻译文本，失败时抛出 TranslationError（已翻好的部分放在 partial 里）。"""
        if not text.strip():
            return ""

        source_lang = from_lang or self.from_lang
        target_lang = to_lang or self.to_lang
        chunks = self.split_text(text, self.max_chunk_chars)

        translated_chunks = []
        for chunk in chunks:
            try:
                translated_chunks.append(self.translate_chunk(chunk, source_lang, target_lang))
            except TranslationError as exc:
                exc.partial = '\n'.join(translated_chunks)
                raise

        return '\n'.join(translated_chunks)

    def translate_chunk(self, text, source_lang, target_lang):
        """翻译单个短文本块，失败时抛出 TranslationError。"""
        # 生成随机数和签名
        salt = str(random.randint(32768, 65536))
        sign_str = self.app_id + text + salt + self.secret_key
        sign = hashlib.md5(sign_str.encode('utf-8')).hexdigest()

        # 请求参数
        params = {
            'q': text,
            'from': source_lang,
            'to': target_lang,
            'appid': self.app_id,
            'salt': salt,
            'sign': sign,
        }

        last_error = None
        for attempt in range(self.max_retries + 1):
            self.rate_limiter.wait()

            try:
                response = requests.post(self.api_url, data=params, timeout=self.timeout)
                response.raise_for_status()
                result = response.json()
            except requests.RequestException as exc:
                last_error = TranslationError(f"网络请求失败: {exc}", retryable=True)
            except ValueError as exc:
                last_error = TranslationError("百度翻译返回了无法解析的数据", retryable=True)
            else:
                if 'trans_result' in result:
                    return '\n'.join(item['dst'] for item in result['trans_result'])

                error_code = str(result.get('error_code', 'unknown'))
                error_msg = str(result.get('error_msg', '未知错误'))
                hint, retryable = ERROR_HINTS.get(error_code, (error_msg, False))
                last_error = TranslationError(
                    f"翻译失败({error_code}): {hint}",
                    code=error_code,
                    retryable=retryable,
                )

            if not last_error.retryable or attempt >= self.max_retries:
                raise last_error

            # 可重试的错误做退避，避免连续冲击已经限流的接口
            time.sleep(self.retry_backoff * (attempt + 1))

        raise last_error  # 理论上不会走到这里

    @staticmethod
    def split_text(text, max_chars):
        """把长文本切成适合 API 请求的块。"""
        normalized = text.replace('\r\n', '\n').replace('\r', '\n').strip()
        if len(normalized) <= max_chars:
            return [normalized] if normalized else []

        pieces = []
        for paragraph in normalized.split('\n'):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            pieces.extend(BaiduTranslator.split_paragraph(paragraph, max_chars))

        chunks = []
        current = ""
        for piece in pieces:
            separator = "\n" if current else ""
            if len(current) + len(separator) + len(piece) <= max_chars:
                current = f"{current}{separator}{piece}"
            else:
                if current:
                    chunks.append(current)
                current = piece

        if current:
            chunks.append(current)

        return chunks

    @staticmethod
    def split_paragraph(paragraph, max_chars):
        """按句子和单词拆分段落。"""
        if len(paragraph) <= max_chars:
            return [paragraph]

        # 中文标点后通常没有空格，所以中英文用两种切法：
        # 中文在 。！？ 后直接切；英文要求标点后有空白，避免拆开小数和缩写。
        sentences = re.split(r'(?<=[。！？])|(?<=[.!?])\s+', paragraph)
        pieces = []
        current = ""

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue

            if len(sentence) > max_chars:
                if current:
                    pieces.append(current)
                    current = ""
                pieces.extend(BaiduTranslator.split_long_sentence(sentence, max_chars))
                continue

            separator = BaiduTranslator.join_separator(current, sentence)
            if len(current) + len(separator) + len(sentence) <= max_chars:
                current = f"{current}{separator}{sentence}"
            else:
                pieces.append(current)
                current = sentence

        if current:
            pieces.append(current)

        return pieces

    @staticmethod
    def join_separator(previous, next_text):
        """中文句子直接拼接，英文句子之间保留一个空格。"""
        if not previous:
            return ""

        if previous[-1] in '。！？；' or (next_text and next_text[0] in '。！？；'):
            return ""

        return " "

    @staticmethod
    def split_long_sentence(sentence, max_chars):
        """拆分超长句子，优先按单词边界切。"""
        words = sentence.split()
        if len(words) <= 1:
            return [sentence[i:i + max_chars] for i in range(0, len(sentence), max_chars)]

        pieces = []
        current = ""
        for word in words:
            if len(word) > max_chars:
                if current:
                    pieces.append(current)
                    current = ""
                pieces.extend(word[i:i + max_chars] for i in range(0, len(word), max_chars))
                continue

            separator = " " if current else ""
            if len(current) + len(separator) + len(word) <= max_chars:
                current = f"{current}{separator}{word}"
            else:
                if current:
                    pieces.append(current)
                current = word

        if current:
            pieces.append(current)

        return pieces


if __name__ == '__main__':
    # 测试代码
    translator = BaiduTranslator()
    test_text = "你好，世界"
    print(f"原文: {test_text}")
    try:
        print(f"译文: {translator.translate(test_text)}")
    except TranslationError as exc:
        print(f"翻译失败: {exc}")
