import privacy


def test_matches_process_supports_wildcards_and_case():
    assert privacy.matches_process('keepass.exe', ['keepass.exe'])
    assert privacy.matches_process('KeePassXC.exe', ['keepassxc.exe'])
    assert privacy.matches_process('icbc-bank.exe', ['*bank*.exe'])
    assert not privacy.matches_process('notepad.exe', ['keepass.exe'])


def test_should_skip_for_privacy_checks_foreground_and_owner(monkeypatch):
    monkeypatch.setattr(privacy, 'foreground_process_name', lambda: 'KeePass.exe')
    monkeypatch.setattr(privacy, 'clipboard_owner_process_name', lambda: 'explorer.exe')

    assert privacy.should_skip_for_privacy(['keepass.exe']) == (True, 'keepass.exe')


def test_should_skip_for_privacy_allows_normal_apps(monkeypatch):
    monkeypatch.setattr(privacy, 'foreground_process_name', lambda: 'notepad.exe')
    monkeypatch.setattr(privacy, 'clipboard_owner_process_name', lambda: 'notepad.exe')

    skip, name = privacy.should_skip_for_privacy(['keepass.exe'])
    assert skip is False
    assert name == 'notepad.exe'
