import hotkey_listener as h


def test_ensure_config_copies_example(monkeypatch, tmp_path):
    target = tmp_path / 'config.json'
    example = tmp_path / 'config.example.json'
    example.write_text('{"baidu": {}}', encoding='utf-8')

    monkeypatch.setattr(h.app_paths, 'config_path', lambda: target)
    monkeypatch.setattr(h.app_paths, 'example_config_path', lambda: example)
    monkeypatch.setattr(h, '_show_toast', lambda *args, **kwargs: None)
    monkeypatch.setattr(h.os, 'startfile', lambda *args, **kwargs: None)

    assert h.ensure_config() is False
    assert target.read_text(encoding='utf-8') == '{"baidu": {}}'
    assert h.ensure_config() is True
