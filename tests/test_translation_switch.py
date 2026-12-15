"""翻译总开关与启动暂停行为。"""

import time
from unittest.mock import Mock

import pytest

import hotkey_listener as h


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(h.app_paths, 'config_path', lambda: tmp_path / 'config.json')
    monkeypatch.setattr(h.app_paths, 'history_path', lambda: tmp_path / 'history.json')
    monkeypatch.setattr(h.privacy, 'should_skip_for_privacy', lambda _: (False, ''))
    app = h.TranslationHotkey()
    app.root = Mock()
    app.show_notification = Mock()
    app.show_translation_popup = Mock()
    app.translator = Mock()
    app.translator.max_chunk_chars = 100
    app.translator.supports_alternatives = False
    yield app
    app.auto_jobs.shutdown(wait=True)
    app.executor.shutdown()


def test_startup_is_paused_by_default(app):
    assert app.translation_enabled is False
    assert app.behavior['start_paused'] is True


def test_start_paused_can_be_disabled(monkeypatch, tmp_path):
    config_path = tmp_path / 'config.json'
    config_path.write_text('{"behavior": {"start_paused": false}}', encoding='utf-8')
    monkeypatch.setattr(h.app_paths, 'config_path', lambda: config_path)
    monkeypatch.setattr(h.app_paths, 'history_path', lambda: tmp_path / 'history.json')

    app = h.TranslationHotkey()

    assert app.translation_enabled is True
    app.auto_jobs.shutdown()
    app.executor.shutdown(wait=False, cancel_futures=True)


def test_toggle_translation_flips_state_and_updates_tray(app):
    tray = Mock()
    app.tray_icon = tray
    try:
        assert app.translation_enabled is False
        app.toggle_translation()
        assert app.translation_enabled is True
        app.toggle_translation()
        assert app.translation_enabled is False
    finally:
        app.tray_icon = None
    assert tray.update_menu.called


def test_paused_blocks_hotkey_handlers(app):
    calls = []
    app.run_in_background = lambda func, *args: calls.append(func)
    app.show_notification.reset_mock()

    app.on_clipboard_hotkey()
    app.on_selection_hotkey()
    app.on_selection_button()
    app.on_screenshot_hotkey()

    assert calls == []
    titles = [call.args[0] for call in app.show_notification.call_args_list]
    assert titles == ['翻译功能已暂停'] * 4


def test_paused_blocks_auto_clipboard_translation(app):
    app.translator.translate.return_value = '译文'
    app.handle_clipboard_change('This is a fairly long English sentence.')
    app.auto_jobs.shutdown(wait=True)
    assert app.translator.translate.call_count == 0
    assert app.ui_queue.empty()


def test_enabled_auto_clipboard_translation_runs(app):
    app.translation_enabled = True
    app.translator.translate.return_value = '译文'
    app.auto_jobs.shutdown(wait=True)
    app.auto_jobs = h.AutoTranslationQueue(app.translate_auto_clipboard_text, delay=0)
    app.handle_clipboard_change('This is a fairly long English sentence.')
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and app.translator.translate.call_count == 0:
        time.sleep(0.02)
    assert app.translator.translate.call_count == 1


def test_paused_translate_text_returns_empty_without_notification(app):
    app.show_notification.reset_mock()
    assert app.translate_text('hello') == ''
    assert app.translator.translate.call_count == 0
    app.show_notification.assert_not_called()


def test_enabled_translate_text_still_works(app):
    app.translation_enabled = True
    app.translator.translate.return_value = '你好'
    app.translator.from_lang = 'en'
    app.translator.to_lang = 'zh'
    app.config.setdefault('translation', {})['auto_direction'] = False

    assert app.translate_text('hello') == '你好'
    assert app.translator.translate.call_count == 1


def test_pause_cancels_running_auto_job(app):
    app.translation_enabled = True
    app.translator.translate.return_value = '你好'
    app.translate_auto_clipboard_text('hello world', app.auto_jobs._current)
    assert not app.ui_queue.empty()
    app.toggle_translation()
    app.process_ui_queue()
    app.show_translation_popup.assert_not_called()
