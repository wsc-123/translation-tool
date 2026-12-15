import tkinter as tk
from unittest.mock import Mock

import pytest

import translation_popup
import ui_windows


def test_popup_size_adjusts_for_text_and_work_area():
    short = translation_popup.popup_size('简短译文', 1440, 900, 1)
    long = translation_popup.popup_size('长文' * 300, 1440, 900, 1)
    assert short[0] < long[0] and short[1] < long[1]
    width, height = translation_popup.popup_size('长文' * 300, 1024, 768, 2)
    assert width <= 1024 and height <= 768


@pytest.fixture(scope='module')
def root():
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(root, monkeypatch):
    monkeypatch.setattr(translation_popup, 'fade_in_popup', lambda popup: None)
    monkeypatch.setattr(translation_popup, 'get_cursor_position', lambda: (1420, 880))
    app = Mock(root=root, current_popup=None, auto_translate={})
    app.load_config.return_value = {}
    app.get_work_area.return_value = (0, 0, 1440, 900)
    yield app
    for window in root.winfo_children():
        window.destroy()


def widgets(parent):
    for widget in parent.winfo_children():
        yield widget
        yield from widgets(widget)


def test_settings_first_run_opens_services(app):
    settings = ui_windows.SettingsWindow(app, first_run=True)
    settings.window.attributes('-alpha', 0)
    app.root.update()
    assert settings.page_frames['service'].winfo_ismapped()
    for key in settings.page_frames:
        settings._show_page(key)
        app.root.update()
        assert settings.page_frames[key].winfo_ismapped()


def test_unavailable_key_survives_unrelated_settings_change(app):
    app.load_config.return_value = {
        'translation': {'provider': 'ollama'},
        'providers': {'azure': {'api_key': 'dpapi:invalid'}},
    }
    settings = ui_windows.SettingsWindow(app)
    settings.window.attributes('-alpha', 0)
    settings.save()
    updates = app.save_settings.call_args.args[0]
    assert 'api_key' not in updates['providers']['azure']
    assert not app.show_notification.call_args.args[0].startswith('保存失败')


def test_popup_content_and_candidates_are_visible(app):
    app.translator.supports_alternatives = True
    for result in ['短句', '这是一条较长的译文。' * 120]:
        translation_popup.show_translation_popup(app, 'original ' * 80, result)
        popup = app.current_popup
        popup._update_alternatives(['第一种', '第二种', '第三种'])
        app.root.update()
        boxes = [w for w in widgets(popup) if isinstance(w, tk.Text)]
        assert [w.get('1.0', 'end-1c') for w in boxes] == ['original ' * 80, result]
        assert all(w.winfo_height() > 32 for w in boxes)
        for w in widgets(popup):
            if isinstance(w, tk.Button):
                assert w.winfo_ismapped() and w.winfo_width() > 20
        assert popup.winfo_x() + popup.winfo_width() <= 1440
        assert popup.winfo_y() + popup.winfo_height() <= 900


def test_history_filter_pin_and_copy_full_text(app, monkeypatch, tmp_path):
    from history_store import HistoryStore

    app.history = HistoryStore(tmp_path / 'history.json')
    app.history.add('keep this source', '完整译文' * 60)
    app.history.add('something else', '第二条')
    copied = []
    monkeypatch.setattr(ui_windows.pyperclip, 'copy', copied.append)
    history = ui_windows.HistoryWindow(app)
    history.window.attributes('-alpha', 0)
    history.search_var.set('keep')
    assert len(history.entries) == 1
    history.toggle_pin()
    assert app.history.items()[0]['pinned']
    history.copy_button.invoke()
    assert copied == ['完整译文' * 60]
    history.search_var.set('no match')
    assert history.boxes['result'].get('1.0', 'end-1c') == ''
    assert history.copy_button['state'] == 'disabled'


def test_candidate_selection_preserves_original_and_copies_full_text(app, monkeypatch):
    app.translator.supports_alternatives = True
    translation_popup.show_translation_popup(app, 'sample', '原译文内容')
    app.current_popup._update_alternatives(['第一条', '第二条' * 80])
    buttons = {w['text']: w for w in widgets(app.current_popup) if isinstance(w, tk.Button)}
    copied = []
    monkeypatch.setattr(translation_popup.pyperclip, 'copy', copied.append)
    buttons['复制译文'].invoke()
    buttons['候选 2'].invoke()
    buttons['复制译文'].invoke()
    assert copied == ['原译文内容', '第二条' * 80]


def test_edit_secondary_service_without_switching_primary(app):
    settings = ui_windows.SettingsWindow(app)
    settings.window.attributes('-alpha', 0)
    settings.edit_var.set('DeepL')
    settings._edit_provider()
    assert settings._current_provider() == 'baidu'
    assert settings.provider_frames['deepl'].winfo_manager() == 'pack'
    assert not settings.provider_frames['baidu'].winfo_manager()
    assert not settings.fallback_rows['baidu'].winfo_manager()


def test_fallback_service_has_config_entry(app):
    settings = ui_windows.SettingsWindow(app)
    settings.window.attributes('-alpha', 0)
    app.root.update()

    row = settings.fallback_rows['deepl']
    assert row.winfo_manager() == 'pack'
    configured = []
    settings.provider_frames['deepl'].winfo_children()  # 表单已构建
    settings.fallback_buttons['deepl'].invoke()
    assert settings.edit_var.get() == 'DeepL'
    assert settings.fallback_vars['deepl'].get()
    assert settings.provider_frames['deepl'].winfo_manager() == 'pack'
    configured.append(settings.edit_var.get())
    assert configured == ['DeepL']
    assert settings.fallback_status['deepl']['text'] == '缺少密钥'
    settings.deepl_key_var.set('sk-test')
    settings._refresh_fallback_status()
    assert settings.fallback_status['deepl']['text'] == '已配置'
