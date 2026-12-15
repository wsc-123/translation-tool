"""快捷键校验：保存前先确认格式合法且互不冲突。"""

import keyboard

from translator import ConfigError


def validate_hotkeys(clipboard_hotkey, exit_hotkey, mouse_button,
                     selection_hotkey=None, toggle_hotkey=None, screenshot_hotkey=None,
                     toggle_translation_hotkey=None):
    """提前校验快捷键，避免保存后热键全部失效。"""
    required = (
        ('剪贴板翻译', clipboard_hotkey),
        ('退出程序', exit_hotkey),
    )
    optional = (
        ('选中翻译', selection_hotkey),
        ('暂停自动翻译', toggle_hotkey),
        ('截图翻译', screenshot_hotkey),
        ('开启或暂停翻译', toggle_translation_hotkey),
    )

    parsed = {}
    for name, value in required:
        if not value:
            raise ConfigError(f'{name}快捷键不能为空')
        try:
            parsed[name] = keyboard.parse_hotkey(value)
        except (ValueError, KeyError) as exc:
            raise ConfigError(f'{name}快捷键格式不正确: {exc}') from exc

    for name, value in optional:
        if not value:
            continue
        try:
            parsed[name] = keyboard.parse_hotkey(value)
        except (ValueError, KeyError) as exc:
            raise ConfigError(f'{name}快捷键格式不正确: {exc}') from exc

    duplicated = {}
    for name, combination in parsed.items():
        if combination in duplicated:
            raise ConfigError(f'{duplicated[combination]}和{name}快捷键不能相同')
        duplicated[combination] = name

    if mouse_button not in ('x', 'x2'):
        raise ConfigError('鼠标侧键只支持 x 或 x2')
