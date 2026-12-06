import keyboard
import json
import logging
import queue
import shutil
import subprocess
import threading
try:
    import pystray
    from PIL import Image
except ImportError:
    pystray = None
    Image = None
try:
    import mouse
except ImportError:
    mouse = None
try:
    import tkinter as tk
    from tkinter import ttk
    TK_IMPORT_ERROR = None
except Exception as exc:  # 打包环境缺 Tcl/Tk 时降级运行
    tk = None
    ttk = None
    TK_IMPORT_ERROR = exc
import pyperclip
from winotify import Notification
import time
import sys
import os
import ctypes
from pathlib import Path

# 将当前脚本所在目录添加到 Python 路径
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from text_filters import is_probably_english_text, normalize_text
from translator import BaiduTranslator, ConfigError, TranslationError
import app_paths
from history_store import HistoryStore
from ui_windows import HistoryWindow, SettingsWindow

DEFAULT_HOTKEYS = {
    'clipboard_translate': 'f9',
    'selection_translate_mouse_button': 'x2',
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

LANG_LABELS = {
    'auto': '自动',
    'zh': '中文',
    'en': 'EN',
    'jp': '日文',
    'kor': '韩文',
    'fra': '法语',
    'de': '德语',
    'spa': '西班牙语',
    'ru': '俄语',
}

# 命名互斥量句柄需要保持引用，进程退出前不能被回收
_SINGLE_INSTANCE_HANDLE = None


def validate_hotkeys(clipboard_hotkey, exit_hotkey, mouse_button):
    """提前校验快捷键，避免保存后热键全部失效。"""
    for name, value in (('剪贴板翻译', clipboard_hotkey), ('退出程序', exit_hotkey)):
        if not value:
            raise ConfigError(f'{name}快捷键不能为空')

        try:
            keyboard.parse_hotkey(value)
        except (ValueError, KeyError) as exc:
            raise ConfigError(f'{name}快捷键格式不正确: {exc}') from exc

    if mouse_button not in ('x', 'x2'):
        raise ConfigError('鼠标侧键只支持 x 或 x2')


class TranslationHotkey:
    def __init__(self):
        """初始化快捷键监听器"""
        try:
            self.translator = BaiduTranslator(str(app_paths.config_path()))
        except ConfigError as e:
            logging.error("配置错误: %s", e)
            self.show_notification("配置错误", str(e))
            raise SystemExit(1) from e

        self.config = self.load_config()
        self.hotkeys = self.load_hotkeys()
        self.auto_translate = self.load_auto_translate_config()
        self.clipboard_hotkey = self.hotkeys.get('clipboard_translate', 'f9')
        self.selection_mouse_button = self.hotkeys.get('selection_translate_mouse_button', 'x2')
        self.exit_hotkey = self.hotkeys.get('exit', 'ctrl+shift+q')

        try:
            validate_hotkeys(self.clipboard_hotkey, self.exit_hotkey, self.selection_mouse_button)
        except ConfigError as e:
            logging.error("快捷键配置错误: %s", e)
            self.show_notification("配置错误", str(e))
            raise SystemExit(1) from e

        self.last_trigger_time = 0
        self.cooldown = 0.5  # 防止重复触发，冷却时间0.5秒
        self.stop_event = threading.Event()
        self.ui_queue = queue.Queue()
        self.root = None
        self.current_popup = None
        self.settings_window = None
        self.history_window = None
        self.last_auto_clipboard_text = ""
        self.ignored_clipboard_texts = []
        self.clipboard_state_lock = threading.Lock()
        self.auto_suspended_until = 0
        self.auto_translation_lock = threading.Lock()
        self.dpi_awareness_enabled = False
        self.tray_icon = None
        self.hotkeys_suspended = False
        self.hotkey_handles = []

        self.history_config = self.load_history_config()
        self.history = HistoryStore(
            app_paths.history_path(),
            enabled=self.history_config.get('enabled', True),
            persist=self.history_config.get('persist', False),
            max_items=self.history_config.get('max_items', 50),
        )

    def load_config(self):
        """加载 config.json。"""
        try:
            with app_paths.config_path().open('r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}

    def load_hotkeys(self):
        """从 config.json 加载快捷键配置。"""
        hotkeys = dict(DEFAULT_HOTKEYS)
        hotkeys.update(self.config.get('hotkeys', {}))
        return hotkeys

    def load_auto_translate_config(self):
        """加载英文剪贴板自动翻译配置。"""
        settings = dict(DEFAULT_AUTO_TRANSLATE)
        settings.update(self.config.get('auto_translate', {}))
        return settings

    def load_history_config(self):
        """加载翻译历史配置。"""
        settings = dict(DEFAULT_HISTORY)
        settings.update(self.config.get('history', {}))
        return settings

    def save_settings(self, updates):
        """把设置窗口的修改合并进 config.json，并立即生效。"""
        config = self.load_config()
        if not isinstance(config, dict):
            config = {}

        for section, values in updates.items():
            current = config.get(section)
            if not isinstance(current, dict):
                current = {}
            current.update(values)
            config[section] = current

        path = app_paths.config_path()
        tmp_path = path.with_suffix('.json.tmp')
        tmp_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp_path.replace(path)

        self.apply_config()
        logging.info("设置已保存并生效")

    def apply_config(self):
        """重新加载配置、翻译器和快捷键，不重启程序。"""
        config = self.load_config()
        if not isinstance(config, dict):
            config = {}

        # 先更新 self.config，下面的 load_* 都从它读取
        self.config = config
        hotkeys = self.load_hotkeys()
        auto_translate = self.load_auto_translate_config()
        history_config = self.load_history_config()

        clipboard_hotkey = hotkeys.get('clipboard_translate', 'f9')
        selection_mouse_button = hotkeys.get('selection_translate_mouse_button', 'x2')
        exit_hotkey = hotkeys.get('exit', 'ctrl+shift+q')
        validate_hotkeys(clipboard_hotkey, exit_hotkey, selection_mouse_button)

        translator = BaiduTranslator(str(app_paths.config_path()))

        self.hotkeys = hotkeys
        self.auto_translate = auto_translate
        self.history_config = history_config
        self.translator = translator
        self.clipboard_hotkey = clipboard_hotkey
        self.selection_mouse_button = selection_mouse_button
        self.exit_hotkey = exit_hotkey

        self.history.configure(
            enabled=history_config.get('enabled', True),
            persist=history_config.get('persist', False),
            max_items=history_config.get('max_items', 50),
        )
        self.register_hotkeys()

    def register_hotkeys(self):
        """重新注册全局快捷键；只移除自己的热键，不影响快捷键录制。"""
        for handle in self.hotkey_handles:
            try:
                keyboard.remove_hotkey(handle)
            except (KeyError, ValueError):
                pass

        if mouse is not None:
            mouse.unhook_all()

        self.hotkey_handles = [
            keyboard.add_hotkey(self.clipboard_hotkey, self.on_clipboard_hotkey),
            keyboard.add_hotkey(self.exit_hotkey, self.on_exit_hotkey),
        ]

        if mouse is None:
            logging.warning("未安装 mouse 库，鼠标侧键功能不可用。请运行 pip install -r requirements.txt")
        else:
            mouse.on_button(
                self.on_selection_button,
                buttons=(self.selection_mouse_button,),
                types=('down',),
            )

    def on_clipboard_hotkey(self):
        """F9 回调；录制快捷键期间不触发。"""
        if self.hotkeys_suspended:
            return
        self.run_in_background(self.translate_clipboard)

    def on_exit_hotkey(self):
        """退出快捷键回调；录制期间不触发。"""
        if self.hotkeys_suspended:
            return
        self.stop()

    def on_selection_button(self):
        """鼠标侧键回调；录制期间不触发。"""
        if self.hotkeys_suspended:
            return
        self.run_in_background(self.translate_selection)

    def run_in_background(self, func, *args):
        """把耗时任务放到后台线程，避免阻塞键盘/鼠标钩子。"""
        def runner():
            try:
                func(*args)
            except Exception as exc:
                self.show_notification("错误", f"后台任务失败: {exc}")

        threading.Thread(target=runner, daemon=True).start()

    def can_trigger(self):
        """检查是否处于冷却时间外。"""
        current_time = time.time()

        if current_time - self.last_trigger_time < self.cooldown:
            return False

        self.last_trigger_time = current_time
        return True

    def translate_text(
        self,
        text,
        empty_message="剪贴板为空",
        from_lang=None,
        to_lang=None,
        copy_result=True,
        show_result_notification=True,
        source_type="剪贴板",
    ):
        """翻译指定文本并把结果写入剪贴板。"""
        if not text.strip():
            self.show_notification("提示", empty_message)
            return ""

        # 只有长文本才提示“翻译中”，避免每次翻译都弹两条通知
        if len(text) > self.translator.max_chunk_chars:
            self.show_notification("翻译中...", f"正在翻译: {text[:50]}...")

        try:
            translated = self.translator.translate(text, from_lang=from_lang, to_lang=to_lang)
        except TranslationError as exc:
            if exc.partial:
                # 长文本中途失败时保留已经翻好的部分，不白跑一趟
                if copy_result:
                    pyperclip.copy(exc.partial)
                    self.remember_ignored_clipboard_text(exc.partial)
                self.show_notification("部分翻译完成", f"{exc}，已保留部分译文")
                return exc.partial

            self.show_notification("翻译失败", str(exc)[:150])
            return ""

        if copy_result:
            # 将翻译结果写入剪贴板
            pyperclip.copy(translated)
            self.remember_ignored_clipboard_text(translated)

        if show_result_notification:
            # 显示翻译结果
            self.show_notification("翻译完成", f"结果: {translated[:100]}")

        self.history.add(text, translated, source_type)
        return translated

    def translate_clipboard(self):
        """翻译剪贴板内容"""
        if not self.can_trigger():
            return

        try:
            # 获取剪贴板内容
            text = pyperclip.paste()
            self.translate_text(text)

        except Exception as e:
            self.show_notification("错误", f"翻译失败: {str(e)}")

    def translate_selection(self):
        """复制当前选中文本并翻译。"""
        if not self.can_trigger():
            return

        try:
            self.suspend_auto_translate(1.5)
            previous_sequence = self.get_clipboard_sequence()
            keyboard.press_and_release('ctrl+c')
            text = self.wait_for_clipboard_text(previous_sequence)
            self.translate_text(text, "未检测到可复制的选中文本", source_type="选中文本")

        except Exception as e:
            self.show_notification("错误", f"复制并翻译失败: {str(e)}")

    def get_clipboard_sequence(self):
        """获取 Windows 剪贴板序号，用来判断 Ctrl+C 是否真的更新了剪贴板。"""
        return ctypes.windll.user32.GetClipboardSequenceNumber()

    def wait_for_clipboard_text(self, previous_sequence, timeout=0.8):
        """等待 Ctrl+C 更新剪贴板，并返回文本内容。"""
        deadline = time.time() + timeout

        while time.time() < deadline:
            if self.get_clipboard_sequence() != previous_sequence:
                return pyperclip.paste()
            time.sleep(0.05)

        return ""

    def remember_ignored_clipboard_text(self, text):
        """记录程序自己写入剪贴板的文本，避免被自动翻译监听再次处理。"""
        text = normalize_text(text)
        if not text:
            return

        with self.clipboard_state_lock:
            self.ignored_clipboard_texts.append(text)
            self.ignored_clipboard_texts = self.ignored_clipboard_texts[-10:]

    def should_ignore_clipboard_text(self, text):
        """判断当前剪贴板文本是否是程序自己写入的内容。"""
        with self.clipboard_state_lock:
            if text in self.ignored_clipboard_texts:
                self.ignored_clipboard_texts.remove(text)
                return True

        return False

    def suspend_auto_translate(self, seconds):
        """短时间暂停自动翻译，用于手动快捷键内部复制流程。"""
        self.auto_suspended_until = max(self.auto_suspended_until, time.time() + seconds)

    def start_auto_clipboard_monitor(self):
        """启动后台剪贴板监听；是否弹窗由配置动态决定。"""
        if tk is None:
            logging.warning("未检测到 tkinter，英文自动弹窗翻译功能不可用。")
            return

        monitor = threading.Thread(target=self.clipboard_monitor_loop, daemon=True)
        monitor.start()

        if self.auto_translate.get('enabled', True):
            logging.info(
                "英文自动弹窗翻译：已开启 (最少 %s 字符 / %s 个英文词)",
                self.auto_translate['min_length'],
                self.auto_translate['min_words'],
            )
        else:
            logging.info("英文自动弹窗翻译：已关闭（可在设置中开启）")

    def clipboard_monitor_loop(self):
        """监听剪贴板变化，并处理新复制的英文文本。"""
        last_sequence = self.get_clipboard_sequence()
        poll_interval = float(self.auto_translate.get('poll_interval', 0.3))

        while not self.stop_event.wait(poll_interval):
            try:
                current_sequence = self.get_clipboard_sequence()
                if current_sequence == last_sequence:
                    continue

                last_sequence = current_sequence
                text = pyperclip.paste()
                self.handle_clipboard_change(text)
            except Exception:
                continue

    def handle_clipboard_change(self, text):
        """处理剪贴板新文本。"""
        if not isinstance(text, str):
            return

        compact = normalize_text(text)
        if not compact:
            return

        if not self.auto_translate.get('enabled', True):
            return

        if time.time() < self.auto_suspended_until:
            return

        if self.should_ignore_clipboard_text(compact):
            return

        if compact == self.last_auto_clipboard_text:
            return

        if not is_probably_english_text(
            text,
            min_length=int(self.auto_translate['min_length']),
            min_words=int(self.auto_translate['min_words']),
            min_letter_ratio=float(self.auto_translate['min_letter_ratio']),
        ):
            return

        self.last_auto_clipboard_text = compact
        worker = threading.Thread(target=self.translate_auto_clipboard_text, args=(text,), daemon=True)
        worker.start()

    def translate_auto_clipboard_text(self, text):
        """自动把英文剪贴板内容翻译成中文并弹窗。"""
        if not self.auto_translation_lock.acquire(blocking=False):
            return

        try:
            try:
                translated = self.translator.translate(
                    text,
                    from_lang=self.auto_translate.get('from_lang', 'en'),
                    to_lang=self.auto_translate.get('to_lang', 'zh'),
                )
            except TranslationError as exc:
                self.show_notification("自动翻译失败", str(exc)[:150])
                return

            self.history.add(text, translated, "自动弹窗")
            self.queue_translation_popup(text, translated)
        finally:
            self.auto_translation_lock.release()

    def setup_ui(self):
        """初始化隐藏的 tkinter 根窗口，用于显示翻译弹窗。"""
        if tk is None:
            logging.warning("tkinter 不可用，设置/历史/弹窗功能将不可用: %s", TK_IMPORT_ERROR)
            return

        self.enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = self._report_tk_exception
        self.root.after(100, self.process_ui_queue)

    def enable_dpi_awareness(self):
        """让 Windows 按原生 DPI 渲染 Tk 窗口，减少高分屏模糊。"""
        if self.dpi_awareness_enabled:
            return

        self.dpi_awareness_enabled = True
        if os.name != 'nt':
            return

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    def process_ui_queue(self):
        """在主线程处理 UI 任务。"""
        should_stop = False

        while True:
            try:
                item = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            action = item[0]
            try:
                if action == 'popup':
                    _, source_text, translated_text = item
                    self.show_translation_popup(source_text, translated_text)
                elif action == 'settings':
                    first_run = bool(item[1]) if len(item) > 1 else False
                    self.open_settings(first_run)
                elif action == 'history':
                    self.open_history()
                elif action == 'stop':
                    should_stop = True
            except Exception:
                logging.exception("处理界面任务失败: %s", action)

        if should_stop:
            self.destroy_ui()
            return

        if self.root is not None and not self.stop_event.is_set():
            self.root.after(100, self.process_ui_queue)

    def _report_tk_exception(self, exc_type, exc_value, exc_tb):
        """Tk 回调异常写入日志，避免无控制台时静默失败。"""
        logging.error("界面回调异常", exc_info=(exc_type, exc_value, exc_tb))

    def queue_translation_popup(self, source_text, translated_text):
        """把弹窗任务交给 UI 主线程。"""
        if self.root is None:
            self.show_notification("英文翻译", translated_text[:100])
            return

        self.ui_queue.put(('popup', source_text, translated_text))

    def queue_ui_action(self, action):
        """从托盘线程安全地把窗口操作交给 UI 主线程。"""
        if self.root is None:
            self.show_notification("提示", "当前环境不支持窗口界面")
            return

        self.ui_queue.put(action)

    def open_settings(self, first_run=False):
        """打开设置窗口；已经打开时聚焦。"""
        if self.root is None:
            return

        try:
            exists = self.settings_window is not None and self.settings_window.window.winfo_exists()
        except tk.TclError:
            exists = False

        if exists:
            self.settings_window.window.lift()
            self.settings_window.window.focus_force()
            return

        self.settings_window = SettingsWindow(self, first_run=first_run)

    def open_history(self):
        """打开翻译历史窗口；已经打开时刷新并聚焦。"""
        if self.root is None:
            return

        try:
            exists = self.history_window is not None and self.history_window.window.winfo_exists()
        except tk.TclError:
            exists = False

        if exists:
            self.history_window.refresh()
            self.history_window.window.lift()
            self.history_window.window.focus_force()
            return

        self.history_window = HistoryWindow(self)

    def draw_rounded_rect(self, canvas, x1, y1, x2, y2, radius, **kwargs):
        """在 Canvas 上绘制圆角矩形。"""
        points = [
            x1 + radius, y1,
            x2 - radius, y1,
            x2, y1,
            x2, y1 + radius,
            x2, y2 - radius,
            x2, y2,
            x2 - radius, y2,
            x1 + radius, y2,
            x1, y2,
            x1, y2 - radius,
            x1, y1 + radius,
            x1, y1,
        ]
        return canvas.create_polygon(points, smooth=True, **kwargs)

    def fade_in_popup(self, popup, target_alpha=1.0, current_alpha=0.0):
        """轻量淡入，让弹窗出现不那么突兀。"""
        if not popup.winfo_exists():
            return

        next_alpha = min(target_alpha, current_alpha + 0.14)
        try:
            popup.attributes('-alpha', next_alpha)
        except tk.TclError:
            return

        if next_alpha < target_alpha:
            popup.after(16, lambda: self.fade_in_popup(popup, target_alpha, next_alpha))

    def language_label(self, code):
        """把语言代码转成弹窗里显示的名字。"""
        return LANG_LABELS.get(code, code.upper())

    def get_work_area(self):
        """返回光标所在显示器的工作区 (left, top, width, height)。"""
        if os.name == 'nt':
            try:
                from ctypes import wintypes

                class RECT(ctypes.Structure):
                    _fields_ = [
                        ('left', ctypes.c_long),
                        ('top', ctypes.c_long),
                        ('right', ctypes.c_long),
                        ('bottom', ctypes.c_long),
                    ]

                class MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ('cbSize', ctypes.c_ulong),
                        ('rcMonitor', RECT),
                        ('rcWork', RECT),
                        ('dwFlags', ctypes.c_ulong),
                    ]

                point = wintypes.POINT()
                user32 = ctypes.windll.user32
                user32.GetCursorPos(ctypes.byref(point))
                monitor = user32.MonitorFromPoint(point, 2)  # MONITOR_DEFAULTTONEAREST
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    rect = info.rcWork
                    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
            except Exception:
                pass

        if self.root is not None:
            return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

        return 0, 0, 1280, 800

    def show_translation_popup(self, source_text, translated_text):
        """显示英文自动翻译结果小窗口。"""
        if self.root is None:
            return

        try:
            if self.current_popup is not None and self.current_popup.winfo_exists():
                self.current_popup.destroy()
        except tk.TclError:
            pass

        popup = tk.Toplevel(self.root)
        self.current_popup = popup
        popup.title("英文翻译")
        popup.overrideredirect(True)
        popup.attributes('-topmost', True)
        popup.resizable(False, False)
        try:
            popup.attributes('-alpha', 0.0)
        except tk.TclError:
            pass

        transparent_color = '#ff00ff'
        popup.configure(bg=transparent_color)
        try:
            popup.wm_attributes('-transparentcolor', transparent_color)
        except tk.TclError:
            transparent_color = '#e5e7eb'
            popup.configure(bg=transparent_color)

        work_left, work_top, work_width, work_height = self.get_work_area()
        try:
            scale = max(1.0, popup.winfo_fpixels('1i') / 96.0)
        except tk.TclError:
            scale = 1.0

        width = max(int(320 * scale), min(int(720 * scale), work_width - 32))
        height = max(int(260 * scale), min(int(520 * scale), work_height - 48))
        margin = int(16 * scale)
        x = max(work_left, work_left + work_width - width - margin)
        y = max(work_top, work_top + work_height - height - margin)
        popup.geometry(f"{width}x{height}+{x}+{y}")

        canvas = tk.Canvas(
            popup,
            width=width,
            height=height,
            bg=transparent_color,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill='both', expand=True)

        self.draw_rounded_rect(
            canvas, 16 * scale, 18 * scale, width - 8 * scale, height - 8 * scale,
            10 * scale, fill='#cbd5e1', outline=''
        )
        self.draw_rounded_rect(
            canvas, 12 * scale, 13 * scale, width - 12 * scale, height - 12 * scale,
            10 * scale, fill='#e2e8f0', outline=''
        )
        self.draw_rounded_rect(
            canvas, 10 * scale, 8 * scale, width - 16 * scale, height - 18 * scale,
            8 * scale, fill='#ffffff', outline='#d9e2ef'
        )

        content = tk.Frame(canvas, bg='#ffffff')
        canvas.create_window(
            22 * scale, 18 * scale, anchor='nw',
            width=width - 60 * scale, height=height - 62 * scale, window=content
        )

        header = tk.Frame(content, bg='#ffffff', height=46 * scale)
        header.pack(fill='x')
        header.pack_propagate(False)

        mark = tk.Canvas(header, width=32 * scale, height=32 * scale, bg='#ffffff', highlightthickness=0, bd=0)
        mark.pack(side='left', pady=(3 * scale, 0))
        self.draw_rounded_rect(
            mark, scale, scale, 31 * scale, 31 * scale, 8 * scale,
            fill='#eef2ff', outline='#c7d2fe'
        )
        mark.create_text(
            16 * scale, 16 * scale, text='译', fill='#3730a3',
            font=('Microsoft YaHei UI', 10, 'bold')
        )

        title_block = tk.Frame(header, bg='#ffffff')
        title_block.pack(side='left', fill='both', expand=True, padx=(9, 0))

        title = tk.Label(
            title_block,
            text="英文自动翻译",
            bg='#ffffff',
            fg='#111827',
            font=('Microsoft YaHei UI', 11, 'bold'),
            anchor='w'
        )
        title.pack(fill='x')

        from_lang = self.auto_translate.get('from_lang', 'en')
        to_lang = self.auto_translate.get('to_lang', 'zh')
        meta = tk.Label(
            title_block,
            text=f"{self.language_label(from_lang)} -> {self.language_label(to_lang)}",
            bg='#ffffff',
            fg='#6b7280',
            font=('Microsoft YaHei UI', 8),
            anchor='w'
        )
        meta.pack(fill='x', pady=(2, 0))

        close_header = tk.Button(
            header,
            text='×',
            command=popup.destroy,
            bg='#ffffff',
            fg='#64748b',
            activebackground='#f1f5f9',
            activeforeground='#111827',
            relief='flat',
            borderwidth=0,
            font=('Segoe UI', 15),
            width=3,
            cursor='hand2'
        )
        close_header.pack(side='right', pady=(2, 0))

        source_preview = source_text[:180] + ('...' if len(source_text) > 180 else '')
        source_card = tk.Frame(content, bg='#f8fafc', highlightbackground='#e2e8f0', highlightthickness=1)
        source_card.pack(fill='x', pady=(6, 10))
        source_card.configure(height=58 * scale)
        source_card.pack_propagate(False)

        source_label = tk.Label(
            source_card,
            text=source_preview,
            bg='#f8fafc',
            fg='#64748b',
            justify='left',
            anchor='w',
            wraplength=max(260 * scale, width - 100 * scale),
            font=('Microsoft YaHei UI', 9),
            padx=10,
            pady=8
        )
        source_label.pack(fill='x')

        result_header = tk.Frame(content, bg='#ffffff')
        result_header.pack(fill='x', pady=(0, 6))

        result_title = tk.Label(
            result_header,
            text="译文",
            bg='#ffffff',
            fg='#111827',
            font=('Microsoft YaHei UI', 9, 'bold'),
            anchor='w'
        )
        result_title.pack(side='left')

        hint = tk.Label(
            result_header,
            text="Esc 关闭",
            bg='#ffffff',
            fg='#94a3b8',
            font=('Microsoft YaHei UI', 8),
            anchor='e'
        )
        hint.pack(side='right')

        button_row = tk.Frame(content, bg='#ffffff')
        button_row.pack(side='bottom', fill='x', pady=(13, 0))

        status_label = tk.Label(
            button_row,
            text=f"原文 {len(source_text)} 字符 | 译文 {len(translated_text)} 字符",
            bg='#ffffff',
            fg='#94a3b8',
            font=('Microsoft YaHei UI', 8)
        )
        status_label.pack(side='left', pady=(7, 0))

        result_card = tk.Frame(content, bg='#dbe4f0')
        result_card.pack(fill='both', expand=True)

        result_box = tk.Text(
            result_card,
            height=14,
            wrap='word',
            relief='flat',
            borderwidth=0,
            bg='#f8fafc',
            fg='#0f172a',
            padx=12,
            pady=10,
            font=('Microsoft YaHei UI', 11),
            spacing1=2,
            spacing2=1,
            spacing3=3,
            insertbackground='#2563eb',
            selectbackground='#bfdbfe'
        )
        result_box.insert('1.0', translated_text)
        result_box.configure(state='disabled')
        result_box.pack(side='left', fill='both', expand=True, padx=(1, 0), pady=1)

        scrollbar = ttk.Scrollbar(result_card, command=result_box.yview)
        scrollbar.pack(side='right', fill='y', pady=1, padx=(0, 1))
        result_box.configure(yscrollcommand=scrollbar.set)

        def copy_translation():
            pyperclip.copy(translated_text)
            self.remember_ignored_clipboard_text(translated_text)
            copy_button.configure(text="已复制", bg='#16a34a', activebackground='#15803d')

        close_button = tk.Button(
            button_row,
            text="关闭",
            command=popup.destroy,
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            activeforeground='#0f172a',
            relief='flat',
            borderwidth=0,
            padx=16,
            pady=8,
            font=('Microsoft YaHei UI', 9),
            cursor='hand2'
        )
        close_button.pack(side='right', padx=(8, 0))

        copy_button = tk.Button(
            button_row,
            text="复制译文",
            command=copy_translation,
            bg='#2563eb',
            fg='#ffffff',
            activebackground='#1d4ed8',
            activeforeground='#ffffff',
            relief='flat',
            borderwidth=0,
            padx=18,
            pady=8,
            font=('Microsoft YaHei UI', 9, 'bold'),
            cursor='hand2'
        )
        copy_button.pack(side='right')

        def start_move(event):
            popup._drag_start_x = event.x_root - popup.winfo_x()
            popup._drag_start_y = event.y_root - popup.winfo_y()

        def move_popup(event):
            popup.geometry(
                f"+{event.x_root - popup._drag_start_x}"
                f"+{event.y_root - popup._drag_start_y}"
            )

        for drag_widget in (header, title_block, title, meta, mark):
            drag_widget.bind('<ButtonPress-1>', start_move)
            drag_widget.bind('<B1-Motion>', move_popup)

        # 弹窗默认不抢焦点，点击之后再接管键盘，Esc 才能生效
        popup.bind('<Button-1>', lambda event: popup.focus_force())
        popup.bind('<Escape>', lambda event: popup.destroy())

        def on_destroy(event):
            if event.widget is popup:
                self.current_popup = None

        popup.bind('<Destroy>', on_destroy)

        popup_seconds = int(self.auto_translate.get('popup_seconds', 0))
        if popup_seconds > 0:
            popup.after(popup_seconds * 1000, lambda: popup.winfo_exists() and popup.destroy())

        self.fade_in_popup(popup)

    def destroy_ui(self):
        """关闭 tkinter UI。"""
        if self.root is None:
            return

        try:
            self.root.quit()
            self.root.destroy()
        except tk.TclError:
            pass

    def open_config_file(self):
        """用系统默认程序打开 config.json。"""
        path = app_paths.config_path()
        try:
            os.startfile(str(path))
        except OSError:
            try:
                subprocess.Popen(['notepad.exe', str(path)])
            except OSError as exc:
                logging.warning("无法打开 config.json: %s", exc)

    def start_tray(self):
        """启动托盘图标；缺少 pystray/Pillow 时静默跳过。"""
        if pystray is None or Image is None:
            logging.info("未安装 pystray/Pillow，托盘图标不可用")
            return

        try:
            image = Image.open(app_paths.icon_path())
            image.load()
        except Exception as exc:
            logging.warning("加载托盘图标失败: %s", exc)
            return

        menu = pystray.Menu(
            pystray.MenuItem(
                '设置',
                lambda icon, item: self.queue_ui_action(('settings', False)),
                default=True,
            ),
            pystray.MenuItem('翻译历史', lambda icon, item: self.queue_ui_action(('history',))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('打开配置文件', lambda icon, item: self.open_config_file()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('退出', lambda icon, item: self.stop()),
        )
        self.tray_icon = pystray.Icon(
            'translation-tool',
            image,
            f'{app_paths.APP_TITLE} - F9 翻译',
            menu,
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()
        logging.info("托盘图标已启动")

    def show_notification(self, title, message):
        """显示Windows通知"""
        try:
            toast = Notification(
                app_id="翻译助手",
                title=title,
                msg=message,
                duration="short"
            )
            toast.show()
        except Exception as e:
            logging.warning("通知显示失败: %s", e)

    def start(self, open_settings=False):
        """启动快捷键监听"""
        self.setup_ui()
        self.start_tray()

        logging.info("翻译助手已启动！")
        logging.info("使用方法：")
        logging.info("1. 复制中文文本 (Ctrl+C)，按 %s 翻译剪贴板", self.clipboard_hotkey.upper())
        logging.info("2. 选中文本，按鼠标上侧键自动复制并翻译")
        logging.info("3. 复制英文文本时自动弹窗翻译")
        logging.info("4. 翻译结果自动复制到剪贴板")
        logging.info("按 %s 退出程序", self.exit_hotkey.upper())

        if app_paths.is_frozen():
            self.show_notification(
                "翻译助手已启动",
                f"F9 翻译剪贴板，{self.exit_hotkey.upper()} 退出",
            )

        # 注册快捷键；回调只负责派发，耗时工作交给后台线程
        self.register_hotkeys()
        self.start_auto_clipboard_monitor()

        if open_settings:
            self.ui_queue.put(('settings', True))

        # 保持程序运行
        if self.root is not None:
            self.root.mainloop()
        else:
            logging.warning("没有可用的窗口界面，设置窗口无法打开")
            self.stop_event.wait()

    def stop(self):
        """停止程序"""
        if self.stop_event.is_set():
            return

        logging.info("翻译助手已退出")
        self.stop_event.set()
        keyboard.unhook_all()
        if mouse is not None:
            mouse.unhook_all()

        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception as exc:
                logging.warning("关闭托盘图标失败: %s", exc)
            self.tray_icon = None

        if self.root is not None:
            self.ui_queue.put(('stop',))


def acquire_single_instance():
    """用命名互斥量保证同一时间只运行一个实例。"""
    global _SINGLE_INSTANCE_HANDLE

    if os.name != 'nt':
        return True

    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

        handle = kernel32.CreateMutexW(None, False, 'Local\\QuickTranslationTool')
        if not handle:
            return True

        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False

        _SINGLE_INSTANCE_HANDLE = handle
        return True
    except Exception:
        # 拿不到互斥量时不阻止程序启动
        return True


def _show_toast(title, message):
    """在还没有主程序实例时也能弹通知。"""
    try:
        Notification(
            app_id="翻译助手",
            title=title,
            msg=message,
            duration="long"
        ).show()
    except Exception:
        pass


def ensure_config():
    """首次运行时从内置示例生成 config.json。"""
    config = app_paths.config_path()
    if config.exists():
        return True

    example = app_paths.example_config_path()
    try:
        shutil.copyfile(example, config)
    except OSError as exc:
        logging.error("生成 config.json 失败: %s", exc)
        _show_toast("配置错误", "未找到 config.json，且无法自动生成。")
        return False

    logging.info("已生成 config.json: %s", config)
    _show_toast("首次使用", "已生成 config.json，请在设置窗口填写 APP ID 和密钥。")
    return True


def config_needs_setup(config):
    """判断配置是否还是模板占位内容。"""
    baidu = config.get('baidu', {}) if isinstance(config, dict) else {}
    app_id = str(baidu.get('app_id', '') or '')
    secret = str(baidu.get('secret_key', '') or '')

    if not app_id or not secret:
        return True

    return app_id.startswith('你的') or secret.startswith('你的')


if __name__ == '__main__':
    app_paths.setup_logging()

    if not acquire_single_instance():
        logging.info("翻译助手已在运行，无需重复启动。")
        _show_toast("翻译助手", "程序已经在运行了")
        sys.exit(0)

    config_existed = app_paths.config_path().exists()
    if not ensure_config():
        sys.exit(0)

    app = TranslationHotkey()
    app.start(open_settings=not config_existed or config_needs_setup(app.config))
