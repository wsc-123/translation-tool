from history_store import HistoryStore


def test_add_and_items_newest_first(tmp_path):
    store = HistoryStore(tmp_path / 'history.json')
    store.add('hello', '你好', '剪贴板')
    store.add('world', '世界', '自动弹窗')

    items = store.items()
    assert [item['source_text'] for item in items] == ['world', 'hello']
    assert items[0]['source'] == '自动弹窗'


def test_disabled_history_ignores_new_items(tmp_path):
    store = HistoryStore(tmp_path / 'history.json', enabled=False)
    store.add('hello', '你好')

    assert store.items() == []


def test_max_items_keeps_latest(tmp_path):
    store = HistoryStore(tmp_path / 'history.json', max_items=2)
    for index in range(4):
        store.add(f'text {index}', f'译文 {index}')

    assert [item['source_text'] for item in store.items()] == ['text 3', 'text 2']


def test_persistence_roundtrip(tmp_path):
    path = tmp_path / 'history.json'
    store = HistoryStore(path, persist=True)
    store.add('hello', '你好')
    assert path.exists()

    loaded = HistoryStore(path)
    assert loaded.items()[0]['result'] == '你好'


def test_clear_removes_file(tmp_path):
    path = tmp_path / 'history.json'
    store = HistoryStore(path, persist=True)
    store.add('hello', '你好')
    assert path.exists()

    store.clear()
    assert store.items() == []
    assert not path.exists()


def test_invalid_history_file_is_ignored(tmp_path):
    path = tmp_path / 'history.json'
    path.write_text('not json', encoding='utf-8')

    store = HistoryStore(path)
    assert store.items() == []
