"""检查 GitHub 最新 Release，与当前版本比较。"""

import re

import requests

REPO = 'wsc-123/translation-tool'
API_URL = f'https://api.github.com/repos/{REPO}/releases/latest'
RELEASES_URL = f'https://github.com/{REPO}/releases'
HEADERS = {
    'Accept': 'application/vnd.github+json',
    'User-Agent': 'QuickTranslationTool',
}

_VERSION_RE = re.compile(r'^\s*v?(\d+(?:\.\d+)*)', re.IGNORECASE)


class UpdateCheckError(RuntimeError):
    """检查更新失败（网络、限流或返回数据异常）。"""


def parse_version(value):
    """把 ``v1.4.0`` / ``1.4.0-beta`` 解析成可比较的数字元组。"""
    if not isinstance(value, str):
        return ()

    match = _VERSION_RE.match(value)
    if not match:
        return ()

    return tuple(int(part) for part in match.group(1).split('.'))


def is_newer(latest, current):
    """判断 latest 是否比 current 新；无法解析时返回 False。"""
    latest_parts = parse_version(latest)
    current_parts = parse_version(current)
    if not latest_parts or not current_parts:
        return False

    length = max(len(latest_parts), len(current_parts))
    latest_parts += (0,) * (length - len(latest_parts))
    current_parts += (0,) * (length - len(current_parts))
    return latest_parts > current_parts


def check_for_update(current_version, session=None, timeout=8, url=API_URL):
    """查询最新 Release。

    返回包含 ``latest`` / ``current`` / ``url`` / ``notes`` / ``is_newer`` 的字典；
    网络或接口异常时抛出 :class:`UpdateCheckError`。
    """
    session = session or requests.Session()

    try:
        response = session.get(url, headers=HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise UpdateCheckError(f'无法连接 GitHub: {exc}') from exc

    if response.status_code == 404:
        raise UpdateCheckError('仓库暂无发布版本')
    if response.status_code >= 400:
        raise UpdateCheckError(f'GitHub 返回 HTTP {response.status_code}')

    try:
        data = response.json()
    except ValueError as exc:
        raise UpdateCheckError('GitHub 返回了无法解析的数据') from exc

    if not isinstance(data, dict):
        raise UpdateCheckError('GitHub 返回结构异常')

    tag = str(data.get('tag_name') or '').strip()
    if not tag:
        raise UpdateCheckError('最新版本信息不完整')

    return {
        'latest': tag,
        'current': current_version,
        'url': str(data.get('html_url') or RELEASES_URL),
        'notes': str(data.get('body') or ''),
        'is_newer': is_newer(tag, current_version),
    }
