"""渲染设置与历史窗口截图，仅用于本地检查布局。"""

import ctypes
import sys
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402

from PIL import ImageGrab  # noqa: E402

import ui_windows  # noqa: E402
from history_store import HistoryStore  # noqa: E402


def enable_dpi():
    """开启 DPI 感知，Tk 坐标才和屏幕物理像素一致。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def make_app(root, tmp):
    app = Mock(root=root, current_popup=None, auto_translate={})
    app.load_config.return_value = {}
    app.get_work_area.return_value = (0, 0, 1440, 900)
    app.translation_enabled = False
    app.toggle_translation_hotkey = 'ctrl+alt+d'
    app.toggle_translation = Mock()
    app.show_notification = Mock()
    app.open_history = Mock()
    app.check_updates = Mock()
    app.open_config_file = Mock()
    app.history = HistoryStore(tmp / 'history.json')
    app.history.add('Hello world, this is a sample source text.',
                    '你好，这是一段用于预览的示例译文。')
    return app


def grab(window, path, target=None):
    window.update()
    window.lift()
    window.update()
    window.after(200, window.bell)
    x, y = window.winfo_rootx(), window.winfo_rooty()
    w, h = window.winfo_width(), window.winfo_height()
    image = ImageGrab.grab().crop((x, y, x + w, y + h))
    if target:
        image = image.resize(target)
    image.save(path)
    print('saved', path, image.size)


def main(out_dir):
    enable_dpi()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.withdraw()
    app = make_app(root, out)

    settings = ui_windows.SettingsWindow(app)
    settings._show_page('basic')
    grab(settings.window, out / 'settings-basic.png', (900, 680))
    settings._show_page('service')
    grab(settings.window, out / 'settings-service.png')
    settings.page_scrolls['service'].canvas.yview_moveto(1.0)
    grab(settings.window, out / 'settings-service-fallback.png')
    settings._show_page('hotkeys')
    grab(settings.window, out / 'settings-hotkeys.png')
    settings.close()

    history = ui_windows.HistoryWindow(app)
    grab(history.window, out / 'history.png', (960, 640))
    history.close()

    root.destroy()


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'preview')
