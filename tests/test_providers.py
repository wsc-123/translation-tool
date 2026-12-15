import json

import pytest

from translator import (
    AzureTranslator,
    BaiduTranslator,
    ConfigError,
    DeepLTranslator,
    GoogleTranslator,
    OpenAICompatibleTranslator,
    RateLimiter,
    TencentTranslator,
    TranslationError,
    TranslatorChain,
    create_translator,
)


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]


def make_baidu(responses):
    translator = object.__new__(BaiduTranslator)
    translator.app_id = 'app'
    translator.secret_key = 'secret'
    translator.api_url = 'https://example.invalid/translate'
    translator.timeout = 1
    translator.max_retries = 2
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = FakeSession(responses)
    return translator


def make_deepl(response):
    translator = object.__new__(DeepLTranslator)
    translator.api_key = 'deepl-key'
    translator.endpoint = 'https://example.invalid/deepl'
    translator.timeout = 1
    translator.max_retries = 0
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = FakeSession([response])
    return translator


def make_openai(response, provider='openai'):
    translator = object.__new__(OpenAICompatibleTranslator)
    translator.provider = provider
    translator.api_key = 'openai-key' if provider == 'openai' else ''
    translator.model = 'test-model'
    translator.endpoint = 'https://example.invalid/v1/chat/completions'
    translator.timeout = 1
    translator.max_retries = 0
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = FakeSession([response])
    translator.from_lang = 'zh'
    translator.to_lang = 'en'
    translator.max_chunk_chars = 3500
    translator.config = {}
    translator.config_path = None
    return translator


def make_google(response):
    translator = object.__new__(GoogleTranslator)
    translator.api_key = 'google-key'
    translator.endpoint = 'https://example.invalid/google'
    translator.timeout = 1
    translator.max_retries = 0
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = FakeSession([response])
    return translator


def make_azure(response):
    translator = object.__new__(AzureTranslator)
    translator.api_key = 'azure-key'
    translator.region = 'eastasia'
    translator.endpoint = 'https://example.invalid/azure'
    translator.timeout = 1
    translator.max_retries = 0
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = FakeSession([response])
    return translator


def make_tencent(response):
    translator = object.__new__(TencentTranslator)
    translator.secret_id = 'secret-id'
    translator.secret_key = 'secret-key'
    translator.region = 'ap-guangzhou'
    translator.endpoint = 'https://tmt.example.invalid'
    translator.host = 'tmt.example.invalid'
    translator.timeout = 1
    translator.max_retries = 0
    translator.retry_backoff = 0
    translator.rate_limiter = RateLimiter(0)
    translator.session = FakeSession([response])
    return translator


def test_baidu_retries_429_then_succeeds():
    translator = make_baidu([
        FakeResponse({}, status_code=429, headers={'Retry-After': '0'}),
        FakeResponse({'trans_result': [{'dst': '你好'}]}),
    ])

    assert translator.translate_chunk('hello', 'en', 'zh') == '你好'
    assert len(translator.session.calls) == 2


def test_baidu_does_not_retry_400():
    translator = make_baidu([FakeResponse({}, status_code=400)])

    with pytest.raises(TranslationError) as excinfo:
        translator.translate_chunk('hello', 'en', 'zh')

    assert excinfo.value.retryable is False
    assert len(translator.session.calls) == 1


def test_deepl_maps_language_and_parses_response():
    translator = make_deepl(FakeResponse({'translations': [{'text': '你好'}]}))

    assert translator.translate_chunk('hello', 'en', 'zh') == '你好'
    args, kwargs = translator.session.calls[0]
    assert kwargs['data']['target_lang'] == 'ZH'
    assert kwargs['data']['source_lang'] == 'EN'
    assert kwargs['headers']['Authorization'].startswith('DeepL-Auth-Key')


def test_openai_parses_content_and_sends_prompt():
    translator = make_openai(FakeResponse({
        'choices': [{'message': {'content': ' 你好 '}}],
    }))

    assert translator.translate_chunk('hello', 'en', 'zh') == '你好'
    args, kwargs = translator.session.calls[0]
    assert kwargs['json']['model'] == 'test-model'
    assert kwargs['json']['messages'][-1]['content'] == 'hello'
    assert kwargs['headers']['Authorization'] == 'Bearer openai-key'


def test_ollama_does_not_require_api_key():
    translator = make_openai(FakeResponse({
        'choices': [{'message': {'content': '你好'}}],
    }), provider='ollama')

    assert translator.translate_chunk('hello', 'en', 'zh') == '你好'
    assert 'Authorization' not in translator.session.calls[0][1]['headers']


def test_google_maps_language_and_unescapes_result():
    translator = make_google(FakeResponse({
        'data': {'translations': [{'translatedText': '你好 &amp; 世界'}]},
    }))

    assert translator.translate_chunk('hello & world', 'en', 'zh') == '你好 & 世界'
    args, kwargs = translator.session.calls[0]
    assert kwargs['data']['target'] == 'zh-CN'
    assert kwargs['data']['source'] == 'en'
    assert kwargs['params']['key'] == 'google-key'


def test_google_omits_source_when_auto_detecting():
    translator = make_google(FakeResponse({
        'data': {'translations': [{'translatedText': '你好'}]},
    }))

    assert translator.translate_chunk('hello', 'auto', 'zh') == '你好'
    _, kwargs = translator.session.calls[0]
    assert 'source' not in kwargs['data']


def test_google_requires_api_key():
    with pytest.raises(ConfigError):
        GoogleTranslator(config={
            'translation': {'provider': 'google'},
            'providers': {'google': {'api_key': ''}},
        })


def test_google_includes_error_detail_from_http_body():
    translator = make_google(FakeResponse(
        {'error': {'message': 'API key not valid'}}, status_code=400
    ))

    with pytest.raises(TranslationError) as excinfo:
        translator.translate_chunk('hello', 'en', 'zh')

    assert 'API key not valid' in str(excinfo.value)


def test_create_translator_builds_google():
    translator = create_translator(config={
        'translation': {'provider': 'google'},
        'providers': {'google': {'api_key': 'key'}},
    }, strict=True)

    assert isinstance(translator, GoogleTranslator)


def test_create_translator_builds_azure():
    translator = create_translator(config={
        'translation': {'provider': 'azure'},
        'providers': {'azure': {'api_key': 'key', 'region': 'eastasia'}},
    }, strict=True)

    assert isinstance(translator, AzureTranslator)


def test_create_translator_builds_tencent():
    translator = create_translator(config={
        'translation': {'provider': 'tencent'},
        'providers': {'tencent': {'secret_id': 'id', 'secret_key': 'key'}},
    }, strict=True)

    assert isinstance(translator, TencentTranslator)


def test_chain_reports_primary_alternatives_support():
    chain = TranslatorChain([
        make_openai(FakeResponse({'choices': [{'message': {'content': 'x'}}]})),
        WorkingTranslator(),
    ])

    assert chain.supports_alternatives is True


def test_azure_maps_language_and_parses_response():
    translator = make_azure(FakeResponse([{'translations': [{'text': '你好'}]}]))

    assert translator.translate_chunk('hello', 'en', 'zh') == '你好'
    args, kwargs = translator.session.calls[0]
    assert kwargs['params']['to'] == 'zh-Hans'
    assert kwargs['params']['from'] == 'en'
    assert kwargs['headers']['Ocp-Apim-Subscription-Key'] == 'azure-key'
    assert kwargs['headers']['Ocp-Apim-Subscription-Region'] == 'eastasia'
    assert kwargs['json'] == [{'Text': 'hello'}]


def test_azure_requires_api_key():
    with pytest.raises(ConfigError):
        AzureTranslator(config={
            'translation': {'provider': 'azure'},
            'providers': {'azure': {'api_key': ''}},
        })


def test_tencent_signs_request_and_parses_response():
    translator = make_tencent(FakeResponse({
        'Response': {'TargetText': '你好', 'RequestId': 'request-id'},
    }))

    assert translator.translate_chunk('hello', 'en', 'zh') == '你好'
    args, kwargs = translator.session.calls[0]
    headers = kwargs['headers']
    assert headers['Authorization'].startswith(
        'TC3-HMAC-SHA256 Credential=secret-id/'
    )
    assert headers['X-TC-Action'] == 'TextTranslate'
    assert headers['X-TC-Version'] == '2018-03-21'
    payload = json.loads(kwargs['data'].decode('utf-8'))
    assert payload == {
        'SourceText': 'hello', 'Source': 'en', 'Target': 'zh', 'ProjectId': 0,
    }


def test_tencent_maps_error_and_retryable_flag():
    translator = make_tencent(FakeResponse({
        'Response': {
            'Error': {'Code': 'InternalError', 'Message': '服务内部错误'},
            'RequestId': 'request-id',
        },
    }))

    with pytest.raises(TranslationError) as excinfo:
        translator.translate_chunk('hello', 'en', 'zh')

    assert excinfo.value.code == 'InternalError'
    assert excinfo.value.retryable is True


def test_tencent_requires_credentials():
    with pytest.raises(ConfigError):
        TencentTranslator(config={
            'translation': {'provider': 'tencent'},
            'providers': {'tencent': {'secret_id': '', 'secret_key': ''}},
        })


def test_openai_parses_alternative_translations():
    translator = make_openai(FakeResponse({
        'choices': [{'message': {'content': '["你好","您好","喂"]'}}],
    }))

    assert translator.translate_alternatives('hello', 'en', 'zh', 3) == [
        '你好', '您好', '喂'
    ]


def test_openai_rejects_malformed_alternatives():
    with pytest.raises(TranslationError):
        OpenAICompatibleTranslator._parse_alternatives('not a json array')


class FailingTranslator:
    PROVIDER_NAME = 'failing'
    from_lang = 'zh'
    to_lang = 'en'
    max_chunk_chars = 100
    config = {}
    config_path = None

    def translate(self, text, **kwargs):
        raise TranslationError('boom', retryable=True)


class WorkingTranslator:
    PROVIDER_NAME = 'working'
    from_lang = 'zh'
    to_lang = 'en'
    max_chunk_chars = 100
    config = {}
    config_path = None

    def translate(self, text, **kwargs):
        return 'ok'


def test_chain_falls_back_after_non_partial_error():
    chain = TranslatorChain([FailingTranslator(), WorkingTranslator()])

    assert chain.translate('hello') == 'ok'


def test_chain_does_not_fall_back_when_partial_exists():
    error = TranslationError('boom', partial='部分')
    provider = FailingTranslator()
    provider.translate = lambda text, **kwargs: (_ for _ in ()).throw(error)
    chain = TranslatorChain([provider, WorkingTranslator()])

    with pytest.raises(TranslationError) as excinfo:
        chain.translate('hello')

    assert excinfo.value.partial == '部分'


def test_create_translator_builds_baidu():
    translator = create_translator(config={
        'translation': {'provider': 'baidu'},
        'providers': {'baidu': {'app_id': 'app', 'secret_key': 'secret'}},
    }, strict=True)

    assert isinstance(translator, BaiduTranslator)


def test_create_translator_uses_fallback_when_primary_unconfigured():
    translator = create_translator(config={
        'translation': {'provider': 'baidu', 'fallback': ['deepl']},
        'providers': {
            'baidu': {'app_id': '', 'secret_key': ''},
            'deepl': {'api_key': 'deepl-key'},
        },
    })

    assert isinstance(translator, DeepLTranslator)


def test_create_translator_strict_rejects_unconfigured_primary():
    with pytest.raises(ConfigError):
        create_translator(config={
            'translation': {'provider': 'baidu'},
            'providers': {'baidu': {'app_id': '', 'secret_key': ''}},
        }, strict=True)


def test_create_translator_builds_multi_fallback_chain():
    translator = create_translator(config={
        'translation': {'provider': 'baidu', 'fallback': ['deepl', 'google']},
        'providers': {
            'baidu': {'app_id': '', 'secret_key': ''},
            'deepl': {'api_key': 'deepl-key'},
            'google': {'api_key': 'google-key'},
        },
    })

    assert isinstance(translator, TranslatorChain)
    assert [provider.PROVIDER_NAME for provider in translator.providers] == [
        'deepl', 'google'
    ]


def test_translate_reports_progress_and_partial_on_cancel():
    translator = object.__new__(BaiduTranslator)
    translator.from_lang = 'zh'
    translator.to_lang = 'en'
    translator.max_chunk_chars = 3
    progress = []

    def fake_translate_chunk(chunk, source_lang, target_lang):
        progress.append(('chunk', chunk))
        return f'[{chunk}]'

    translator.translate_chunk = fake_translate_chunk
    result = translator.translate('abc\ndef', progress=lambda done, total: progress.append((done, total)))

    assert result == '[abc]\n[def]'
    assert (1, 2) in progress
    assert (2, 2) in progress

    import threading
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(TranslationError) as excinfo:
        translator.translate('abc\ndef', cancel_event=cancel)
    assert '取消' in str(excinfo.value)
