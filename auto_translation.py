"""剪贴板自动翻译只保留一个待处理请求，与手动翻译独立执行。"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable


class AutoTranslationQueue:
    def __init__(self, translate: Callable[[str, threading.Event], None], delay=0.15):
        self._translate = translate
        self._delay = delay
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='auto-translate')
        self._lock = threading.Lock()
        self._pending: tuple[str, threading.Event, float] | None = None
        self._current = threading.Event()
        self._running = False
        self._closed = False

    def submit(self, text: str):
        with self._lock:
            if self._closed:
                return
            self._current.set()
            self._current = threading.Event()
            self._pending = (text, self._current, time.monotonic() + self._delay)
            if not self._running:
                self._running = True
                self._pool.submit(self._drain)

    def _drain(self):
        while True:
            with self._lock:
                if self._pending is None:
                    self._running = False
                    return
                text, cancelled, deadline = self._pending
                self._pending = None
            if cancelled.wait(max(0, deadline - time.monotonic())):
                continue
            try:
                self._translate(text, cancelled)
            except Exception:
                logging.exception('自动翻译任务异常')

    def cancel(self):
        with self._lock:
            self._current.set()
            self._pending = None

    def shutdown(self, wait=False):
        with self._lock:
            self._closed = True
            self._current.set()
            self._pending = None
        self._pool.shutdown(wait=wait, cancel_futures=True)
