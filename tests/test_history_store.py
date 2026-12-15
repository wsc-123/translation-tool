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


def test_search_filters_source_and_result(tmp_path):
    store = HistoryStore(tmp_path / 'history.json')
    store.add('hello world', '你好，世界', '剪贴板')
    store.add('good morning', '早上好', '自动弹窗')

    assert [item['source_text'] for item in store.items('hello')] == ['hello world']
    assert [item['source_text'] for item in store.items('早上')] == ['good morning']
    assert store.items('missing') == []


def test_toggle_pin_puts_item_first(tmp_path):
    store = HistoryStore(tmp_path / 'history.json')
    store.add('first', '第一')
    store.add('second', '第二')

    first_id = next(item['id'] for item in store.items() if item['source_text'] == 'first')
    assert store.toggle_pin(first_id) is True
    assert store.items()[0]['source_text'] == 'first'
    assert store.toggle_pin(first_id) is True
    assert not store.items()[0]['pinned']


def test_remove_item(tmp_path):
    store = HistoryStore(tmp_path / 'history.json')
    store.add('hello', '你好')
    item_id = store.items()[0]['id']

    assert store.remove(item_id) is True
    assert store.items() == []
    assert store.remove(item_id) is False


def test_pinned_item_survives_max_items_trimming(tmp_path):
    store = HistoryStore(tmp_path / 'history.json', max_items=2)
    store.add('pinned', '置顶')
    store.add('old', '旧')
    pinned_id = next(item['id'] for item in store.items() if item['source_text'] == 'pinned')
    store.toggle_pin(pinned_id)

    store.add('new', '新')

    texts = [item['source_text'] for item in store.items()]
    assert 'pinned' in texts
    assert 'new' in texts
    assert 'old' not in texts


def test_export_csv_and_markdown(tmp_path):
    store = HistoryStore(tmp_path / 'history.json')
    store.add('hello', '你好', '剪贴板')

    csv_path = tmp_path / 'history.csv'
    md_path = tmp_path / 'history.md'
    store.export(csv_path)
    store.export(md_path)

    csv_text = csv_path.read_text(encoding='utf-8-sig')
    md_text = md_path.read_text(encoding='utf-8')
    assert 'hello' in csv_text and '你好' in csv_text
    assert '# 翻译历史' in md_text
    assert 'hello' in md_text and '你好' in md_text
