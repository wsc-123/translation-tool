import pytest
import requests

from update_checker import (
    UpdateCheckError,
    check_for_update,
    is_newer,
    parse_version,
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers, timeout))
        if self.error:
            raise self.error
        return self.response


def test_parse_version_handles_prefix_and_suffix():
    assert parse_version('v1.4.0') == (1, 4, 0)
    assert parse_version('1.4.0-beta') == (1, 4, 0)
    assert parse_version('') == ()
    assert parse_version(None) == ()


def test_is_newer_compares_numerically():
    assert is_newer('v1.4.0', '1.3.9')
    assert is_newer('1.10', '1.9')
    assert not is_newer('v1.3.0', '1.3.0')
    assert not is_newer('bad-tag', '1.0')


def test_check_for_update_returns_latest_release():
    session = FakeSession(FakeResponse({
        'tag_name': 'v1.4.0',
        'html_url': 'https://example.invalid/release',
        'body': 'release notes',
    }))

    result = check_for_update('1.3.0', session=session)

    assert result['is_newer'] is True
    assert result['latest'] == 'v1.4.0'
    assert result['url'] == 'https://example.invalid/release'
    assert result['notes'] == 'release notes'
    assert session.calls[0][1]['User-Agent'] == 'QuickTranslationTool'


def test_check_for_update_reports_http_error():
    session = FakeSession(FakeResponse({}, status_code=403))

    with pytest.raises(UpdateCheckError):
        check_for_update('1.3.0', session=session)


def test_check_for_update_wraps_network_error():
    session = FakeSession(error=requests.ConnectionError('boom'))

    with pytest.raises(UpdateCheckError) as excinfo:
        check_for_update('1.3.0', session=session)

    assert '无法连接' in str(excinfo.value)


def test_check_for_update_rejects_malformed_payload():
    session = FakeSession(FakeResponse(['not', 'a', 'dict']))

    with pytest.raises(UpdateCheckError):
        check_for_update('1.3.0', session=session)


def test_check_for_update_rejects_missing_tag():
    session = FakeSession(FakeResponse({'html_url': 'https://example.invalid'}))

    with pytest.raises(UpdateCheckError):
        check_for_update('1.3.0', session=session)
