"""翻译历史存储：内存队列 + 可选的本地持久化。"""

import json
import threading
import time
from collections import deque
from pathlib import Path


class HistoryStore:
    def __init__(self, path, enabled=True, persist=False, max_items=50):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._enabled = bool(enabled)
        self._persist = bool(persist)
        self._max_items = max(1, int(max_items))
        self._items = deque(maxlen=self._max_items)
        self._load()

    def configure(self, enabled=None, persist=None, max_items=None):
        """更新配置；条数变小时保留最近的记录。"""
        with self._lock:
            if enabled is not None:
                self._enabled = bool(enabled)
            if persist is not None:
                self._persist = bool(persist)
            if max_items is not None:
                new_max = max(1, int(max_items))
                if new_max != self._max_items:
                    self._max_items = new_max
                    self._items = deque(list(self._items)[-new_max:], maxlen=new_max)

            items = list(self._items)
            should_save = self._persist

        if should_save:
            self._save(items)

    def add(self, source_text, result, source_type='剪贴板'):
        """新增一条记录；历史被关闭时直接忽略。"""
        if not source_text or not result:
            return

        entry = {
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'source': source_type,
            'source_text': source_text,
            'result': result,
        }

        with self._lock:
            if not self._enabled:
                return
            self._items.append(entry)
            items = list(self._items)
            should_save = self._persist

        if should_save:
            self._save(items)

    def items(self):
        """返回按时间倒序排列的快照。"""
        with self._lock:
            return list(reversed(self._items))

    def clear(self):
        """清空内存和磁盘上的历史。"""
        with self._lock:
            self._items.clear()

        try:
            self.path.unlink()
        except OSError:
            pass

    def _load(self):
        if not self.path.exists():
            return

        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return

        if not isinstance(data, list):
            return

        valid = [
            item for item in data
            if isinstance(item, dict) and item.get('source_text') and item.get('result')
        ]
        self._items.extend(valid[-self._max_items:])

    def _save(self, items):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(self.path)
        except OSError:
            pass
