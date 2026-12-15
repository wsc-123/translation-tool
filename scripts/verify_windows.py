"""验证窗口打开位置与翻译总开关联动，仅用于本地检查。"""

import sys
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402

import ui_windows  # noqa: E402


def main():
    root = tk.Tk()
    root.withdraw()
    app = Mock(root=root, current_popup=None, auto_translate={}, behavior={})
    app.load_config.return_value = {}
    app.get_work_area.return_value = (0, 0, 1440, 900)
    app.show_notification = Mock()
    app.open_history = Mock()
    app.check_updates = Mock()
    app.open_config_file = Mock()
    app.translation_enabled = False
    app.toggle_translation_hotkey = 'ctrl+alt+d'

    def toggle():
        app.translation_enabled = not app.translation_enabled

    app.toggle_translation = toggle
    app.history = Mock()
    app.history.items.return_value = []

    settings = ui_windows.SettingsWindow(app)
    first = (settings.window.winfo_x(), settings.window.winfo_y())
    print('settings first mapping position:', first)
    root.update()
    second = (settings.window.winfo_x(), settings.window.winfo_y())
    print('settings settled position:', second)
    assert first == second, '窗口位置在显示过程中发生移动'
    assert first[0] > 100 and first[1] > 50, '窗口不应出现在左上角'

    print('state before:', settings.state_label['text'])
    settings.state_button.invoke()
    root.update()
    print('state after click:', settings.state_label['text'],
          '| app enabled:', app.translation_enabled)
    assert app.translation_enabled is True
    assert settings.state_label['text'] == '已开启'

    settings.close()
    history = ui_windows.HistoryWindow(app)
    pos = (history.window.winfo_x(), history.window.winfo_y())
    root.update()
    print('history position:', pos)
    assert pos == (history.window.winfo_x(), history.window.winfo_y())
    history.close()
    root.destroy()
    print('ok')


if __name__ == '__main__':
    main()
