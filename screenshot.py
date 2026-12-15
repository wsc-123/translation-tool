"""全屏框选截图：半透明遮罩 + 拖拽选区 + 裁切。"""

from __future__ import annotations

import ctypes
import tkinter as tk
from typing import Callable

from PIL import Image, ImageGrab

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MIN_SELECTION = 6


class ScreenshotError(RuntimeError):
    """截图失败。"""


def virtual_screen_rect() -> tuple[int, int, int, int]:
    """返回所有显示器组成的虚拟屏幕 (x, y, width, height)。"""
    try:
        user32 = ctypes.windll.user32
        return (
            int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN)),
            int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN)),
            int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)),
            int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)),
        )
    except Exception:
        return 0, 0, 1280, 800


class ScreenshotSelector:
    """覆盖整个虚拟屏幕的选区窗口，完成后通过回调返回裁切图片。"""

    def __init__(
        self,
        root: tk.Misc,
        on_done: Callable[[Image.Image], None],
        on_cancel: Callable[[str], None] | None = None,
    ):
        self.root = root
        self.on_done = on_done
        self.on_cancel = on_cancel
        self._start: tuple[int, int] | None = None
        self._rect_id: int | None = None
        self._size_id: int | None = None
        self._closed = False

        left, top, width, height = virtual_screen_rect()
        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes('-topmost', True)
        self.top.configure(bg='#0b1220', cursor='crosshair')
        try:
            self.top.attributes('-alpha', 0.32)
        except tk.TclError:
            pass
        self.top.geometry(f'{width}x{height}+{left}+{top}')

        self.canvas = tk.Canvas(
            self.top,
            bg='#0b1220',
            highlightthickness=0,
            bd=0,
            cursor='crosshair',
        )
        self.canvas.pack(fill='both', expand=True)

        self.hint = tk.Label(
            self.top,
            text='拖动鼠标框选要翻译的区域    Esc / 右键取消',
            bg='#0b1220',
            fg='#e2e8f0',
            font=('Microsoft YaHei UI', 11, 'bold'),
            padx=18,
            pady=8,
        )
        self.hint.place(relx=0.5, y=24, anchor='n')

        self.canvas.bind('<ButtonPress-1>', self._on_press)
        self.canvas.bind('<B1-Motion>', self._on_drag)
        self.canvas.bind('<ButtonRelease-1>', self._on_release)
        self.canvas.bind('<ButtonPress-3>', lambda event: self.cancel())
        self.top.bind('<Escape>', lambda event: self.cancel())

        self.top.lift()
        self.top.focus_force()

    def _event_point(self, event: tk.Event) -> tuple[int, int]:
        return int(event.x_root), int(event.y_root)

    def _on_press(self, event: tk.Event) -> None:
        self._start = self._event_point(event)
        if self._rect_id is not None:
            self.canvas.delete(self._rect_id)
            self._rect_id = None
        if self._size_id is not None:
            self.canvas.delete(self._size_id)
            self._size_id = None

    def _on_drag(self, event: tk.Event) -> None:
        if self._start is None:
            return

        left, top, width, height = virtual_screen_rect()
        x, y = self._event_point(event)
        x1, x2 = sorted((self._start[0], x))
        y1, y2 = sorted((self._start[1], y))

        # Canvas 坐标是窗口内坐标，需要减去虚拟屏幕原点
        cx1, cy1 = x1 - left, y1 - top
        cx2, cy2 = x2 - left, y2 - top

        if self._rect_id is None:
            self._rect_id = self.canvas.create_rectangle(
                cx1, cy1, cx2, cy2,
                outline='#38bdf8', width=2, fill='#1e293b',
            )
        else:
            self.canvas.coords(self._rect_id, cx1, cy1, cx2, cy2)

        label = f'{x2 - x1} x {y2 - y1}'
        if self._size_id is None:
            self._size_id = self.canvas.create_text(
                cx2, max(cy1 - 12, 12),
                text=label, anchor='e', fill='#f8fafc',
                font=('Microsoft YaHei UI', 9, 'bold'),
            )
        else:
            self.canvas.coords(self._size_id, cx2, max(cy1 - 12, 12))
            self.canvas.itemconfigure(self._size_id, text=label)

    def _on_release(self, event: tk.Event) -> None:
        if self._start is None:
            return

        end = self._event_point(event)
        x1, x2 = sorted((self._start[0], end[0]))
        y1, y2 = sorted((self._start[1], end[1]))
        self._start = None

        if x2 - x1 < MIN_SELECTION or y2 - y1 < MIN_SELECTION:
            self.cancel()
            return

        self._capture((x1, y1, x2, y2))

    def _capture(self, bbox: tuple[int, int, int, int]) -> None:
        try:
            self.top.withdraw()
            self.top.update_idletasks()
        except tk.TclError:
            self._destroy()
            return

        # 等遮罩完全消失后再截屏，避免把半透明层截进去
        self.top.after(120, lambda: self._grab(bbox))

    def _grab(self, bbox: tuple[int, int, int, int]) -> None:
        try:
            image = ImageGrab.grab(bbox=bbox, all_screens=True)
        except Exception as exc:
            self._destroy()
            if self.on_cancel is not None:
                self.on_cancel(f'截图失败: {exc}')
            return

        self._destroy()
        self.on_done(image)

    def cancel(self) -> None:
        if self._closed:
            return
        self._destroy()
        if self.on_cancel is not None:
            self.on_cancel('')

    def _destroy(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.top.destroy()
        except tk.TclError:
            pass
