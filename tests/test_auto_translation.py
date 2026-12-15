import threading
from unittest.mock import Mock

import pytest

import hotkey_listener as h
from auto_translation import AutoTranslationQueue
from translator import BaseTranslator, TranslationError, TranslatorChain


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(h.app_paths, 'config_path', lambda: tmp_path / 'config.json')
    monkeypatch.setattr(h.app_paths, 'history_path', lambda: tmp_path / 'history.json')
    monkeypatch.setattr(h.privacy, 'should_skip_for_privacy', lambda _: (False, ''))
    app = h.TranslationHotkey()
    app.translation_enabled = True
    app.root = Mock()
    app.show_translation_popup = Mock()
    app.show_notification = Mock()
    app.translator = Mock()
    yield app
    app.auto_jobs.shutdown(wait=True)
    app.executor.shutdown()


def test_only_latest_pending_clipboard_runs():
    started = threading.Event()
    release = threading.Event()
    done = threading.Event()
    requests = []

    def worker(text, cancelled):
        requests.append((text, cancelled))
        if text == 'first':
            started.set()
            release.wait(3)
        else:
            done.set()

    jobs = AutoTranslationQueue(worker, delay=0)
    try:
        jobs.submit('first')
        assert started.wait(2)
        for i in range(100):
            jobs.submit(str(i))
        release.set()
        assert done.wait(2)
        assert [text for text, _ in requests] == ['first', '99']
        assert requests[0][1].is_set()
        assert not requests[1][1].is_set()
    finally:
        release.set()
        jobs.shutdown(wait=True)


def test_manual_task_does_not_wait_for_stale_response(app):
    started = threading.Event()
    release = threading.Event()
    completed = threading.Event()

    def slow_request(*args, **kwargs):
        started.set()
        release.wait(3)
        return '过期译文'

    app.translator.translate.side_effect = slow_request
    app.handle_clipboard_change('The previous translation')
    try:
        assert started.wait(2)
        app.run_in_background(completed.set)
        assert completed.wait(1)
    finally:
        release.set()
        app.auto_jobs.shutdown(wait=True)
    assert not app.history.items()
    assert app.ui_queue.empty()


def test_pause_discards_already_queued_popup(app):
    app.translator.translate.return_value = '你好'
    app.translate_auto_clipboard_text('hello world', app.auto_jobs._current)
    assert not app.ui_queue.empty()
    app.toggle_auto_translate()
    app.process_ui_queue()
    app.show_translation_popup.assert_not_called()


def test_cancel_during_retry_skips_backoff_and_fallback():
    event = threading.Event()
    provider = BaseTranslator({'translation': {'retry_backoff': 30}})
    fallback = Mock()

    def request():
        event.set()
        raise TranslationError('busy', retryable=True)

    provider.translate_chunk = lambda *args: provider._with_retry(request)
    with pytest.raises(TranslationError, match='已取消'):
        TranslatorChain([provider, fallback]).translate('test', cancel_event=event)
    fallback.translate.assert_not_called()
