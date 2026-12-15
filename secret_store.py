"""敏感配置的本地保护。

Windows 下使用 DPAPI（CryptProtectData）加密密钥，密文以 ``dpapi:`` 开头。
加密不可用时停止保存，避免将密钥以明文写入配置。
"""

import base64
import copy
import ctypes
import os
from ctypes import wintypes

PREFIX = 'dpapi:'
CRYPTPROTECT_UI_FORBIDDEN = 0x01

# 需要加密的配置路径。兼容旧的顶层 ``baidu`` 段。
SECRET_PATHS = (
    ('baidu', 'secret_key'),
    ('providers', 'baidu', 'secret_key'),
    ('providers', 'deepl', 'api_key'),
    ('providers', 'openai', 'api_key'),
    ('providers', 'ollama', 'api_key'),
    ('providers', 'google', 'api_key'),
    ('providers', 'azure', 'api_key'),
    ('providers', 'tencent', 'secret_key'),
)


class SecretError(Exception):
    """密钥保护或解密失败。"""


def is_protected(value):
    return isinstance(value, str) and value.startswith(PREFIX)


def _protect_data(data):
    if os.name != 'nt':
        raise OSError('DPAPI only available on Windows')

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ('cbData', wintypes.DWORD),
            ('pbData', ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buffer = ctypes.create_string_buffer(data)
    blob_in = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), 'CryptProtectData failed')

    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _unprotect_data(data):
    if os.name != 'nt':
        raise OSError('DPAPI only available on Windows')

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ('cbData', wintypes.DWORD),
            ('pbData', ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buffer = ctypes.create_string_buffer(data)
    blob_in = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), 'CryptUnprotectData failed')

    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect(text):
    """加密明文；空值、占位符或已加密内容保持不变。"""
    if not isinstance(text, str) or not text or is_protected(text):
        return text
    if text == '你的百度翻译密钥':
        return text

    try:
        encrypted = _protect_data(text.encode('utf-8'))
    except OSError as exc:
        raise SecretError('Windows 无法加密密钥，配置未保存。请检查当前用户的 DPAPI 是否可用。') from exc

    return PREFIX + base64.b64encode(encrypted).decode('ascii')


def unprotect(value):
    """解密 ``dpapi:`` 开头的内容；普通明文原样返回。"""
    if not is_protected(value):
        return value
    if os.name != 'nt':
        raise SecretError('当前系统无法解密该密钥')

    try:
        encrypted = base64.b64decode(value[len(PREFIX):], validate=True)
        return _unprotect_data(encrypted).decode('utf-8')
    except (OSError, ValueError) as exc:
        raise SecretError('密钥解密失败，请重新填写密钥') from exc


def _get_path(config, path):
    current = config
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def _set_path(config, path, value):
    current = config
    for key in path[:-1]:
        if not isinstance(current.get(key), dict):
            current[key] = {}
        current = current[key]
    current[path[-1]] = value


def protect_config(config):
    """返回加密后的配置副本，供写入磁盘使用。"""
    result = copy.deepcopy(config) if isinstance(config, dict) else {}
    for path in SECRET_PATHS:
        value = _get_path(result, path)
        if isinstance(value, str) and value:
            _set_path(result, path, protect(value))
    return result


def unprotect_config(config, unavailable=None):
    """返回解密后的配置副本，供界面展示使用。"""
    result = copy.deepcopy(config) if isinstance(config, dict) else {}
    for path in SECRET_PATHS:
        value = _get_path(result, path)
        if is_protected(value):
            try:
                _set_path(result, path, unprotect(value))
            except SecretError:
                _set_path(result, path, '')
                if unavailable is not None:
                    unavailable.add(path)
    return result
