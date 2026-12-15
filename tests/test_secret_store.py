import os

import pytest

import secret_store

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='DPAPI 仅 Windows 可用')


def test_protect_roundtrip():
    encrypted = secret_store.protect('hello-secret')

    assert encrypted != 'hello-secret'
    assert secret_store.is_protected(encrypted)
    assert secret_store.unprotect(encrypted) == 'hello-secret'


def test_plaintext_and_placeholders_are_unchanged():
    assert secret_store.protect('') == ''
    assert secret_store.protect('你的百度翻译密钥') == '你的百度翻译密钥'
    assert secret_store.unprotect('plain-secret') == 'plain-secret'


def test_protect_config_covers_known_secret_fields():
    config = {
        'baidu': {'app_id': 'app', 'secret_key': 'baidu-secret'},
        'providers': {
            'baidu': {'app_id': 'app', 'secret_key': 'baidu-secret'},
            'deepl': {'api_key': 'deepl-key'},
            'openai': {'api_key': 'openai-key'},
            'google': {'api_key': 'google-key'},
        },
    }

    protected = secret_store.protect_config(config)

    assert protected is not config
    assert config['providers']['deepl']['api_key'] == 'deepl-key'
    assert secret_store.is_protected(protected['providers']['deepl']['api_key'])
    assert secret_store.is_protected(protected['providers']['openai']['api_key'])
    assert secret_store.is_protected(protected['providers']['google']['api_key'])
    assert secret_store.is_protected(protected['baidu']['secret_key'])

    restored = secret_store.unprotect_config(protected)
    assert restored['providers']['deepl']['api_key'] == 'deepl-key'
    assert restored['providers']['openai']['api_key'] == 'openai-key'
    assert restored['providers']['google']['api_key'] == 'google-key'
    assert restored['baidu']['secret_key'] == 'baidu-secret'
