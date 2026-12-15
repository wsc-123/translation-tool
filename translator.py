"""翻译服务：百度 / DeepL / OpenAI 兼容 / Ollama，支持分块、限流、重试与降级。"""

import hashlib
import hmac
import html
import json
import logging
import random
import re
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

from config_utils import normalize_config
from secret_store import SecretError, unprotect


class _ThreadSession(threading.local):
    """手动、自动、设置测试各自复用本线程的连接。"""

    def __init__(self):
        self.session = requests.Session()

    def post(self, *args, **kwargs):
        return self.session.post(*args, **kwargs)


HTTP_SESSION = _ThreadSession()
_cancel_event: ContextVar[threading.Event | None] = ContextVar('cancel_event', default=None)


class ConfigError(RuntimeError):
    """配置缺失或无效。"""


class TranslationError(RuntimeError):
    """翻译失败时抛出，携带错误码、是否可重试以及已完成的译文。"""

    def __init__(self, message, code=None, retryable=False, partial='', retry_after=None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.partial = partial
        self.retry_after = retry_after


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

LANGUAGE_NAMES = {
    'auto': 'auto-detected language',
    'zh': 'Chinese',
    'en': 'English',
    'jp': 'Japanese',
    'kor': 'Korean',
    'fra': 'French',
    'de': 'German',
    'spa': 'Spanish',
    'ru': 'Russian',
}


def _wait_or_cancel(delay=0.0):
    event = _cancel_event.get()
    if event is not None:
        if event.wait(max(0, delay)):
            raise TranslationError('翻译已取消')
    elif delay > 0:
        time.sleep(delay)


class RateLimiter:
    """线程安全的请求节流器，保证两次请求之间至少间隔 min_interval 秒。"""

    def __init__(self, min_interval):
        self.min_interval = max(0.0, float(min_interval))
        self._lock = threading.Lock()
        self._last_request = 0.0

    def wait(self):
        """阻塞到可以发起下一次请求。"""
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request
            delay = self.min_interval - elapsed
            _wait_or_cancel(delay)
            self._last_request = time.monotonic()


def _load_config_file(path):
    if path is None:
        return {}
    path = Path(path)
    if not path.exists():
        raise ConfigError(
            "未找到 config.json。请先复制 config.example.json 为 config.json，"
            "并填写你的翻译服务密钥。"
        )

    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config.json 格式错误: {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError("config.json 顶层必须是对象")
    return data


def _safe_unprotect(value):
    try:
        return unprotect(value)
    except SecretError as exc:
        raise ConfigError(str(exc)) from exc


class BaseTranslator:
    """翻译器基类：统一分块、进度、取消和部分结果处理。"""

    PROVIDER_NAME = 'base'

    @property
    def supports_alternatives(self) -> bool:
        return False

    def __init__(self, config, config_path=None):
        self.config = normalize_config(config)
        self.config_path = Path(config_path) if config_path else None
        translation = self.config.get('translation', {})

        self.from_lang = translation.get('from_lang', 'zh')
        self.to_lang = translation.get('to_lang', 'en')
        try:
            self.max_chunk_chars = max(1, int(translation.get('max_chunk_chars', 1400)))
            self.timeout = max(0.1, float(translation.get('timeout', 10)))
            self.max_retries = max(0, int(translation.get('max_retries', 2)))
            self.retry_backoff = max(0.0, float(translation.get('retry_backoff', 1.5)))
            self.rate_limiter = RateLimiter(translation.get('min_interval', 1.1))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f'翻译配置格式错误: {exc}') from exc
        self.session = HTTP_SESSION

    def translate(self, text, from_lang=None, to_lang=None, progress=None, cancel_event=None):
        """翻译文本，失败时抛出 TranslationError（已翻好的部分放在 partial 里）。"""
        if not text.strip():
            return ''

        source_lang = from_lang or self.from_lang
        target_lang = to_lang or self.to_lang
        chunks = self.split_text(text, self.max_chunk_chars)

        translated_chunks: list[str] = []
        for index, chunk in enumerate(chunks):
            if cancel_event is not None and cancel_event.is_set():
                raise TranslationError(
                    '翻译已取消',
                    retryable=False,
                    partial='\n'.join(translated_chunks),
                )

            token = _cancel_event.set(cancel_event)
            try:
                translated_chunks.append(self.translate_chunk(chunk, source_lang, target_lang))
            except TranslationError as exc:
                exc.partial = '\n'.join(translated_chunks)
                raise
            finally:
                _cancel_event.reset(token)

            if progress is not None:
                try:
                    progress(index + 1, len(chunks))
                except Exception:
                    logging.exception('进度回调失败')

        return '\n'.join(translated_chunks)

    def translate_chunk(self, text, source_lang, target_lang):
        raise NotImplementedError

    def _with_retry(self, perform):
        """执行一次请求，失败时按指数退避重试。"""
        last_error = None

        for attempt in range(self.max_retries + 1):
            self.rate_limiter.wait()
            try:
                return perform()
            except TranslationError as exc:
                last_error = exc

            if not last_error.retryable or attempt >= self.max_retries:
                raise last_error

            delay = self.retry_backoff * (2 ** attempt)
            if self.retry_backoff > 0:
                delay += random.uniform(0, min(0.5, self.retry_backoff))
            if last_error.retry_after:
                try:
                    delay = max(delay, float(last_error.retry_after))
                except (TypeError, ValueError):
                    pass
            _wait_or_cancel(delay)

        raise last_error or TranslationError('翻译失败')

    @staticmethod
    def _status_error(status_code, response, provider='翻译服务'):
        retryable = status_code == 429 or 500 <= status_code < 600
        retry_after = None
        headers = getattr(response, 'headers', None) or {}
        try:
            retry_after = headers.get('Retry-After') or headers.get('retry-after')
        except Exception:
            retry_after = None

        detail = ''
        try:
            payload = response.json()
        except Exception:
            payload = None
        if isinstance(payload, dict):
            error = payload.get('error')
            if isinstance(error, dict):
                detail = str(error.get('message') or '').strip()
            elif isinstance(error, str):
                detail = error.strip()
            if not detail:
                detail = str(payload.get('message') or '').strip()

        message = f'{provider}请求失败: HTTP {status_code}'
        if detail:
            message = f'{message} - {detail[:160]}'

        return TranslationError(
            message,
            code=str(status_code),
            retryable=retryable,
            retry_after=retry_after,
        )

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
            pieces.extend(BaseTranslator.split_paragraph(paragraph, max_chars))

        chunks = []
        current = ''
        for piece in pieces:
            separator = '\n' if current else ''
            if len(current) + len(separator) + len(piece) <= max_chars:
                current = f'{current}{separator}{piece}'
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
        current = ''

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue

            if len(sentence) > max_chars:
                if current:
                    pieces.append(current)
                    current = ''
                pieces.extend(BaseTranslator.split_long_sentence(sentence, max_chars))
                continue

            separator = BaseTranslator.join_separator(current, sentence)
            if len(current) + len(separator) + len(sentence) <= max_chars:
                current = f'{current}{separator}{sentence}'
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
            return ''

        if previous[-1] in '。！？；' or (next_text and next_text[0] in '。！？；'):
            return ''

        return ' '

    @staticmethod
    def split_long_sentence(sentence, max_chars):
        """拆分超长句子，优先按单词边界切。"""
        words = sentence.split()
        if len(words) <= 1:
            return [sentence[i:i + max_chars] for i in range(0, len(sentence), max_chars)]

        pieces = []
        current = ''
        for word in words:
            if len(word) > max_chars:
                if current:
                    pieces.append(current)
                    current = ''
                pieces.extend(
                    word[i:i + max_chars] for i in range(0, len(word), max_chars)
                )
                continue

            separator = ' ' if current else ''
            if len(current) + len(separator) + len(word) <= max_chars:
                current = f'{current}{separator}{word}'
            else:
                pieces.append(current)
                current = word

        if current:
            pieces.append(current)

        return pieces


class BaiduTranslator(BaseTranslator):
    """百度翻译通用文本接口。"""

    PROVIDER_NAME = 'baidu'

    def __init__(self, config_path=None, config=None):
        if config is None:
            config = _load_config_file(config_path)

        config = normalize_config(config)
        baidu = config.get('providers', {}).get('baidu', {})
        self.app_id = str(baidu.get('app_id', '') or '').strip()
        self.secret_key = str(_safe_unprotect(baidu.get('secret_key', '')) or '').strip()

        super().__init__(config, config_path)
        self.api_url = (
            config.get('translation', {}).get('api_url')
            or 'https://fanyi-api.baidu.com/api/trans/vip/translate'
        )

        if not self.app_id or not self.secret_key:
            raise ConfigError('请在设置中填写有效的百度翻译 APP ID 和密钥。')

    def translate_chunk(self, text, source_lang, target_lang):
        """翻译单个短文本块，失败时抛出 TranslationError。"""
        salt = str(random.randint(32768, 65536))
        sign_str = self.app_id + text + salt + self.secret_key
        sign = hashlib.md5(sign_str.encode('utf-8')).hexdigest()

        params = {
            'q': text,
            'from': source_lang,
            'to': target_lang,
            'appid': self.app_id,
            'salt': salt,
            'sign': sign,
        }

        def perform():
            try:
                response = self.session.post(
                    self.api_url, data=params, timeout=self.timeout
                )
            except requests.RequestException as exc:
                raise TranslationError(f'网络请求失败: {exc}', retryable=True) from exc

            status = getattr(response, 'status_code', 200)
            if status >= 400:
                raise self._status_error(status, response, '百度翻译')

            try:
                result = response.json()
            except ValueError as exc:
                raise TranslationError('百度翻译返回了无法解析的数据', retryable=True) from exc

            if 'trans_result' in result:
                return '\n'.join(str(item.get('dst', '')) for item in result['trans_result'])

            error_code = str(result.get('error_code', 'unknown'))
            error_msg = str(result.get('error_msg', '未知错误'))
            hint, retryable = ERROR_HINTS.get(error_code, (error_msg, False))
            raise TranslationError(
                f'翻译失败({error_code}): {hint}',
                code=error_code,
                retryable=retryable,
            )

        return self._with_retry(perform)


class DeepLTranslator(BaseTranslator):
    """DeepL API（Free/Pro 通过 endpoint 区分）。"""

    PROVIDER_NAME = 'deepl'
    LANG_MAP = {
        'zh': 'ZH',
        'en': 'EN',
        'jp': 'JA',
        'kor': 'KO',
        'fra': 'FR',
        'de': 'DE',
        'spa': 'ES',
        'ru': 'RU',
        'auto': None,
    }

    def __init__(self, config_path=None, config=None):
        if config is None:
            config = _load_config_file(config_path)

        config = normalize_config(config)
        provider = config.get('providers', {}).get('deepl', {})
        self.api_key = str(_safe_unprotect(provider.get('api_key', '')) or '').strip()
        self.endpoint = (
            provider.get('endpoint')
            or 'https://api-free.deepl.com/v2/translate'
        ).strip()

        super().__init__(config, config_path)
        try:
            self.max_chunk_chars = max(1, int(provider.get('max_chunk_chars', 4500)))
            self.timeout = max(0.1, float(provider.get('timeout', self.timeout)))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f'DeepL 配置格式错误: {exc}') from exc

        if not self.api_key:
            raise ConfigError('请在设置中填写 DeepL API Key。')

    @classmethod
    def _map_lang(cls, code):
        return cls.LANG_MAP.get(str(code or '').lower())

    def translate_chunk(self, text, source_lang, target_lang):
        target = self._map_lang(target_lang)
        if not target:
            raise TranslationError('DeepL 不支持自动识别目标语言', retryable=False)

        data = {'text': text, 'target_lang': target}
        source = self._map_lang(source_lang)
        if source and source_lang != 'auto':
            data['source_lang'] = source

        headers = {'Authorization': f'DeepL-Auth-Key {self.api_key}'}

        def perform():
            try:
                response = self.session.post(
                    self.endpoint, data=data, headers=headers, timeout=self.timeout
                )
            except requests.RequestException as exc:
                raise TranslationError(f'网络请求失败: {exc}', retryable=True) from exc

            status = getattr(response, 'status_code', 200)
            if status >= 400:
                raise self._status_error(status, response, 'DeepL')

            try:
                result = response.json()
            except ValueError as exc:
                raise TranslationError('DeepL 返回了无法解析的数据', retryable=True) from exc

            translations = result.get('translations')
            if not translations:
                message = result.get('message') or 'DeepL 未返回译文'
                raise TranslationError(f'翻译失败: {message}', retryable=False)
            return str(translations[0].get('text', ''))

        return self._with_retry(perform)


class GoogleTranslator(BaseTranslator):
    """Google Cloud Translation API v2。"""

    PROVIDER_NAME = 'google'
    LANG_MAP = {
        'zh': 'zh-CN',
        'en': 'en',
        'jp': 'ja',
        'kor': 'ko',
        'fra': 'fr',
        'de': 'de',
        'spa': 'es',
        'ru': 'ru',
        'auto': None,
    }

    def __init__(self, config_path=None, config=None):
        if config is None:
            config = _load_config_file(config_path)

        config = normalize_config(config)
        provider = config.get('providers', {}).get('google', {})
        self.api_key = str(_safe_unprotect(provider.get('api_key', '')) or '').strip()
        self.endpoint = (
            provider.get('endpoint')
            or 'https://translation.googleapis.com/language/translate/v2'
        ).strip()

        super().__init__(config, config_path)
        try:
            self.max_chunk_chars = max(1, int(provider.get('max_chunk_chars', 4500)))
            self.timeout = max(0.1, float(provider.get('timeout', self.timeout)))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f'Google 配置格式错误: {exc}') from exc

        if not self.api_key:
            raise ConfigError('请在设置中填写 Google Cloud Translation API Key。')

    @classmethod
    def _map_lang(cls, code):
        return cls.LANG_MAP.get(str(code or '').lower())

    def translate_chunk(self, text, source_lang, target_lang):
        target = self._map_lang(target_lang)
        if not target:
            raise TranslationError(
                f'Google 翻译不支持目标语言: {target_lang}', retryable=False
            )

        data = {'q': text, 'target': target, 'format': 'text'}
        source = self._map_lang(source_lang)
        if source and source_lang != 'auto':
            data['source'] = source

        def perform():
            try:
                response = self.session.post(
                    self.endpoint,
                    params={'key': self.api_key},
                    data=data,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise TranslationError(f'网络请求失败: {exc}', retryable=True) from exc

            status = getattr(response, 'status_code', 200)
            if status >= 400:
                raise self._status_error(status, response, 'Google 翻译')

            try:
                result = response.json()
            except ValueError as exc:
                raise TranslationError(
                    'Google 翻译返回了无法解析的数据', retryable=True
                ) from exc

            if not isinstance(result, dict):
                raise TranslationError('Google 翻译返回结构异常', retryable=False)

            error = result.get('error')
            if isinstance(error, dict):
                message = error.get('message') or '未知错误'
                raise TranslationError(f'翻译失败: {message}', retryable=False)

            data_block = result.get('data')
            translations = (
                data_block.get('translations') if isinstance(data_block, dict) else None
            )
            if not translations:
                raise TranslationError('Google 翻译未返回译文', retryable=False)

            first = translations[0]
            if not isinstance(first, dict):
                raise TranslationError('Google 翻译返回结构异常', retryable=False)
            return html.unescape(str(first.get('translatedText', '')).strip())

        return self._with_retry(perform)


class AzureTranslator(BaseTranslator):
    """Azure Cognitive Services Translator（v3）。"""

    PROVIDER_NAME = 'azure'
    API_VERSION = '3.0'
    LANG_MAP = {
        'zh': 'zh-Hans',
        'en': 'en',
        'jp': 'ja',
        'kor': 'ko',
        'fra': 'fr',
        'de': 'de',
        'spa': 'es',
        'ru': 'ru',
        'auto': None,
    }

    def __init__(self, config_path=None, config=None):
        if config is None:
            config = _load_config_file(config_path)

        config = normalize_config(config)
        provider = config.get('providers', {}).get('azure', {})
        self.api_key = str(_safe_unprotect(provider.get('api_key', '')) or '').strip()
        self.region = str(provider.get('region', '') or '').strip()
        self.endpoint = (
            provider.get('endpoint')
            or 'https://api.cognitive.microsofttranslator.com'
        ).strip().rstrip('/')

        super().__init__(config, config_path)
        try:
            self.max_chunk_chars = max(1, int(provider.get('max_chunk_chars', 4500)))
            self.timeout = max(0.1, float(provider.get('timeout', self.timeout)))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f'Azure 配置格式错误: {exc}') from exc

        if not self.api_key:
            raise ConfigError('请在设置中填写 Azure Translator API Key。')

    @classmethod
    def _map_lang(cls, code):
        return cls.LANG_MAP.get(str(code or '').lower())

    def translate_chunk(self, text, source_lang, target_lang):
        target = self._map_lang(target_lang)
        if not target:
            raise TranslationError(
                f'Azure 不支持目标语言: {target_lang}', retryable=False
            )

        params = {'api-version': self.API_VERSION, 'to': target}
        source = self._map_lang(source_lang)
        if source and source_lang != 'auto':
            params['from'] = source

        headers = {
            'Ocp-Apim-Subscription-Key': self.api_key,
            'Content-Type': 'application/json',
        }
        if self.region:
            headers['Ocp-Apim-Subscription-Region'] = self.region

        body = [{'Text': text}]

        def perform():
            try:
                response = self.session.post(
                    f'{self.endpoint}/translate',
                    params=params,
                    json=body,
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise TranslationError(f'网络请求失败: {exc}', retryable=True) from exc

            status = getattr(response, 'status_code', 200)
            if status >= 400:
                raise self._status_error(status, response, 'Azure 翻译')

            try:
                result = response.json()
            except ValueError as exc:
                raise TranslationError(
                    'Azure 翻译返回了无法解析的数据', retryable=True
                ) from exc

            if not isinstance(result, list) or not result:
                raise TranslationError('Azure 翻译返回结构异常', retryable=False)

            translations = result[0].get('translations') if isinstance(result[0], dict) else None
            if not translations:
                raise TranslationError('Azure 翻译未返回译文', retryable=False)

            first = translations[0]
            if not isinstance(first, dict):
                raise TranslationError('Azure 翻译返回结构异常', retryable=False)
            return str(first.get('text', '')).strip()

        return self._with_retry(perform)


class TencentTranslator(BaseTranslator):
    """腾讯云机器翻译 TMT（TC3-HMAC-SHA256 签名）。"""

    PROVIDER_NAME = 'tencent'
    SERVICE = 'tmt'
    DEFAULT_HOST = 'tmt.tencentcloudapi.com'
    API_VERSION = '2018-03-21'
    LANG_MAP = {
        'zh': 'zh',
        'en': 'en',
        'jp': 'ja',
        'kor': 'ko',
        'fra': 'fr',
        'de': 'de',
        'spa': 'es',
        'ru': 'ru',
        'auto': 'auto',
    }

    def __init__(self, config_path=None, config=None):
        if config is None:
            config = _load_config_file(config_path)

        config = normalize_config(config)
        provider = config.get('providers', {}).get('tencent', {})
        self.secret_id = str(provider.get('secret_id', '') or '').strip()
        self.secret_key = str(_safe_unprotect(provider.get('secret_key', '')) or '').strip()
        self.region = str(provider.get('region', 'ap-guangzhou') or 'ap-guangzhou').strip()
        self.endpoint = (
            provider.get('endpoint') or f'https://{self.DEFAULT_HOST}'
        ).strip().rstrip('/')
        parsed = urlparse(self.endpoint)
        self.host = parsed.netloc or self.DEFAULT_HOST

        super().__init__(config, config_path)
        try:
            self.max_chunk_chars = max(1, int(provider.get('max_chunk_chars', 1800)))
            self.timeout = max(0.1, float(provider.get('timeout', self.timeout)))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f'腾讯翻译配置格式错误: {exc}') from exc

        if not self.secret_id or not self.secret_key:
            raise ConfigError('请在设置中填写腾讯云 SecretId 和 SecretKey。')

    @classmethod
    def _map_lang(cls, code):
        return cls.LANG_MAP.get(str(code or '').lower())

    @staticmethod
    def _hmac_sha256(key, message):
        return hmac.new(key, message.encode('utf-8'), hashlib.sha256).digest()

    def _build_headers(self, payload, timestamp):
        date = datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime('%Y-%m-%d')
        content_type = 'application/json; charset=utf-8'
        signed_headers = 'content-type;host'
        canonical_headers = (
            f'content-type:{content_type}\n'
            f'host:{self.host}\n'
        )
        hashed_payload = hashlib.sha256(payload.encode('utf-8')).hexdigest()
        canonical_request = (
            f'POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}'
        )
        credential_scope = f'{date}/{self.SERVICE}/tc3_request'
        string_to_sign = (
            'TC3-HMAC-SHA256\n'
            f'{timestamp}\n'
            f'{credential_scope}\n'
            f'{hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()}'
        )
        secret_date = self._hmac_sha256(
            ('TC3' + self.secret_key).encode('utf-8'), date
        )
        secret_service = self._hmac_sha256(secret_date, self.SERVICE)
        secret_signing = self._hmac_sha256(secret_service, 'tc3_request')
        signature = hmac.new(
            secret_signing, string_to_sign.encode('utf-8'), hashlib.sha256
        ).hexdigest()
        authorization = (
            f'TC3-HMAC-SHA256 Credential={self.secret_id}/{credential_scope}, '
            f'SignedHeaders={signed_headers}, Signature={signature}'
        )
        return {
            'Authorization': authorization,
            'Content-Type': content_type,
            'Host': self.host,
            'X-TC-Action': 'TextTranslate',
            'X-TC-Timestamp': str(timestamp),
            'X-TC-Version': self.API_VERSION,
            'X-TC-Region': self.region,
        }

    def translate_chunk(self, text, source_lang, target_lang):
        target = self._map_lang(target_lang)
        if not target or target == 'auto':
            raise TranslationError(
                f'腾讯翻译不支持目标语言: {target_lang}', retryable=False
            )
        source = self._map_lang(source_lang) or 'auto'

        payload = json.dumps(
            {
                'SourceText': text,
                'Source': source,
                'Target': target,
                'ProjectId': 0,
            },
            ensure_ascii=False,
            separators=(',', ':'),
        )
        timestamp = int(time.time())
        headers = self._build_headers(payload, timestamp)

        def perform():
            try:
                response = self.session.post(
                    self.endpoint,
                    data=payload.encode('utf-8'),
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise TranslationError(f'网络请求失败: {exc}', retryable=True) from exc

            status = getattr(response, 'status_code', 200)
            if status >= 400:
                raise self._status_error(status, response, '腾讯翻译')

            try:
                result = response.json()
            except ValueError as exc:
                raise TranslationError(
                    '腾讯翻译返回了无法解析的数据', retryable=True
                ) from exc

            block = result.get('Response') if isinstance(result, dict) else None
            if not isinstance(block, dict):
                raise TranslationError('腾讯翻译返回结构异常', retryable=False)

            error = block.get('Error')
            if isinstance(error, dict):
                code = str(error.get('Code', 'unknown'))
                message = str(error.get('Message', '未知错误'))
                retryable = code in ('InternalError', 'RequestLimitExceeded')
                raise TranslationError(
                    f'翻译失败({code}): {message}',
                    code=code,
                    retryable=retryable,
                )

            translated = block.get('TargetText')
            if translated is None:
                raise TranslationError('腾讯翻译未返回译文', retryable=False)
            return str(translated).strip()

        return self._with_retry(perform)


class OpenAICompatibleTranslator(BaseTranslator):
    """OpenAI Chat Completions 兼容接口，也用于本地 Ollama。"""

    @property
    def supports_alternatives(self) -> bool:
        return True

    def __init__(self, config_path=None, config=None, provider='openai'):
        if config is None:
            config = _load_config_file(config_path)

        config = normalize_config(config)
        self.provider = provider
        self.PROVIDER_NAME = provider
        settings = config.get('providers', {}).get(provider, {})
        self.api_key = str(_safe_unprotect(settings.get('api_key', '')) or '').strip()
        self.base_url = str(
            settings.get('base_url')
            or ('http://127.0.0.1:11434/v1' if provider == 'ollama' else 'https://api.openai.com/v1')
        ).strip()
        self.model = str(settings.get('model', '') or '').strip()

        super().__init__(config, config_path)
        try:
            self.max_chunk_chars = max(1, int(settings.get('max_chunk_chars', 3500)))
            self.timeout = max(0.1, float(settings.get('timeout', max(self.timeout, 30))))
        except (TypeError, ValueError) as exc:
            raise ConfigError(f'{provider} 配置格式错误: {exc}') from exc

        if provider == 'openai' and not self.api_key:
            raise ConfigError('请在设置中填写 OpenAI API Key。')
        if not self.model:
            raise ConfigError('请在设置中填写模型名称。')

        base = self.base_url.rstrip('/')
        self.endpoint = base if base.endswith('/chat/completions') else f'{base}/chat/completions'

    def _request(self, payload):
        headers = {'Content-Type': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'

        try:
            response = self.session.post(
                self.endpoint, json=payload, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise TranslationError(f'网络请求失败: {exc}', retryable=True) from exc

        status = getattr(response, 'status_code', 200)
        if status >= 400:
            raise self._status_error(status, response, self.provider)

        try:
            result = response.json()
        except ValueError as exc:
            raise TranslationError(
                f'{self.provider} 返回了无法解析的数据', retryable=True
            ) from exc

        choices = result.get('choices') if isinstance(result, dict) else None
        if not choices:
            error = result.get('error') if isinstance(result, dict) else None
            message = error.get('message') if isinstance(error, dict) else error
            raise TranslationError(
                f'翻译失败: {message or "服务未返回结果"}', retryable=False
            )

        try:
            content = choices[0]['message']['content']
        except (KeyError, IndexError, TypeError) as exc:
            raise TranslationError('服务返回结构异常', retryable=False) from exc

        if isinstance(content, list):
            content = ''.join(
                part.get('text', '') for part in content if isinstance(part, dict)
            )
        return str(content or '').strip()

    def translate_chunk(self, text, source_lang, target_lang):
        source = LANGUAGE_NAMES.get(str(source_lang), str(source_lang))
        target = LANGUAGE_NAMES.get(str(target_lang), str(target_lang))
        system_prompt = (
            'You are a professional translation engine. '
            f'Translate the user text from {source} to {target}. '
            'Return only the translation, without explanations or quotation marks.'
        )

        payload = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': text},
            ],
            'temperature': 0,
            'stream': False,
        }
        return self._with_retry(lambda: self._request(payload))

    @staticmethod
    def _parse_alternatives(content, limit=3):
        text = str(content or '').strip()
        start = text.find('[')
        end = text.rfind(']')
        if start < 0 or end <= start:
            raise TranslationError('多候选返回格式异常', retryable=False)

        try:
            data = json.loads(text[start:end + 1])
        except ValueError as exc:
            raise TranslationError('多候选返回格式异常', retryable=False) from exc

        if not isinstance(data, list):
            raise TranslationError('多候选返回格式异常', retryable=False)

        items = []
        for item in data:
            if not isinstance(item, str):
                continue
            item = item.strip()
            if item and item not in items:
                items.append(item)

        if not items:
            raise TranslationError('服务未返回候选译法', retryable=False)
        return items[:max(1, int(limit))]

    def translate_alternatives(self, text, source_lang, target_lang, count=3):
        """让 AI 服务给出多个不同译法，供弹窗中的「更多译法」使用。"""
        source = LANGUAGE_NAMES.get(str(source_lang), str(source_lang))
        target = LANGUAGE_NAMES.get(str(target_lang), str(target_lang))
        system_prompt = (
            'You are a professional translation engine. '
            f'Translate the user text from {source} to {target}. '
            f'Give {int(count)} different natural translations, ordered from most natural. '
            'Return only a JSON array of strings, without explanations or markdown.'
        )

        payload = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': text},
            ],
            'temperature': 0.5,
            'stream': False,
        }
        content = self._with_retry(lambda: self._request(payload))
        return self._parse_alternatives(content, count)


class TranslatorChain(BaseTranslator):
    """按顺序尝试多个翻译服务，主服务失败时自动降级。"""

    def __init__(self, providers):
        if not providers:
            raise ConfigError('没有可用的翻译服务')
        self.providers = list(providers)
        self.primary = self.providers[0]
        self.from_lang = self.primary.from_lang
        self.to_lang = self.primary.to_lang
        self.max_chunk_chars = self.primary.max_chunk_chars
        self.config = self.primary.config
        self.config_path = self.primary.config_path

    def translate(self, text, from_lang=None, to_lang=None, progress=None, cancel_event=None):
        if not text.strip():
            return ''

        last_error = None
        for index, provider in enumerate(self.providers):
            try:
                return provider.translate(
                    text,
                    from_lang=from_lang,
                    to_lang=to_lang,
                    progress=progress,
                    cancel_event=cancel_event,
                )
            except TranslationError as exc:
                last_error = exc
                if exc.partial or (cancel_event is not None and cancel_event.is_set()):
                    raise
                if index < len(self.providers) - 1:
                    logging.warning(
                        "翻译服务 %s 失败，尝试备用服务: %s",
                        provider.PROVIDER_NAME,
                        exc,
                    )

        if last_error is not None:
            raise last_error
        raise TranslationError('翻译失败')

    def translate_chunk(self, text, source_lang, target_lang):
        return self.primary.translate_chunk(text, source_lang, target_lang)

    @property
    def supports_alternatives(self) -> bool:
        return bool(getattr(self.primary, 'supports_alternatives', False))

    def translate_alternatives(self, text, from_lang=None, to_lang=None, count=3):
        if not self.supports_alternatives:
            raise TranslationError('当前翻译服务不支持多候选译法', retryable=False)
        return self.primary.translate_alternatives(
            text,
            from_lang or self.from_lang,
            to_lang or self.to_lang,
            count=count,
        )

    def __getattr__(self, name):
        # 让设置页/测试可以透明访问主服务属性（如 app_id）。
        return getattr(self.primary, name)


def _build_provider(provider, config_path, config):
    if provider == 'baidu':
        return BaiduTranslator(config_path, config)
    if provider == 'deepl':
        return DeepLTranslator(config_path, config)
    if provider == 'openai':
        return OpenAICompatibleTranslator(config_path, config, provider='openai')
    if provider == 'ollama':
        return OpenAICompatibleTranslator(config_path, config, provider='ollama')
    if provider == 'google':
        return GoogleTranslator(config_path, config)
    if provider == 'azure':
        return AzureTranslator(config_path, config)
    if provider == 'tencent':
        return TencentTranslator(config_path, config)
    raise ConfigError(f'未知的翻译服务: {provider}')


def create_translator(config_path=None, config=None, strict=False):
    """按配置创建主服务，并组装可选的降级链。

    strict=True 时主服务必须可用（设置页保存/测试使用）；
    strict=False 时允许主服务凭据缺失，只要备用服务可用。
    """
    if config is None:
        config = _load_config_file(config_path)

    config = normalize_config(config)
    translation = config.get('translation', {})
    primary = str(translation.get('provider', 'baidu') or 'baidu')
    fallback = translation.get('fallback', [])
    order = [primary] + [item for item in fallback if item != primary]

    providers = []
    primary_error = None

    for index, provider in enumerate(order):
        try:
            providers.append(_build_provider(provider, config_path, config))
        except ConfigError as exc:
            if index == 0:
                primary_error = exc
                if strict:
                    raise
            logging.warning("翻译服务 %s 不可用: %s", provider, exc)

    if not providers:
        raise primary_error or ConfigError('没有可用的翻译服务')

    if len(providers) == 1:
        return providers[0]
    return TranslatorChain(providers)
