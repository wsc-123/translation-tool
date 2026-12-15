import json

import pytest

import config_utils
import secret_store


def test_normalize_legacy_baidu_migrates_to_providers():
    config = {
        'baidu': {'app_id': 'app', 'secret_key': 'secret'},
        'translation': {'from_lang': 'en', 'to_lang': 'zh'},
    }

    normalized = config_utils.normalize_config(config)

    assert normalized['schema_version'] == config_utils.CONFIG_VERSION
    assert normalized['providers']['baidu']['app_id'] == 'app'
    assert normalized['providers']['baidu']['secret_key'] == 'secret'
    assert normalized['translation']['provider'] == 'baidu'
    assert normalized['translation']['from_lang'] == 'en'
    assert normalized['hotkeys']['selection_translate']
    assert normalized['hotkeys']['toggle_auto_translate']
    assert normalized['privacy']['excluded_processes']


def test_normalize_splits_process_list():
    normalized = config_utils.normalize_config({
        'privacy': {'excluded_processes': 'a.exe，b.exe; c.exe'},
    })

    assert normalized['privacy']['excluded_processes'] == ['a.exe', 'b.exe', 'c.exe']


def test_merge_updates_deep_merges_sections():
    base = {
        'translation': {'provider': 'baidu', 'timeout': 10},
        'providers': {'baidu': {'app_id': 'old', 'secret_key': 'old'}},
        'unknown': {'keep': True},
    }
    updates = {
        'translation': {'provider': 'deepl'},
        'providers': {'baidu': {'app_id': 'new'}},
    }

    merged = config_utils.merge_updates(base, updates)

    assert merged['translation']['provider'] == 'deepl'
    assert merged['translation']['timeout'] == 10
    assert merged['providers']['baidu'] == {'app_id': 'new', 'secret_key': 'old'}
    assert merged['unknown'] == {'keep': True}
    assert base['translation']['provider'] == 'baidu'


def test_write_config_atomic_keeps_backup(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text('{"old": true}', encoding='utf-8')

    config_utils.write_config_atomic(path, {'schema_version': 2, 'new': True})

    assert json.loads(path.read_text(encoding='utf-8'))['new'] is True
    assert json.loads((tmp_path / 'config.json.bak').read_text(encoding='utf-8'))['old'] is True


@pytest.mark.parametrize('fail_on', [b'old', b'new'])
def test_failed_protection_leaves_both_files_untouched(monkeypatch, tmp_path, fail_on):
    path = tmp_path / 'config.json'
    backup = tmp_path / 'config.json.bak'
    original = '{"baidu": {"secret_key": "old"}}'
    path.write_text(original)
    backup.write_text('{}')

    def protect(data):
        if data == fail_on:
            raise OSError('DPAPI unavailable')
        return b'protected'

    monkeypatch.setattr(secret_store, '_protect_data', protect)
    with pytest.raises(secret_store.SecretError, match='未保存'):
        config_utils.write_config_atomic(path, {'providers': {'azure': {'api_key': 'new'}}})
    assert path.read_text() == original
    assert backup.read_text() == '{}'
    assert len(list(tmp_path.iterdir())) == 2


def test_save_protects_legacy_backup_and_new_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(secret_store, '_protect_data', lambda data: b'protected')
    path = tmp_path / 'config.json'
    path.write_text('{"baidu": {"secret_key": "old"}}')
    config_utils.write_config_atomic(path, {'providers': {'azure': {'api_key': 'new'}}})
    backup = json.loads((tmp_path / 'config.json.bak').read_text())
    assert secret_store.is_protected(backup['baidu']['secret_key'])
    assert secret_store.is_protected(json.loads(path.read_text())['providers']['azure']['api_key'])


def test_read_config_strict_raises_on_invalid_json(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text('not json', encoding='utf-8')

    with pytest.raises(ValueError):
        config_utils.read_config(path, strict=True)

    assert config_utils.read_config(path) == {}


def test_config_needs_setup_for_providers():
    assert config_utils.config_needs_setup({})
    assert config_utils.config_needs_setup({
        'translation': {'provider': 'baidu'},
        'providers': {'baidu': {'app_id': '你的百度翻译APP_ID', 'secret_key': 'x'}},
    })
    assert not config_utils.config_needs_setup({
        'translation': {'provider': 'baidu'},
        'providers': {'baidu': {'app_id': '123', 'secret_key': 'secret'}},
    })
    assert config_utils.config_needs_setup({
        'translation': {'provider': 'deepl'},
        'providers': {'deepl': {'api_key': ''}},
    })
    assert not config_utils.config_needs_setup({
        'translation': {'provider': 'deepl'},
        'providers': {'deepl': {'api_key': 'key'}},
    })
    assert config_utils.config_needs_setup({
        'translation': {'provider': 'ollama'},
        'providers': {'ollama': {'model': ''}},
    })


def test_config_needs_setup_accepts_configured_fallback():
    assert not config_utils.config_needs_setup({
        'translation': {'provider': 'baidu', 'fallback': ['deepl']},
        'providers': {
            'baidu': {'app_id': '', 'secret_key': ''},
            'deepl': {'api_key': 'key'},
        },
    })


def test_split_process_list_accepts_lists_and_strings():
    assert config_utils.split_process_list(['a.exe', ' b.exe ']) == ['a.exe', 'b.exe']
    assert config_utils.split_process_list('a.exe, b.exe\nc.exe') == ['a.exe', 'b.exe', 'c.exe']


def test_normalize_adds_google_and_updates_defaults():
    normalized = config_utils.normalize_config({})

    assert normalized['providers']['google']['api_key'] == ''
    assert normalized['providers']['google']['endpoint'].startswith('https://')
    assert normalized['updates'] == {'check_on_startup': False}


def test_normalize_dedupes_fallback_services():
    normalized = config_utils.normalize_config({
        'translation': {'fallback': ['deepl', 'google', 'deepl', 'unknown']},
    })

    assert normalized['translation']['fallback'] == ['deepl', 'google']


def test_config_needs_setup_supports_google():
    assert config_utils.config_needs_setup({
        'translation': {'provider': 'google'},
        'providers': {'google': {'api_key': ''}},
    })
    assert not config_utils.config_needs_setup({
        'translation': {'provider': 'google'},
        'providers': {'google': {'api_key': 'key'}},
    })
