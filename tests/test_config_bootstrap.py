import json

import pytest

import hotkey_listener as h
from translator import ConfigError


class FakeHistory:
    def configure(self, **kwargs):
        self.kwargs = kwargs


def test_ensure_config_copies_example(monkeypatch, tmp_path):
    target = tmp_path / 'config.json'
    example = tmp_path / 'config.example.json'
    example.write_text('{"baidu": {}}', encoding='utf-8')

    monkeypatch.setattr(h.app_paths, 'config_path', lambda: target)
    monkeypatch.setattr(h.app_paths, 'example_config_path', lambda: example)
    monkeypatch.setattr(h, '_show_toast', lambda *args, **kwargs: None)
    monkeypatch.setattr(h.os, 'startfile', lambda *args, **kwargs: None)

    assert h.ensure_config() is True
    assert target.read_text(encoding='utf-8') == '{"baidu": {}}'
    assert h.ensure_config() is True


def test_config_needs_setup_detects_placeholders():
    assert h.config_needs_setup({})
    assert h.config_needs_setup(
        {'baidu': {'app_id': '你的百度翻译APP_ID', 'secret_key': '你的百度翻译密钥'}}
    )
    assert not h.config_needs_setup({'baidu': {'app_id': '12345', 'secret_key': 'secret'}})


def test_validate_hotkeys_rejects_unknown_key():
    with pytest.raises(ConfigError):
        h.validate_hotkeys('f9', 'notakey', 'x2')

    with pytest.raises(ConfigError):
        h.validate_hotkeys('f9', 'ctrl+shift+q', 'left')


def test_apply_config_reloads_all_sections(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text(
        json.dumps(
            {
                'baidu': {'app_id': 'new-id', 'secret_key': 'new-secret'},
                'translation': {'from_lang': 'en', 'to_lang': 'zh'},
                'hotkeys': {
                    'clipboard_translate': 'f8',
                    'selection_translate_mouse_button': 'x',
                    'exit': 'ctrl+shift+w',
                },
                'auto_translate': {'min_length': 12},
                'history': {'max_items': 20},
            },
            ensure_ascii=False,
        ),
        encoding='utf-8',
    )
    monkeypatch.setattr(h.app_paths, 'config_path', lambda: config_path)

    app = object.__new__(h.TranslationHotkey)
    app.config = {}
    app.hotkey_handles = []
    app.history = FakeHistory()
    app.register_hotkeys = lambda: None

    app.apply_config()

    assert app.translator.app_id == 'new-id'
    assert app.translator.from_lang == 'en'
    assert app.auto_translate['min_length'] == 12
    assert app.history_config['max_items'] == 20
    assert app.clipboard_hotkey == 'f8'
    assert app.exit_hotkey == 'ctrl+shift+w'
    assert app.history.kwargs['max_items'] == 20


def test_app_starts_in_degraded_mode_without_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(h.app_paths, 'config_path', lambda: tmp_path / 'config.json')
    monkeypatch.setattr(h.app_paths, 'history_path', lambda: tmp_path / 'history.json')

    app = h.TranslationHotkey()

    assert app.translator is None
    assert app.updates == h.DEFAULT_UPDATES
    assert app.translation_enabled is False

    notices = []
    app.show_notification = lambda title, message, launch=None: notices.append(title)
    assert app.translate_text('hello') == ''
    assert notices == []
    app.translation_enabled = True
    assert app.translate_text('hello') == ''
    assert notices == ['未配置翻译服务']
    app.auto_jobs.shutdown()
    app.executor.shutdown(wait=False, cancel_futures=True)
