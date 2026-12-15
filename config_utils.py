"""配置默认值、迁移与原子写入。"""

import copy
import json
import tempfile
import threading
from pathlib import Path

from privacy import DEFAULT_EXCLUDED_PROCESSES
from secret_store import SecretError, protect_config, unprotect

CONFIG_VERSION = 2
PROVIDER_KEYS = (
    'baidu', 'deepl', 'openai', 'ollama', 'google', 'azure', 'tencent'
)

DEFAULT_TRANSLATION = {
    'provider': 'baidu',
    'fallback': [],
    'from_lang': 'zh',
    'to_lang': 'en',
    'auto_direction': True,
    'show_popup': True,
    'max_chunk_chars': 1400,
    'min_interval': 1.1,
    'timeout': 10,
    'max_retries': 2,
    'retry_backoff': 1.5,
}

DEFAULT_HOTKEYS = {
    'clipboard_translate': 'f9',
    'selection_translate': 'ctrl+alt+t',
    'selection_translate_mouse_button': 'x2',
    'toggle_translation': 'ctrl+alt+d',
    'toggle_auto_translate': 'ctrl+alt+p',
    'screenshot_translate': 'ctrl+alt+o',
    'exit': 'ctrl+shift+q',
}

DEFAULT_AUTO_TRANSLATE = {
    'enabled': True,
    'from_lang': 'en',
    'to_lang': 'zh',
    'min_length': 10,
    'min_words': 2,
    'min_letter_ratio': 0.45,
    'poll_interval': 0.3,
    'popup_seconds': 0,
}

DEFAULT_HISTORY = {
    'enabled': True,
    'persist': False,
    'max_items': 50,
}

DEFAULT_PRIVACY = {
    'excluded_processes': list(DEFAULT_EXCLUDED_PROCESSES),
}

DEFAULT_BEHAVIOR = {
    'restore_clipboard_after_selection': False,
    # 启动时先暂停所有翻译，用户按需开启，避免开机后误触发热键或误翻剪贴板。
    'start_paused': True,
}

DEFAULT_UPDATES = {
    'check_on_startup': False,
}

DEFAULT_OCR = {
    'language': '',
}

DEFAULT_SPEECH = {
    'rate': 0,
    'volume': 100,
}

DEFAULT_PROVIDERS = {
    'baidu': {
        'app_id': '',
        'secret_key': '',
    },
    'deepl': {
        'api_key': '',
        'endpoint': 'https://api-free.deepl.com/v2/translate',
    },
    'openai': {
        'api_key': '',
        'base_url': 'https://api.openai.com/v1',
        'model': 'gpt-4o-mini',
    },
    'ollama': {
        'api_key': '',
        'base_url': 'http://127.0.0.1:11434/v1',
        'model': 'qwen2.5:7b',
    },
    'google': {
        'api_key': '',
        'endpoint': 'https://translation.googleapis.com/language/translate/v2',
    },
    'azure': {
        'api_key': '',
        'region': '',
        'endpoint': 'https://api.cognitive.microsofttranslator.com',
    },
    'tencent': {
        'secret_id': '',
        'secret_key': '',
        'region': 'ap-guangzhou',
    },
}

_CONFIG_LOCK = threading.Lock()


def _ensure_dict(parent, key, defaults=None):
    current = parent.get(key)
    if not isinstance(current, dict):
        current = {}
        parent[key] = current
    for default_key, default_value in (defaults or {}).items():
        if default_key not in current:
            current[default_key] = copy.deepcopy(default_value)
    return current


def split_process_list(value):
    """把界面上的逗号分隔文本或配置列表统一成列表。"""
    if isinstance(value, (list, tuple)):
        items = value
    else:
        text = str(value or '')
        for separator in ('；', ';', '\n', '，'):
            text = text.replace(separator, ',')
        items = text.split(',')

    return [str(item).strip() for item in items if str(item).strip()]


def normalize_config(config):
    """补齐默认值并做向后兼容迁移，返回新字典。"""
    result = copy.deepcopy(config) if isinstance(config, dict) else {}

    result['schema_version'] = CONFIG_VERSION

    providers = _ensure_dict(result, 'providers')
    for provider, defaults in DEFAULT_PROVIDERS.items():
        _ensure_dict(providers, provider, defaults)

    # 旧版只有顶层 baidu 段；迁移到 providers，并保留顶层字段兼容旧代码。
    legacy_baidu = _ensure_dict(result, 'baidu')
    provider_baidu = providers['baidu']
    for key in ('app_id', 'secret_key'):
        if not provider_baidu.get(key) and legacy_baidu.get(key):
            provider_baidu[key] = legacy_baidu[key]
        if not legacy_baidu.get(key) and provider_baidu.get(key):
            legacy_baidu[key] = provider_baidu[key]

    translation = _ensure_dict(result, 'translation', DEFAULT_TRANSLATION)
    fallback = translation.get('fallback')
    if isinstance(fallback, str):
        fallback = [fallback]
    elif not isinstance(fallback, (list, tuple)):
        fallback = []
    clean_fallback = []
    for item in fallback:
        item = str(item).strip()
        if item in PROVIDER_KEYS and item not in clean_fallback:
            clean_fallback.append(item)
    translation['fallback'] = clean_fallback

    _ensure_dict(result, 'hotkeys', DEFAULT_HOTKEYS)
    _ensure_dict(result, 'auto_translate', DEFAULT_AUTO_TRANSLATE)
    _ensure_dict(result, 'history', DEFAULT_HISTORY)
    _ensure_dict(result, 'behavior', DEFAULT_BEHAVIOR)
    _ensure_dict(result, 'updates', DEFAULT_UPDATES)
    _ensure_dict(result, 'ocr', DEFAULT_OCR)
    _ensure_dict(result, 'speech', DEFAULT_SPEECH)

    privacy = _ensure_dict(result, 'privacy')
    if 'excluded_processes' not in privacy:
        privacy['excluded_processes'] = list(DEFAULT_EXCLUDED_PROCESSES)
    else:
        privacy['excluded_processes'] = split_process_list(privacy['excluded_processes'])

    return result


def merge_updates(config, updates):
    """递归合并设置窗口提交的局部配置。"""
    result = copy.deepcopy(config) if isinstance(config, dict) else {}

    def merge(parent, patch):
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(parent.get(key), dict):
                merge(parent[key], value)
            else:
                parent[key] = copy.deepcopy(value)

    merge(result, updates or {})
    return result


def read_config(path, strict=False):
    """读取并规范化配置；不存在时返回空配置。

    strict=True 时 JSON 解析错误会抛出 ValueError，供翻译器提示用户。
    """
    path = Path(path)
    if not path.exists():
        return {}

    try:
        with path.open('r', encoding='utf-8') as handle:
            data = json.load(handle)
    except ValueError:
        if strict:
            raise
        return {}

    if not isinstance(data, dict):
        if strict:
            raise ValueError('config.json 顶层必须是对象')
        return {}

    return normalize_config(data)


def _replace_json(path: Path, data):
    content = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    handle = tempfile.NamedTemporaryFile(
        mode='w', encoding='utf-8', dir=path.parent, suffix='.tmp', delete=False
    )
    tmp_path = Path(handle.name)
    try:
        with handle:
            handle.write(content)
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def write_config_atomic(path, config):
    """配置和旧版备份都先加密。两份数据都就绪后才开始写盘。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with _CONFIG_LOCK:
        protected = protect_config(config)
        previous = None
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding='utf-8'))
            except ValueError:
                # 修复损坏的 JSON 时保留上一次有效的备份。
                pass
        if isinstance(previous, dict):
            _replace_json(path.with_suffix('.json.bak'), protect_config(previous))
        _replace_json(path, protected)


def _clean(value):
    return str(value or '').strip()


def _secret(value):
    value = _clean(value)
    if not value:
        return ''
    try:
        return _clean(unprotect(value))
    except SecretError:
        return ''


def _provider_configured(provider, providers):
    if provider == 'baidu':
        baidu = providers.get('baidu', {})
        app_id = _clean(baidu.get('app_id'))
        secret = _secret(baidu.get('secret_key'))
        return bool(app_id and secret
                    and not app_id.startswith('你的')
                    and not secret.startswith('你的'))

    if provider == 'deepl':
        api_key = _secret(providers.get('deepl', {}).get('api_key'))
        return bool(api_key and not api_key.startswith('你的'))

    if provider == 'openai':
        openai = providers.get('openai', {})
        api_key = _secret(openai.get('api_key'))
        model = _clean(openai.get('model'))
        return bool(api_key and not api_key.startswith('你的')
                    and model and not model.startswith('你的'))

    if provider == 'ollama':
        ollama = providers.get('ollama', {})
        model = _clean(ollama.get('model'))
        return bool(model and not model.startswith('你的'))

    if provider == 'google':
        api_key = _secret(providers.get('google', {}).get('api_key'))
        return bool(api_key and not api_key.startswith('你的'))

    if provider == 'azure':
        api_key = _secret(providers.get('azure', {}).get('api_key'))
        return bool(api_key and not api_key.startswith('你的'))

    if provider == 'tencent':
        tencent = providers.get('tencent', {})
        secret_id = _clean(tencent.get('secret_id'))
        secret_key = _secret(tencent.get('secret_key'))
        return bool(secret_id and secret_key
                    and not secret_id.startswith('你的'))

    return False


def provider_configured(config, provider):
    """判断某个翻译服务的必填项是否已填好（不计占位符）。"""
    config = normalize_config(config)
    return _provider_configured(str(provider or ''), config.get('providers', {}))


def config_needs_setup(config):
    """判断当前主翻译服务（或任一备用服务）是否可用。"""
    config = normalize_config(config)
    translation = config.get('translation', {})
    provider = str(translation.get('provider', 'baidu') or 'baidu')
    providers = config.get('providers', {})

    if _provider_configured(provider, providers):
        return False

    for fallback in translation.get('fallback', []):
        if _provider_configured(fallback, providers):
            return False

    return True


def get_provider_config(config, provider):
    config = normalize_config(config)
    return config.get('providers', {}).get(provider, {})
