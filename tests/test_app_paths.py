import sys
from pathlib import Path

import app_paths


def test_base_dir_is_source_dir_when_not_frozen(monkeypatch):
    monkeypatch.delattr(sys, 'frozen', raising=False)
    assert app_paths.base_dir() == Path(app_paths.__file__).resolve().parent


def test_base_dir_uses_exe_dir_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'TranslationTool.exe'))

    assert app_paths.base_dir() == tmp_path
    assert app_paths.config_path() == tmp_path / 'config.json'


def test_resource_dir_uses_meipass_when_frozen(monkeypatch, tmp_path):
    bundle = tmp_path / 'bundle'
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(bundle), raising=False)
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'TranslationTool.exe'))

    assert app_paths.resource_dir() == bundle
    assert app_paths.example_config_path() == bundle / 'config.example.json'
    assert app_paths.icon_path() == bundle / 'assets' / 'icon.ico'


def test_log_path_uses_localappdata_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'TranslationTool.exe'))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))

    assert app_paths.log_path() == tmp_path / 'local' / app_paths.APP_NAME / 'app.log'
    assert app_paths.history_path() == tmp_path / 'local' / app_paths.APP_NAME / 'history.json'
