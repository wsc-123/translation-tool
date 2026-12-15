"""事件驱动的 Windows 剪贴板监听。

使用 AddClipboardFormatListener + 隐藏窗口，避免持续轮询。
初始化失败时 ``start()`` 返回 False，调用方可回退到轮询。
"""

import ctypes
import logging
import os
import threading
from ctypes import wintypes

WM_CLIPBOARDUPDATE = 0x031D
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_NCCREATE = 0x0081

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ('style', wintypes.UINT),
        ('lpfnWndProc', WNDPROC),
        ('cbClsExtra', ctypes.c_int),
        ('cbWndExtra', ctypes.c_int),
        ('hInstance', wintypes.HINSTANCE),
        ('hIcon', wintypes.HICON),
        ('hCursor', wintypes.HANDLE),
        ('hbrBackground', wintypes.HBRUSH),
        ('lpszMenuName', wintypes.LPCWSTR),
        ('lpszClassName', wintypes.LPCWSTR),
    ]


class ClipboardEventListener:
    """在独立线程里运行一个隐藏 Win32 窗口接收剪贴板事件。"""

    def __init__(self, callback, logger=None):
        self._callback = callback
        self._logger = logger or logging.getLogger(__name__)
        self._thread = None
        self._ready = threading.Event()
        self._hwnd = None
        self._wndproc = None
        self._started = False

    @property
    def started(self):
        return self._started

    def start(self):
        if os.name != 'nt':
            return False

        self._thread = threading.Thread(
            target=self._run,
            name='clipboard-listener',
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self._started

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            try:
                ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        try:
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            hinstance = kernel32.GetModuleHandleW(None)

            self._wndproc = WNDPROC(self._window_proc)
            class_name = 'QuickTranslationTool.ClipboardListener'

            wc = WNDCLASSW()
            wc.style = 0
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = hinstance
            wc.lpszClassName = class_name

            user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
            user32.RegisterClassW.restype = wintypes.ATOM
            atom = user32.RegisterClassW(ctypes.byref(wc))
            if not atom:
                error = ctypes.get_last_error()
                # 1410 = class already registered（同一进程重复创建时可能发生）
                if error != 1410:
                    raise OSError(error, 'RegisterClassW failed')

            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            self._hwnd = user32.CreateWindowExW(
                0, class_name, 'TranslationToolClipboard', 0,
                0, 0, 0, 0, None, None, hinstance, None,
            )
            if not self._hwnd:
                raise OSError(ctypes.get_last_error(), 'CreateWindowExW failed')

            user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
            user32.AddClipboardFormatListener.restype = wintypes.BOOL
            if not user32.AddClipboardFormatListener(self._hwnd):
                raise OSError(ctypes.get_last_error(), 'AddClipboardFormatListener failed')

            message = wintypes.MSG()
            user32.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
            ]
            user32.GetMessageW.restype = wintypes.BOOL
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.restype = LRESULT
            user32.DefWindowProcW.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            ]
            user32.DefWindowProcW.restype = LRESULT
            user32.DestroyWindow.argtypes = [wintypes.HWND]
            user32.DestroyWindow.restype = wintypes.BOOL

            self._started = True
            self._ready.set()

            while True:
                result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result in (0, -1):
                    break
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        except Exception as exc:
            self._logger.warning("剪贴板事件监听初始化失败，将回退到轮询: %s", exc)
        finally:
            self._started = False
            self._ready.set()
            hwnd = self._hwnd
            if hwnd:
                try:
                    user32.RemoveClipboardFormatListener(hwnd)
                except Exception:
                    pass
                try:
                    user32.DestroyWindow(hwnd)
                except Exception:
                    pass
            self._hwnd = None

    def _window_proc(self, hwnd, message, wparam, lparam):
        wparam = ctypes.c_size_t(wparam).value
        lparam = ctypes.c_ssize_t(lparam).value

        if message == WM_NCCREATE:
            return 1

        if message == WM_CLIPBOARDUPDATE:
            try:
                self._callback()
            except Exception:
                self._logger.exception("处理剪贴板事件失败")
            return 0

        if message == WM_CLOSE:
            ctypes.windll.user32.DestroyWindow(hwnd)
            return 0

        if message == WM_DESTROY:
            ctypes.windll.user32.PostQuitMessage(0)
            return 0

        # 这是一个无交互的隐藏窗口，不需要默认窗口过程。
        return 0
