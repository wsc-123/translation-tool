"""翻译历史存储：内存队列 + 可选的本地持久化。"""

import csv
import json
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any


class HistoryStore:
    def __init__(self, path, enabled=True, persist=False, max_items=50):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._enabled = bool(enabled)
        self._persist = bool(persist)
        self._max_items = max(1, int(max_items))
        self._items: deque[dict[str, Any]] = deque(maxlen=self._max_items)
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
                    kept = list(self._items)[-new_max:]
                    self._items = deque(kept, maxlen=new_max)

            items = list(self._items)
            should_save = self._persist

        if should_save:
            self._save(items)

    def add(self, source_text, result, source_type='剪贴板'):
        """新增一条记录；历史被关闭时直接忽略。"""
        if not source_text or not result:
            return

        entry = {
            'id': uuid.uuid4().hex,
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'source': source_type,
            'source_text': source_text,
            'result': result,
            'pinned': False,
        }

        with self._lock:
            if not self._enabled:
                return
            self._append_locked(entry)
            items = list(self._items)
            should_save = self._persist

        if should_save:
            self._save(items)

    def items(self, query=None):
        """返回按「置顶优先、时间倒序」排列的快照，可按关键字过滤。"""
        with self._lock:
            items = list(self._items)

        keyword = str(query or '').strip().lower()
        if keyword:
            items = [
                item for item in items
                if keyword in str(item.get('source_text', '')).lower()
                or keyword in str(item.get('result', '')).lower()
                or keyword in str(item.get('source', '')).lower()
                or keyword in str(item.get('time', '')).lower()
            ]

        # 同一秒内新增的记录用原始下标兜底，保证最新的在最前。
        indexed = list(enumerate(items))
        indexed.sort(
            key=lambda pair: (
                bool(pair[1].get('pinned')),
                str(pair[1].get('time', '')),
                pair[0],
            ),
            reverse=True,
        )
        return [item for _, item in indexed]

    def remove(self, item_id):
        """删除指定记录。"""
        removed = False
        with self._lock:
            for index, item in enumerate(self._items):
                if item.get('id') == item_id:
                    del self._items[index]
                    removed = True
                    break
            items = list(self._items)
            should_save = removed and self._persist

        if should_save:
            self._save(items)
        return removed

    def toggle_pin(self, item_id):
        """切换置顶状态。"""
        changed = False
        with self._lock:
            for item in self._items:
                if item.get('id') == item_id:
                    item['pinned'] = not bool(item.get('pinned'))
                    changed = True
                    break
            items = list(self._items)
            should_save = changed and self._persist

        if should_save:
            self._save(items)
        return changed

    def clear(self):
        """清空内存和磁盘上的历史。"""
        with self._lock:
            self._items.clear()

        try:
            self.path.unlink()
        except OSError:
            pass

    def export(self, path):
        """导出全部历史；按扩展名选择 CSV 或 Markdown。"""
        path = Path(path)
        items = self.items()
        path.parent.mkdir(parents=True, exist_ok=True)

        if path.suffix.lower() == '.csv':
            with path.open('w', encoding='utf-8-sig', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(['时间', '来源', '原文', '译文', '置顶'])
                for item in items:
                    writer.writerow([
                        item.get('time', ''),
                        item.get('source', ''),
                        item.get('source_text', ''),
                        item.get('result', ''),
                        '是' if item.get('pinned') else '否',
                    ])
        else:
            lines = ['# 翻译历史', '']
            for item in items:
                source = str(item.get('source_text', '')).replace('\n', ' ')
                result = str(item.get('result', '')).replace('\n', ' ')
                pin = ' 📌' if item.get('pinned') else ''
                lines.append(
                    f"## {item.get('time', '')} · {item.get('source', '')}{pin}"
                )
                lines.append('')
                lines.append(f"**原文**：{source}")
                lines.append('')
                lines.append(f"**译文**：{result}")
                lines.append('')

            path.write_text('\n'.join(lines), encoding='utf-8')

        return path

    def _append_locked(self, entry):
        if len(self._items) >= self._max_items:
            for index, item in enumerate(self._items):
                if not item.get('pinned'):
                    del self._items[index]
                    break
            else:
                self._items.popleft()
        self._items.append(entry)

    def _load(self):
        if not self.path.exists():
            return

        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return

        if not isinstance(data, list):
            return

        valid = []
        for item in data:
            if not isinstance(item, dict) or not item.get('source_text') or not item.get('result'):
                continue
            item.setdefault('id', uuid.uuid4().hex)
            item['pinned'] = bool(item.get('pinned'))
            valid.append(item)

        self._items.extend(valid[-self._max_items:])

    def _save(self, items):
        with self._save_lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix('.json.tmp')
                tmp.write_text(
                    json.dumps(items, ensure_ascii=False, indent=2) + '\n',
                    encoding='utf-8',
                )
                tmp.replace(self.path)
            except OSError:
                pass
