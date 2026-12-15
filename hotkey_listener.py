import logging
import queue
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import keyboard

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
    TK_IMPORT_ERROR = None
except Exception as exc:  # 打包环境缺 Tcl/Tk 时降级运行
    tk = None
    TK_IMPORT_ERROR = exc
import ctypes
import os
import sys
import time
from pathlib import Path

import pyperclip
from winotify import Notification

# 将当前脚本所在目录添加到 Python 路径
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import app_paths
import config_utils
import hotkey_utils
import ocr
import privacy
import screenshot
import speech
import translation_popup
import update_checker
from auto_translation import AutoTranslationQueue
from clipboard_events import ClipboardEventListener
from history_store import HistoryStore
from text_filters import detect_direction, is_probably_english_text, normalize_text
from translator import ConfigError, TranslationError, create_translator
from ui_windows import HistoryWindow, SettingsWindow

DEFAULT_HOTKEYS = config_utils.DEFAULT_HOTKEYS
DEFAULT_AUTO_TRANSLATE = config_utils.DEFAULT_AUTO_TRANSLATE
DEFAULT_HISTORY = config_utils.DEFAULT_HISTORY
DEFAULT_BEHAVIOR = config_utils.DEFAULT_BEHAVIOR
DEFAULT_UPDATES = config_utils.DEFAULT_UPDATES
DEFAULT_OCR = config_utils.DEFAULT_OCR
DEFAULT_SPEECH = config_utils.DEFAULT_SPEECH

# 命名互斥量句柄需要保持引用，进程退出前不能被回收
_SINGLE_INSTANCE_HANDLE = None


def validate_hotkeys(clipboard_hotkey, exit_hotkey, mouse_button,
                     selection_hotkey=None, toggle_hotkey=None, screenshot_hotkey=None,
                     toggle_translation_hotkey=None):
    """兼容旧调用的转发，实际校验放在 hotkey_utils。"""
    return hotkey_utils.validate_hotkeys(
        clipboard_hotkey, exit_hotkey, mouse_button,
        selection_hotkey=selection_hotkey,
        toggle_hotkey=toggle_hotkey,
        screenshot_hotkey=screenshot_hotkey,
        toggle_translation_hotkey=toggle_translation_hotkey,
    )


class TranslationHotkey:
    def __init__(self):
        """初始化快捷键监听器"""
        self.config = self.load_config()
        self.translator = None
        try:
            self.translator = create_translator(
                str(app_paths.config_path()), config=self.config
            )
        except ConfigError as e:
            # 配置缺失/损坏时不要直接退出：托盘和设置窗口仍可用，用户可以当场修复。
            logging.warning("翻译服务尚未配置: %s", e)

        self.hotkeys = self.load_hotkeys()
        self.auto_translate = self.load_auto_translate_config()
        self.behavior = config_utils.normalize_config(self.config).get('behavior', {})
        self.updates = self.load_updates_config()
        self.ocr_config = self.load_ocr_config()
        self.speech_config = self.load_speech_config()
        self.clipboard_hotkey = self.hotkeys.get('clipboard_translate', 'f9')
        self.selection_hotkey = self.hotkeys.get('selection_translate', 'ctrl+alt+t')
        self.selection_mouse_button = self.hotkeys.get('selection_translate_mouse_button', 'x2')
        self.toggle_translation_hotkey = self.hotkeys.get('toggle_translation', 'ctrl+alt+d')
        self.toggle_auto_hotkey = self.hotkeys.get('toggle_auto_translate', 'ctrl+alt+p')
        self.screenshot_hotkey = self.hotkeys.get('screenshot_translate', 'ctrl+alt+o')
        self.exit_hotkey = self.hotkeys.get('exit', 'ctrl+shift+q')

        # 翻译总开关：暂停时所有翻译触发方式都不响应，直到用户重新开启
        self.translation_enabled = not bool(self.behavior.get('start_paused', True))

        try:
            validate_hotkeys(
                self.clipboard_hotkey,
                self.exit_hotkey,
                self.selection_mouse_button,
                selection_hotkey=self.selection_hotkey,
                toggle_hotkey=self.toggle_auto_hotkey,
                screenshot_hotkey=self.screenshot_hotkey,
                toggle_translation_hotkey=self.toggle_translation_hotkey,
            )
        except ConfigError as e:
            logging.error("快捷键配置错误: %s", e)
            self.show_notification("配置错误", str(e))
            raise SystemExit(1) from e

        self.last_trigger_time = 0
        self.cooldown = 0.5  # 防止重复触发，冷却时间0.5秒
        self.stop_event = threading.Event()
        self.cancel_event = threading.Event()
        self.ui_queue = queue.Queue()
        self.root = None
        self.current_popup = None
        self.settings_window = None
        self.history_window = None
        self.last_auto_clipboard_text = ""
        self.ignored_clipboard_texts = []
        self.clipboard_state_lock = threading.Lock()
        self.auto_suspended_until = 0
        self.auto_jobs = AutoTranslationQueue(self.translate_auto_clipboard_text)
        self.dpi_awareness_enabled = False
        self.tray_icon = None
        self.tray_menu = None
        self.hotkeys_suspended = False
        self.hotkey_handles = []
        self.mouse_hook_attached = False
        self.clipboard_listener = None
        self.screenshot_selector = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='translate')

        self.history_config = self.load_history_config()
        self.history = HistoryStore(
            app_paths.history_path(),
            enabled=self.history_config.get('enabled', True),
            persist=self.history_config.get('persist', False),
            max_items=self.history_config.get('max_items', 50),
        )

    def load_config(self):
        """加载 config.json 并补齐默认值。"""
        try:
            return config_utils.read_config(app_paths.config_path())
        except Exception:
            return config_utils.normalize_config({})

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

    def load_updates_config(self):
        """加载自动更新检查配置。"""
        settings = dict(DEFAULT_UPDATES)
        settings.update(self.config.get('updates', {}))
        return settings

    def load_ocr_config(self):
        """加载截图 OCR 配置。"""
        settings = dict(DEFAULT_OCR)
        settings.update(self.config.get('ocr', {}))
        return settings

    def load_speech_config(self):
        """加载译文朗读配置。"""
        settings = dict(DEFAULT_SPEECH)
        settings.update(self.config.get('speech', {}))
        return settings

    def save_settings(self, updates):
        """把设置窗口的修改合并进 config.json，并立即生效。

        先校验并试注册新热键，全部成功后才写盘；写盘失败会恢复旧热键。
        """
        current = self.load_config()
        candidate = config_utils.normalize_config(
            config_utils.merge_updates(current, updates)
        )

        hotkeys = dict(candidate.get('hotkeys', {}))
        validate_hotkeys(
            hotkeys.get('clipboard_translate', 'f9'),
            hotkeys.get('exit', 'ctrl+shift+q'),
            hotkeys.get('selection_translate_mouse_button', 'x2'),
            selection_hotkey=hotkeys.get('selection_translate', ''),
            toggle_hotkey=hotkeys.get('toggle_auto_translate', ''),
            screenshot_hotkey=hotkeys.get('screenshot_translate', ''),
            toggle_translation_hotkey=hotkeys.get('toggle_translation', ''),
        )

        # 先用候选配置构造翻译器，密钥/服务配置有问题时不会碰旧配置。
        translator = create_translator(
            str(app_paths.config_path()), config=candidate, strict=True
        )

        old_hotkeys = self._current_hotkeys()
        self._register_hotkeys(hotkeys)

        try:
            config_utils.write_config_atomic(app_paths.config_path(), candidate)
        except Exception:
            try:
                self._register_hotkeys(old_hotkeys)
            except Exception:
                logging.exception("恢复旧快捷键失败")
            raise

        auto_translate = dict(DEFAULT_AUTO_TRANSLATE)
        auto_translate.update(candidate.get('auto_translate', {}))
        history_config = dict(DEFAULT_HISTORY)
        history_config.update(candidate.get('history', {}))
        behavior = dict(DEFAULT_BEHAVIOR)
        behavior.update(candidate.get('behavior', {}))
        updates_config = dict(DEFAULT_UPDATES)
        updates_config.update(candidate.get('updates', {}))
        ocr_config = dict(DEFAULT_OCR)
        ocr_config.update(candidate.get('ocr', {}))
        speech_config = dict(DEFAULT_SPEECH)
        speech_config.update(candidate.get('speech', {}))

        self._cancel_auto()
        self.config = candidate
        self.hotkeys = hotkeys
        self.auto_translate = auto_translate
        self.behavior = behavior
        self.history_config = history_config
        self.updates = updates_config
        self.ocr_config = ocr_config
        self.speech_config = speech_config
        self.translator = translator
        self.clipboard_hotkey = hotkeys.get('clipboard_translate', 'f9')
        self.selection_hotkey = hotkeys.get('selection_translate', 'ctrl+alt+t')
        self.selection_mouse_button = hotkeys.get('selection_translate_mouse_button', 'x2')
        self.toggle_translation_hotkey = hotkeys.get('toggle_translation', 'ctrl+alt+d')
        self.toggle_auto_hotkey = hotkeys.get('toggle_auto_translate', 'ctrl+alt+p')
        self.screenshot_hotkey = hotkeys.get('screenshot_translate', 'ctrl+alt+o')
        self.exit_hotkey = hotkeys.get('exit', 'ctrl+shift+q')

        self.history.configure(
            enabled=history_config.get('enabled', True),
            persist=history_config.get('persist', False),
            max_items=history_config.get('max_items', 50),
        )
        if self.tray_icon is not None:
            try:
                self.tray_icon.update_menu()
            except Exception:
                logging.exception("更新托盘菜单失败")
        self.refresh_tray_title()
        logging.info("设置已保存并生效")

    def apply_config(self):
        """重新加载配置、翻译器和快捷键，不重启程序。"""
        config = config_utils.normalize_config(self.load_config())
        self.config = config

        hotkeys = self.load_hotkeys()
        auto_translate = self.load_auto_translate_config()
        history_config = self.load_history_config()
        behavior = dict(DEFAULT_BEHAVIOR)
        behavior.update(config.get('behavior', {}))
        updates_config = dict(DEFAULT_UPDATES)
        updates_config.update(config.get('updates', {}))
        ocr_config = dict(DEFAULT_OCR)
        ocr_config.update(config.get('ocr', {}))
        speech_config = dict(DEFAULT_SPEECH)
        speech_config.update(config.get('speech', {}))

        clipboard_hotkey = hotkeys.get('clipboard_translate', 'f9')
        selection_hotkey = hotkeys.get('selection_translate', 'ctrl+alt+t')
        selection_mouse_button = hotkeys.get('selection_translate_mouse_button', 'x2')
        toggle_translation_hotkey = hotkeys.get('toggle_translation', 'ctrl+alt+d')
        toggle_auto_hotkey = hotkeys.get('toggle_auto_translate', 'ctrl+alt+p')
        screenshot_hotkey = hotkeys.get('screenshot_translate', 'ctrl+alt+o')
        exit_hotkey = hotkeys.get('exit', 'ctrl+shift+q')
        validate_hotkeys(
            clipboard_hotkey,
            exit_hotkey,
            selection_mouse_button,
            selection_hotkey=selection_hotkey,
            toggle_hotkey=toggle_auto_hotkey,
            screenshot_hotkey=screenshot_hotkey,
            toggle_translation_hotkey=toggle_translation_hotkey,
        )

        translator = None
        try:
            translator = create_translator(
                str(app_paths.config_path()), config=config
            )
        except ConfigError as exc:
            logging.warning("翻译服务尚未配置: %s", exc)

        self.hotkeys = hotkeys
        self.auto_translate = auto_translate
        self.behavior = behavior
        self.history_config = history_config
        self.updates = updates_config
        self.ocr_config = ocr_config
        self.speech_config = speech_config
        self.translator = translator
        self.clipboard_hotkey = clipboard_hotkey
        self.selection_hotkey = selection_hotkey
        self.selection_mouse_button = selection_mouse_button
        self.toggle_translation_hotkey = toggle_translation_hotkey
        self.toggle_auto_hotkey = toggle_auto_hotkey
        self.screenshot_hotkey = screenshot_hotkey
        self.exit_hotkey = exit_hotkey

        self.history.configure(
            enabled=history_config.get('enabled', True),
            persist=history_config.get('persist', False),
            max_items=history_config.get('max_items', 50),
        )
        self.register_hotkeys()

    def _current_hotkeys(self):
        return {
            'clipboard_translate': getattr(self, 'clipboard_hotkey', 'f9'),
            'selection_translate': getattr(self, 'selection_hotkey', 'ctrl+alt+t'),
            'selection_translate_mouse_button': getattr(self, 'selection_mouse_button', 'x2'),
            'toggle_translation': getattr(self, 'toggle_translation_hotkey', 'ctrl+alt+d'),
            'toggle_auto_translate': getattr(self, 'toggle_auto_hotkey', 'ctrl+alt+p'),
            'screenshot_translate': getattr(self, 'screenshot_hotkey', 'ctrl+alt+o'),
            'exit': getattr(self, 'exit_hotkey', 'ctrl+shift+q'),
        }

    def _add_hotkeys(self, hotkeys):
        handles = []
        try:
            handles.append(
                keyboard.add_hotkey(
                    hotkeys.get('clipboard_translate', 'f9'),
                    self.on_clipboard_hotkey,
                )
            )

            selection_hotkey = hotkeys.get('selection_translate', '')
            if selection_hotkey:
                handles.append(
                    keyboard.add_hotkey(selection_hotkey, self.on_selection_hotkey)
                )

            toggle_translation = hotkeys.get('toggle_translation', '')
            if toggle_translation:
                handles.append(
                    keyboard.add_hotkey(
                        toggle_translation, self.on_toggle_translation_hotkey
                    )
                )

            toggle_hotkey = hotkeys.get('toggle_auto_translate', '')
            if toggle_hotkey:
                handles.append(
                    keyboard.add_hotkey(toggle_hotkey, self.on_toggle_auto_hotkey)
                )

            screenshot_hotkey = hotkeys.get('screenshot_translate', '')
            if screenshot_hotkey:
                handles.append(
                    keyboard.add_hotkey(
                        screenshot_hotkey, self.on_screenshot_hotkey
                    )
                )

            handles.append(
                keyboard.add_hotkey(
                    hotkeys.get('exit', 'ctrl+shift+q'),
                    self.on_exit_hotkey,
                )
            )

            if mouse is None:
                logging.warning(
                    "未安装 mouse 库，鼠标侧键功能不可用。请运行 pip install -r requirements.txt"
                )
            else:
                mouse.on_button(
                    self.on_selection_button,
                    buttons=(hotkeys.get('selection_translate_mouse_button', 'x2'),),
                    types=('down',),
                )
                self.mouse_hook_attached = True
        except Exception:
            for handle in handles:
                try:
                    keyboard.remove_hotkey(handle)
                except (KeyError, ValueError):
                    pass
            if mouse is not None and self.mouse_hook_attached:
                try:
                    mouse.unhook(self.on_selection_button)
                except Exception:
                    pass
                self.mouse_hook_attached = False
            raise

        return handles

    def _remove_hotkeys(self):
        for handle in self.hotkey_handles:
            try:
                keyboard.remove_hotkey(handle)
            except (KeyError, ValueError):
                pass

        self.hotkey_handles = []
        if mouse is not None and self.mouse_hook_attached:
            try:
                mouse.unhook(self.on_selection_button)
            except Exception:
                pass
            self.mouse_hook_attached = False

    def _register_hotkeys(self, hotkeys):
        """注册一组热键；失败时尽量恢复旧热键。"""
        old_hotkeys = self._current_hotkeys()
        try:
            self._remove_hotkeys()
            self.hotkey_handles = self._add_hotkeys(hotkeys)
        except Exception:
            self._remove_hotkeys()
            try:
                self.hotkey_handles = self._add_hotkeys(old_hotkeys)
            except Exception:
                logging.exception("恢复旧快捷键失败")
            raise

    def register_hotkeys(self):
        """重新注册当前配置的全局快捷键。"""
        self._register_hotkeys(self._current_hotkeys())

    def on_clipboard_hotkey(self):
        """F9 回调；录制快捷键期间不触发。"""
        if self.hotkeys_suspended:
            return
        if not self.translation_enabled:
            self.show_paused_hint()
            return
        self.run_in_background(self.translate_clipboard)

    def on_selection_hotkey(self):
        """键盘选中翻译回调。"""
        if self.hotkeys_suspended:
            return
        if not self.translation_enabled:
            self.show_paused_hint()
            return
        self.run_in_background(self.translate_selection)

    def on_toggle_translation_hotkey(self):
        """翻译总开关回调。"""
        if self.hotkeys_suspended:
            return
        self.toggle_translation()

    def on_toggle_auto_hotkey(self):
        """暂停/恢复自动翻译回调。"""
        if self.hotkeys_suspended:
            return
        self.toggle_auto_translate()

    def on_screenshot_hotkey(self):
        """截图翻译回调；实际选区交给 Tk 主线程执行。"""
        if self.hotkeys_suspended:
            return
        if not self.translation_enabled:
            self.show_paused_hint()
            return
        self.queue_ui_action(('screenshot',))

    def on_exit_hotkey(self):
        """退出快捷键回调；录制期间不触发。"""
        if self.hotkeys_suspended:
            return
        self.stop()

    def on_selection_button(self):
        """鼠标侧键回调；录制期间不触发。"""
        if self.hotkeys_suspended:
            return
        if not self.translation_enabled:
            self.show_paused_hint()
            return
        self.run_in_background(self.translate_selection)

    def show_paused_hint(self):
        """翻译处于暂停状态时提示如何开启。"""
        hotkey = (self.toggle_translation_hotkey or '').upper()
        message = f"按 {hotkey} 或点击托盘图标开启" if hotkey else "点击托盘图标开启"
        self.show_notification("翻译功能已暂停", message)

    def toggle_translation(self):
        """运行时切换翻译总开关（不写配置）。

        暂停时手动、划词、截图与自动翻译全部不响应，仍然保留退出与设置入口。
        """
        self.translation_enabled = not self.translation_enabled
        if not self.translation_enabled:
            self._cancel_auto()
        enabled = self.translation_enabled
        logging.info("翻译功能已%s", "开启" if enabled else "暂停")
        self.show_notification(
            "翻译功能",
            "已开启：快捷键与自动翻译恢复工作" if enabled
            else "已暂停：快捷键与自动翻译暂不响应",
        )
        self.update_tray_menu()
        self.refresh_tray_title()

    def toggle_auto_translate(self):
        """运行时切换自动翻译开关（不写配置）。"""
        self.auto_translate['enabled'] = not bool(self.auto_translate.get('enabled', True))
        enabled = self.auto_translate['enabled']
        if not enabled:
            self._cancel_auto()
        logging.info("英文自动翻译已%s", "开启" if enabled else "暂停")
        self.show_notification(
            "自动翻译",
            "已开启：复制英文将自动翻译" if enabled else "已暂停：不再自动翻译剪贴板英文",
        )
        self.update_tray_menu()

    def tray_title(self):
        """托盘图标标题；暂停时明确标出状态。"""
        hotkey = self.clipboard_hotkey.upper()
        if not self.translation_enabled:
            return f'{app_paths.APP_TITLE} - 已暂停'
        return f'{app_paths.APP_TITLE} - {hotkey} 翻译'

    def refresh_tray_title(self):
        """把托盘标题恢复成当前状态。"""
        if self.tray_icon is None:
            return
        try:
            self.tray_icon.title = self.tray_title()
        except Exception:
            logging.exception("更新托盘标题失败")

    def update_tray_menu(self):
        """刷新托盘菜单的勾选状态。"""
        if self.tray_icon is None:
            return
        try:
            self.tray_icon.update_menu()
        except Exception:
            logging.exception("更新托盘菜单失败")

    def run_in_background(self, func, *args):
        """把耗时任务交给单线程执行器，避免阻塞键盘/鼠标钩子。"""
        self._cancel_auto()

        def runner():
            try:
                func(*args)
            except Exception as exc:
                self.show_notification("错误", f"后台任务失败: {exc}")

        try:
            self.executor.submit(runner)
        except RuntimeError:
            logging.info("程序正在退出，忽略后台任务")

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
        show_popup=False,
        popup_title="翻译结果",
    ):
        """翻译指定文本并把结果写入剪贴板/弹窗。"""
        if not self.translation_enabled:
            return ""

        if not text.strip():
            self.show_notification("提示", empty_message)
            return ""

        if self.translator is None:
            self.show_notification(
                "未配置翻译服务", "请先在设置中填写翻译服务密钥并保存。"
            )
            return ""

        translation_cfg = self.config.get('translation', {})
        if from_lang is None and to_lang is None and translation_cfg.get('auto_direction', True):
            from_lang, to_lang = detect_direction(text)
        else:
            from_lang = from_lang or self.translator.from_lang
            to_lang = to_lang or self.translator.to_lang

        # 只有长文本才提示“翻译中”，避免每次翻译都弹两条通知
        if len(text) > self.translator.max_chunk_chars:
            self.show_notification("翻译中...", f"正在翻译: {text[:50]}...")

        def progress(done, total):
            if total > 1 and self.tray_icon is not None:
                try:
                    self.tray_icon.title = f"{app_paths.APP_TITLE} - 翻译中 {done}/{total}"
                except Exception:
                    pass

        try:
            translated = self.translator.translate(
                text,
                from_lang=from_lang,
                to_lang=to_lang,
                progress=progress,
                cancel_event=self.cancel_event,
            )
        except TranslationError as exc:
            if exc.partial:
                # 长文本中途失败时保留已经翻好的部分，不白跑一趟
                if copy_result:
                    pyperclip.copy(exc.partial)
                    self.remember_ignored_clipboard_text(exc.partial)
                    self.last_auto_clipboard_text = normalize_text(exc.partial)
                if show_popup and self.root is not None:
                    self.queue_translation_popup(
                        text, exc.partial, title="部分翻译",
                        from_lang=from_lang, to_lang=to_lang,
                    )
                else:
                    self.show_notification("部分翻译完成", f"{exc}，已保留部分译文")
                return exc.partial

            self.show_notification("翻译失败", str(exc)[:150])
            return ""
        finally:
            self.refresh_tray_title()

        if copy_result:
            # 将翻译结果写入剪贴板
            pyperclip.copy(translated)
            self.remember_ignored_clipboard_text(translated)
            self.last_auto_clipboard_text = normalize_text(translated)

        if show_popup and self.root is not None:
            self.queue_translation_popup(
                text, translated, title=popup_title,
                from_lang=from_lang, to_lang=to_lang,
            )
        elif show_result_notification:
            # 没有窗口界面时保留通知作为兜底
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
            show_popup = bool(self.config.get('translation', {}).get('show_popup', True))
            self.translate_text(
                text,
                show_popup=show_popup,
                popup_title="翻译结果",
            )

        except Exception as e:
            self.show_notification("错误", f"翻译失败: {str(e)}")

    def translate_selection(self):
        """复制当前选中文本并翻译。"""
        if not self.can_trigger():
            return

        restore = bool(self.behavior.get('restore_clipboard_after_selection', False))
        original = ''
        if restore:
            try:
                original = pyperclip.paste()
            except Exception:
                original = ''

        try:
            self.suspend_auto_translate(1.5)
            previous_sequence = self.get_clipboard_sequence()
            keyboard.press_and_release('ctrl+c')
            text = self.wait_for_clipboard_text(previous_sequence)
            self.translate_text(
                text,
                "未检测到可复制的选中文本",
                source_type="选中文本",
                copy_result=not restore,
                show_popup=True,
                popup_title="选中文本翻译",
            )

        except Exception as e:
            self.show_notification("错误", f"复制并翻译失败: {str(e)}")
        finally:
            if restore and original:
                try:
                    pyperclip.copy(original)
                    self.remember_ignored_clipboard_text(original)
                    self.last_auto_clipboard_text = normalize_text(original)
                    self.show_notification("剪贴板已恢复", "译文见弹窗，可手动复制")
                except Exception:
                    logging.exception("恢复剪贴板失败")

    def start_screenshot_selection(self):
        """在 Tk 主线程打开全屏选区窗口。"""
        if self.root is None:
            self.show_notification("截图翻译", "当前环境不支持截图")
            return
        if self.screenshot_selector is not None:
            return
        if not ocr.is_supported():
            self.show_notification("截图翻译", "当前系统不支持 Windows OCR")
            return

        try:
            if self.current_popup is not None and self.current_popup.winfo_exists():
                self.current_popup.destroy()
        except tk.TclError:
            pass

        self.screenshot_selector = screenshot.ScreenshotSelector(
            self.root,
            on_done=self._on_screenshot_done,
            on_cancel=self._on_screenshot_cancel,
        )

    def _on_screenshot_done(self, image):
        """选区完成：保存临时图片并交给后台 OCR。"""
        self.screenshot_selector = None
        try:
            path = app_paths.temp_dir() / f'screenshot-{time.time_ns()}.png'
            with path.open('xb') as handle:
                image.save(handle, 'PNG')
        except OSError as exc:
            self.show_notification("截图失败", f"无法保存截图: {exc}")
            return

        self.run_in_background(self._ocr_and_translate, path)

    def _on_screenshot_cancel(self, message):
        self.screenshot_selector = None
        if message:
            self.show_notification("截图失败", message)

    def _ocr_and_translate(self, image_path):
        """后台 OCR 并翻译截图内容。"""
        path = Path(image_path)
        try:
            text = ocr.recognize_image(
                path, language=self.ocr_config.get('language', '')
            )
        except ocr.OcrError as exc:
            logging.warning("截图 OCR 失败: %s", exc)
            self.show_notification("截图识别失败", str(exc)[:150])
            return
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

        if not text.strip():
            return

        logging.info("截图 OCR 识别到 %s 个字符", len(text))
        self.suspend_auto_translate(1.5)
        self.translate_text(
            text,
            source_type="截图 OCR",
            show_popup=True,
            popup_title="截图翻译",
        )

    def get_clipboard_sequence(self):
        """获取 Windows 剪贴板序号，用来判断 Ctrl+C 是否真的更新了剪贴板。"""
        return ctypes.windll.user32.GetClipboardSequenceNumber()

    def wait_for_clipboard_text(self, previous_sequence, timeout=0.8):
        """等待 Ctrl+C 更新剪贴板，并返回文本内容。"""
        deadline = time.time() + timeout

        while time.time() < deadline:
            if self.get_clipboard_sequence() != previous_sequence:
                try:
                    return pyperclip.paste()
                except Exception:
                    return ''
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
        """启动后台剪贴板监听；优先使用 Win32 事件，失败时回退轮询。"""
        if tk is None:
            logging.warning("未检测到 tkinter，英文自动弹窗翻译功能不可用。")
            return

        listener = ClipboardEventListener(self._on_clipboard_event)
        if listener.start():
            self.clipboard_listener = listener
            logging.info("剪贴板监听：事件驱动模式")
        else:
            threading.Thread(target=self.clipboard_monitor_loop, daemon=True).start()
            logging.info("剪贴板监听：轮询模式")

        if self.auto_translate.get('enabled', True):
            logging.info(
                "英文自动弹窗翻译：已开启 (最少 %s 字符 / %s 个英文词)",
                self.auto_translate['min_length'],
                self.auto_translate['min_words'],
            )
        else:
            logging.info("英文自动弹窗翻译：已关闭（可在设置中开启）")

    def _on_clipboard_event(self):
        """Win32 剪贴板事件回调。"""
        text = self.read_clipboard_text()
        self.handle_clipboard_change(text)

    @staticmethod
    def read_clipboard_text():
        """读取剪贴板文本；剪贴板被占用时短暂重试。"""
        for _ in range(5):
            try:
                return pyperclip.paste()
            except Exception:
                time.sleep(0.05)
        return ''

    def clipboard_monitor_loop(self):
        """轮询备用方案：监听剪贴板变化并处理新复制的英文文本。"""
        last_sequence = self.get_clipboard_sequence()
        poll_interval = float(self.auto_translate.get('poll_interval', 0.3))

        while not self.stop_event.wait(poll_interval):
            try:
                current_sequence = self.get_clipboard_sequence()
                if current_sequence == last_sequence:
                    continue

                last_sequence = current_sequence
                text = self.read_clipboard_text()
                self.handle_clipboard_change(text)
            except Exception:
                continue

    def _cancel_auto(self):
        self.auto_jobs.cancel()
        self.last_auto_clipboard_text = ''

    def handle_clipboard_change(self, text):
        """处理剪贴板新文本。"""
        if not isinstance(text, str):
            return

        compact = normalize_text(text)
        if not self.translation_enabled:
            return

        if not self.auto_translate.get('enabled', True):
            return

        if self.translator is None:
            return

        if time.time() < self.auto_suspended_until:
            return

        if self.should_ignore_clipboard_text(compact):
            return

        if compact == self.last_auto_clipboard_text:
            return

        self._cancel_auto()
        if not compact:
            return

        if not is_probably_english_text(
            text,
            min_length=int(self.auto_translate['min_length']),
            min_words=int(self.auto_translate['min_words']),
            min_letter_ratio=float(self.auto_translate['min_letter_ratio']),
        ):
            return

        excluded = self.config.get('privacy', {}).get('excluded_processes', [])
        skip, process_name = privacy.should_skip_for_privacy(excluded)
        if skip:
            logging.info("跳过自动翻译：%s 在隐私排除列表中", process_name)
            return

        self.last_auto_clipboard_text = compact
        self.auto_jobs.submit(text)

    def translate_auto_clipboard_text(self, text, cancelled):
        """自动把英文剪贴板内容翻译成中文并弹窗。"""
        translator = self.translator
        settings = self.auto_translate
        if (translator is None or cancelled.is_set() or not settings.get('enabled', True)
                or not self.translation_enabled):
            return
        source = settings.get('from_lang', 'en')
        target = settings.get('to_lang', 'zh')
        try:
            translated = translator.translate(
                text, from_lang=source, to_lang=target, cancel_event=cancelled,
            )
        except TranslationError as exc:
            if not cancelled.is_set():
                self.show_notification("自动翻译失败", str(exc)[:150])
            return

        if cancelled.is_set():
            return
        self.history.add(text, translated, "自动弹窗")
        self.queue_translation_popup(
            text, translated, from_lang=source, to_lang=target, cancelled=cancelled,
        )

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
                    payload = item[1]
                    if payload.get('cancelled') is not None and payload['cancelled'].is_set():
                        continue
                    self.show_translation_popup(
                        payload.get('source', ''),
                        payload.get('translated', ''),
                        popup_title=payload.get('title', '英文自动翻译'),
                        from_lang=payload.get('from_lang'),
                        to_lang=payload.get('to_lang'),
                    )
                elif action == 'settings':
                    first_run = bool(item[1]) if len(item) > 1 else False
                    self.open_settings(first_run)
                elif action == 'history':
                    self.open_history()
                elif action == 'screenshot':
                    if self.translation_enabled:
                        self.start_screenshot_selection()
                    else:
                        self.show_paused_hint()
                elif action == 'alternatives':
                    self.apply_alternatives(item[1])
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

    def queue_translation_popup(self, source_text, translated_text,
                                title='英文自动翻译', from_lang=None, to_lang=None,
                                cancelled=None):
        """把弹窗任务交给 UI 主线程。"""
        if self.root is None:
            self.show_notification(title, translated_text[:100])
            return

        self.ui_queue.put((
            'popup',
            {
                'source': source_text,
                'translated': translated_text,
                'title': title,
                'from_lang': from_lang,
                'to_lang': to_lang,
                'cancelled': cancelled,
            },
        ))

    def queue_ui_action(self, action):
        """从托盘线程安全地把窗口操作交给 UI 主线程。"""
        if self.root is None:
            self.show_notification("提示", "当前环境不支持窗口界面")
            return

        self.ui_queue.put(action)

    def request_alternatives(self, popup, source_text, from_lang, to_lang):
        """为弹窗获取多候选译法，结果回到 Tk 主线程更新界面。"""
        translator = self.translator
        if translator is None or not getattr(translator, 'supports_alternatives', False):
            self.show_notification('更多译法', '当前翻译服务不支持多候选译法')
            self.apply_alternatives({'popup': popup, 'items': []})
            return

        def worker():
            items = []
            try:
                items = translator.translate_alternatives(
                    source_text, from_lang, to_lang, count=3
                )
            except TranslationError as exc:
                self.show_notification('更多译法失败', str(exc)[:150])
            finally:
                self.ui_queue.put((
                    'alternatives',
                    {'popup': popup, 'items': items},
                ))

        self.run_in_background(worker)

    def apply_alternatives(self, payload):
        """把候选译法交给仍存在的弹窗。"""
        popup = payload.get('popup')
        items = payload.get('items') or []

        try:
            exists = popup is not None and popup.winfo_exists()
        except tk.TclError:
            exists = False
        if not exists:
            return

        callback = getattr(popup, '_update_alternatives', None)
        if callable(callback):
            callback(items)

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

    def show_translation_popup(self, source_text, translated_text, **options):
        translation_popup.show_translation_popup(self, source_text, translated_text, **options)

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

    def handle_screenshot_menu(self):
        """托盘截图入口：暂停时给出提示，否则交给 UI 主线程。"""
        if not self.translation_enabled:
            self.show_paused_hint()
            return
        self.queue_ui_action(('screenshot',))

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
            pystray.MenuItem(
                f'截图翻译 ({self.screenshot_hotkey.upper()})'
                if self.screenshot_hotkey else '截图翻译',
                lambda icon, item: self.handle_screenshot_menu(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                '翻译功能',
                lambda icon, item: self.toggle_translation(),
                checked=lambda item: self.translation_enabled,
            ),
            pystray.MenuItem(
                '英文自动翻译',
                lambda icon, item: self.toggle_auto_translate(),
                checked=lambda item: bool(self.auto_translate.get('enabled', True)),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('检查更新', lambda icon, item: self.check_updates()),
            pystray.MenuItem('打开配置文件', lambda icon, item: self.open_config_file()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('退出', lambda icon, item: self.stop()),
        )
        self.tray_menu = menu
        self.tray_icon = pystray.Icon(
            'translation-tool',
            image,
            self.tray_title(),
            menu,
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()
        logging.info("托盘图标已启动")

    def show_notification(self, title, message, launch=None):
        """显示 Windows 通知；launch 可让点击通知打开链接。"""
        try:
            options = {
                'app_id': '翻译助手',
                'title': title,
                'msg': message,
                'duration': 'short',
            }
            if launch:
                options['launch'] = launch
            toast = Notification(**options)
            toast.show()
        except Exception as e:
            logging.warning("通知显示失败: %s", e)

    def check_updates(self, silent=False):
        """后台检查 GitHub 最新 Release，不占用翻译执行器。"""
        def worker():
            try:
                result = update_checker.check_for_update(app_paths.APP_VERSION)
            except update_checker.UpdateCheckError as exc:
                logging.warning("检查更新失败: %s", exc)
                if not silent:
                    self.show_notification("检查更新失败", str(exc)[:150])
                return

            if result['is_newer']:
                logging.info("发现新版本: %s", result['latest'])
                self.show_notification(
                    "发现新版本",
                    f"当前 {app_paths.APP_VERSION}，最新 {result['latest']}。"
                    "点击通知前往下载。",
                    launch=result['url'],
                )
            elif not silent:
                self.show_notification(
                    "检查更新", f"已是最新版本 {app_paths.APP_VERSION}"
                )

        threading.Thread(target=worker, name='update-check', daemon=True).start()

    def start(self, open_settings=False):
        """启动快捷键监听"""
        app_paths.cleanup_temp_files()
        self.setup_ui()
        self.start_tray()

        if self.updates.get('check_on_startup'):
            self.check_updates(silent=True)

        logging.info("翻译助手已启动！")
        if self.translator is None:
            logging.warning("当前没有可用翻译服务，请先在设置中完成配置")
        logging.info("使用方法：")
        if self.translation_enabled:
            logging.info("翻译功能：已开启")
        else:
            logging.info(
                "翻译功能：已暂停（启动默认暂停），按 %s 开启",
                self.toggle_translation_hotkey.upper(),
            )
        logging.info("1. 复制文本，按 %s 翻译剪贴板", self.clipboard_hotkey.upper())
        logging.info("2. 选中文本，按 %s 或鼠标侧键复制并翻译", self.selection_hotkey.upper())
        logging.info("3. 复制英文文本时自动弹窗翻译")
        logging.info("4. 按 %s 框选截图并 OCR 翻译", self.screenshot_hotkey.upper())
        logging.info("5. 翻译结果自动复制到剪贴板")
        logging.info("按 %s 开启或暂停翻译", self.toggle_translation_hotkey.upper())
        logging.info("按 %s 暂停/恢复自动翻译", self.toggle_auto_hotkey.upper())
        logging.info("按 %s 退出程序", self.exit_hotkey.upper())

        if app_paths.is_frozen():
            if self.translation_enabled:
                message = (f"{self.clipboard_hotkey.upper()} 翻译剪贴板，"
                           f"{self.exit_hotkey.upper()} 退出")
            else:
                message = (f"已暂停，按 {self.toggle_translation_hotkey.upper()} "
                           f"开启翻译功能")
            self.show_notification("翻译助手已启动", message)

        # 注册快捷键；回调只负责派发，耗时工作交给后台线程
        try:
            self.register_hotkeys()
        except Exception as exc:
            logging.exception("注册快捷键失败")
            self.show_notification("快捷键注册失败", str(exc)[:150])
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
        self.cancel_event.set()
        self.auto_jobs.shutdown()

        speech.stop()

        if self.clipboard_listener is not None:
            try:
                self.clipboard_listener.stop()
            except Exception:
                logging.exception("关闭剪贴板监听失败")
            self.clipboard_listener = None

        try:
            self._remove_hotkeys()
        except Exception:
            logging.exception("移除快捷键失败")
        keyboard.unhook_all()

        try:
            self.executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception as exc:
                logging.warning("关闭托盘图标失败: %s", exc)
            self.tray_icon = None

        if self.root is not None:
            self.ui_queue.put(('stop',))

        app_paths.cleanup_temp_files(max_age_seconds=0)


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
    _show_toast("首次使用", "已生成 config.json，请在设置窗口填写翻译服务密钥。")
    return True


def config_needs_setup(config):
    """判断配置是否还是模板占位内容。"""
    return config_utils.config_needs_setup(config)


def check_runtime():
    """打包后离线自检，不读取用户配置或注册热键。"""
    if tk is None:
        raise RuntimeError('Tk 不可用') from TK_IMPORT_ERROR
    root = tk.Tk()
    root.withdraw()
    try:
        from ui_kit import icon

        icon(root, 'languages')
        root.iconbitmap(str(app_paths.icon_path()))
        if not config_utils.read_config(app_paths.example_config_path(), strict=True):
            raise RuntimeError('配置模板不可用')
        if not (app_paths.resource_dir() / 'tools' / 'ocr_windows.ps1').is_file():
            raise RuntimeError('缺少 OCR 脚本')
    finally:
        root.destroy()


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        try:
            check_runtime()
        except Exception:
            logging.exception('运行环境自检失败')
            sys.exit(1)
        sys.exit(0)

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
