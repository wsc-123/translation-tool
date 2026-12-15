"""隐私保护：识别前台程序/剪贴板所属程序，跳过敏感应用。"""

import ctypes
import fnmatch
import os
from ctypes import wintypes

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# 默认排除常见密码管理器和网银客户端；支持 fnmatch 通配符。
DEFAULT_EXCLUDED_PROCESSES = [
    'keepass.exe',
    'keepassxc.exe',
    '1password.exe',
    '1password7.exe',
    'bitwarden.exe',
    'lastpass.exe',
    'dashlane.exe',
    'enpass.exe',
    'keeper.exe',
    'roboform.exe',
    'nordpass.exe',
    'protonpass.exe',
    '*bank*.exe',
]


def _process_name_from_hwnd(hwnd):
    """由窗口句柄取进程可执行文件名（小写）。失败返回空串。"""
    if os.name != 'nt' or not hwnd:
        return ''

    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi

        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ''

        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ''

        try:
            buffer = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buffer))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                path = buffer.value
            else:
                # 老系统回退到 psapi
                psapi.GetModuleBaseNameW.argtypes = [
                    wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD
                ]
                psapi.GetModuleBaseNameW.restype = wintypes.DWORD
                length = psapi.GetModuleBaseNameW(handle, None, buffer, len(buffer))
                path = buffer.value[:length] if length else ''
        finally:
            kernel32.CloseHandle(handle)

        return os.path.basename(path).lower()
    except Exception:
        return ''


def foreground_process_name():
    """当前前台窗口所属进程名。"""
    if os.name != 'nt':
        return ''
    try:
        return _process_name_from_hwnd(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return ''


def clipboard_owner_process_name():
    """当前剪贴板内容所属进程名。"""
    if os.name != 'nt':
        return ''
    try:
        return _process_name_from_hwnd(ctypes.windll.user32.GetClipboardOwner())
    except Exception:
        return ''


def matches_process(name, excluded):
    """判断进程名是否命中排除列表，支持通配符。"""
    if not name:
        return False

    for pattern in excluded or []:
        pattern = str(pattern).strip().lower()
        if not pattern:
            continue
        if fnmatch.fnmatch(name, pattern):
            return True
    return False


def should_skip_for_privacy(excluded):
    """检查前台程序或剪贴板所属程序是否在排除列表中。

    返回 ``(skip, process_name)``，方便日志记录。
    """
    names = []
    for name in (foreground_process_name(), clipboard_owner_process_name()):
        name = str(name or '').lower()
        if name and name not in names:
            names.append(name)

    for name in names:
        if matches_process(name, excluded):
            return True, name

    return False, names[0] if names else ''
