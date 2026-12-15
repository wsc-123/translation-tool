"""设置窗口、翻译历史窗口与关于页。"""

import logging
import os
import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import keyboard
import pyperclip

import app_paths
import config_utils
import speech
from hotkey_utils import validate_hotkeys
from secret_store import unprotect_config
from translator import ConfigError, TranslationError, create_translator
from ui_kit import (
    ACCENT,
    ACCENT_DARK,
    ACCENT_SOFT,
    BG,
    BORDER,
    CARD,
    DANGER,
    FONT,
    HOVER,
    INK,
    MUTED,
    SUCCESS,
    TEXT,
    button,
    icon,
    label,
    line,
    px,
    reader,
    set_text,
    toggle,
)
from ui_kit import (
    scale as ui_scale,
)

NAV_ICONS = dict(basic='sliders-horizontal', service='cloud', hotkeys='keyboard',
                 auto='clipboard-list', extensions='scan-text', history='clock-3', about='info')

LANG_OPTIONS = [
    ('中文', 'zh'),
    ('英文', 'en'),
    ('日语', 'jp'),
    ('韩语', 'kor'),
    ('法语', 'fra'),
    ('德语', 'de'),
    ('西班牙语', 'spa'),
    ('俄语', 'ru'),
    ('自动', 'auto'),
]

OCR_LANGUAGES = [
    ('自动（跟随系统）', ''),
    ('中文', 'zh'),
    ('英文', 'en'),
    ('日文', 'jp'),
    ('韩文', 'kor'),
]

MOUSE_BUTTONS = ['x2', 'x']

PROVIDER_LABELS = {
    'baidu': '百度翻译',
    'deepl': 'DeepL',
    'openai': 'OpenAI',
    'ollama': 'Ollama（本地）',
    'google': 'Google 翻译',
    'azure': 'Azure 翻译',
    'tencent': '腾讯翻译',
}
LABEL_TO_PROVIDER = {label: key for key, label in PROVIDER_LABELS.items()}

NAV_ITEMS = [
    ('basic', '基础设置'),
    ('service', '翻译服务'),
    ('hotkeys', '快捷键'),
    ('auto', '自动弹窗'),
    ('extensions', '扩展功能'),
    ('history', '历史记录'),
    ('about', '关于'),
]


class ScrollableFrame(tk.Frame):
    """带竖向滚动的容器，inner 用于放页面内容。"""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=CARD, padx=24, pady=18)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')

        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side='left', fill='both', expand=True)

        self.inner.bind('<Configure>', self._on_inner_configure)
        self.canvas.bind('<Configure>', self._on_canvas_configure)
        self.canvas.bind('<MouseWheel>', self._on_wheel)

    def _on_inner_configure(self, event):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        self._scrollbar()

    def _scrollbar(self):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.scrollbar.pack(side='right', fill='y', before=self.canvas)
        else:
            self.scrollbar.pack_forget()
            self.canvas.yview_moveto(0)

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._window, width=event.width)
        self._scrollbar()

    def _on_wheel(self, event):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120), 'units')
        return 'break'

    def bind_wheel_children(self, widget=None):
        """把滚轮事件绑到所有子控件，避免指针在输入框上时无法滚动。"""
        widget = widget or self.inner
        widget.bind('<MouseWheel>', self._on_wheel, add='+')
        for child in widget.winfo_children():
            self.bind_wheel_children(child)


class SettingsWindow:
    def __init__(self, app, first_run=False):
        self.app = app
        self.first_run = first_run
        self.recording = False
        self.recording_var = None
        self.recording_button = None
        self.record_queue = queue.Queue()
        self.test_queue = queue.Queue()

        self.window = tk.Toplevel(app.root)
        self.window.title('翻译助手 - 设置')
        self.window.configure(bg=BG)
        self.window.resizable(True, True)
        self.window.minsize(760, 540)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        try:
            self.window.iconbitmap(str(app_paths.icon_path()))
        except tk.TclError:
            pass
        # 先隐藏再布局，避免窗口在定位前于屏幕左上角闪一下
        self.window.withdraw()

        self.code_by_label = dict(LANG_OPTIONS)
        self.label_by_code = {code: label for label, code in LANG_OPTIONS}
        self.ocr_code_by_label = dict(OCR_LANGUAGES)
        self.ocr_label_by_code = {code: label for label, code in OCR_LANGUAGES}

        self.page_frames = {}
        self.page_scrolls = {}
        self.nav_buttons = {}

        self._build()
        self._show_page('service' if first_run else 'basic')
        self._fit_window()
        self.window.after(120, self._poll)

    def _fit_window(self):
        """按内容和当前 DPI 调整窗口，并限制在工作区内。"""
        self.window.update_idletasks()
        left, top, work_width, work_height = self.app.get_work_area()
        scale = ui_scale(self.window)
        width = min(int(900 * scale), max(1, work_width - 40))
        height = min(int(680 * scale), max(1, work_height - 40))
        self.window.minsize(min(width, int(760 * scale)), min(height, 540))
        x = left + max(0, (work_width - width) // 2)
        y = top + max(0, (work_height - height) // 2)
        # 先摆好位置再显示，窗口不会先在左上角出现
        self.window.geometry(f'{width}x{height}+{x}+{y}')
        self.window.deiconify()
        self.window.lift()

    def _display_lang(self, code):
        code = str(code or '')
        if code in self.label_by_code:
            return self.label_by_code[code]

        self.code_by_label[code] = code
        return code

    def _display_ocr_lang(self, code):
        code = str(code or '')
        if code in self.ocr_label_by_code:
            return self.ocr_label_by_code[code]

        self.ocr_code_by_label[code] = code
        return code

    def _build(self):
        config = config_utils.normalize_config(self.app.load_config())
        self.unavailable_secrets = set()
        display = unprotect_config(config, self.unavailable_secrets)
        self.config = config

        providers = display.get('providers', {})
        baidu = providers.get('baidu', {})
        deepl = providers.get('deepl', {})
        openai = providers.get('openai', {})
        ollama = providers.get('ollama', {})
        google = providers.get('google', {})
        azure = providers.get('azure', {})
        tencent = providers.get('tencent', {})
        translation = config.get('translation', {})
        hotkeys = config.get('hotkeys', {})
        auto = config.get('auto_translate', {})
        history = config.get('history', {})
        privacy = config.get('privacy', {})
        behavior = config.get('behavior', {})
        updates = config.get('updates', {})
        ocr_config = config.get('ocr', {})
        speech_config = config.get('speech', {})

        self.provider_var = tk.StringVar(
            value=PROVIDER_LABELS.get(translation.get('provider', 'baidu'), '百度翻译')
        )
        fallback = translation.get('fallback') or []
        self.fallback_vars = {
            key: tk.BooleanVar(value=key in fallback)
            for key in PROVIDER_LABELS
        }

        self.baidu_app_id_var = tk.StringVar(value=str(baidu.get('app_id', '')))
        self.baidu_secret_var = tk.StringVar(value=str(baidu.get('secret_key', '')))
        self.deepl_key_var = tk.StringVar(value=str(deepl.get('api_key', '')))
        self.deepl_endpoint_var = tk.StringVar(value=str(deepl.get('endpoint', '')))
        self.openai_key_var = tk.StringVar(value=str(openai.get('api_key', '')))
        self.openai_base_url_var = tk.StringVar(value=str(openai.get('base_url', '')))
        self.openai_model_var = tk.StringVar(value=str(openai.get('model', '')))
        self.ollama_base_url_var = tk.StringVar(value=str(ollama.get('base_url', '')))
        self.ollama_model_var = tk.StringVar(value=str(ollama.get('model', '')))
        self.google_key_var = tk.StringVar(value=str(google.get('api_key', '')))
        self.google_endpoint_var = tk.StringVar(value=str(google.get('endpoint', '')))
        self.azure_key_var = tk.StringVar(value=str(azure.get('api_key', '')))
        self.azure_region_var = tk.StringVar(value=str(azure.get('region', '')))
        self.azure_endpoint_var = tk.StringVar(value=str(azure.get('endpoint', '')))
        self.tencent_id_var = tk.StringVar(value=str(tencent.get('secret_id', '')))
        self.tencent_key_var = tk.StringVar(value=str(tencent.get('secret_key', '')))
        self.tencent_region_var = tk.StringVar(value=str(tencent.get('region', 'ap-guangzhou')))

        self.from_var = tk.StringVar(value=self._display_lang(translation.get('from_lang', 'zh')))
        self.to_var = tk.StringVar(value=self._display_lang(translation.get('to_lang', 'en')))
        self.auto_direction_var = tk.BooleanVar(
            value=bool(translation.get('auto_direction', True))
        )
        self.show_popup_var = tk.BooleanVar(
            value=bool(translation.get('show_popup', True))
        )
        self.restore_clipboard_var = tk.BooleanVar(
            value=bool(behavior.get('restore_clipboard_after_selection', False))
        )
        self.update_check_var = tk.BooleanVar(
            value=bool(updates.get('check_on_startup', False))
        )

        self.clipboard_hotkey_var = tk.StringVar(value=str(hotkeys.get('clipboard_translate', 'f9')))
        self.selection_hotkey_var = tk.StringVar(
            value=str(hotkeys.get('selection_translate', 'ctrl+alt+t'))
        )
        self.toggle_auto_hotkey_var = tk.StringVar(
            value=str(hotkeys.get('toggle_auto_translate', 'ctrl+alt+p'))
        )
        self.toggle_translation_hotkey_var = tk.StringVar(
            value=str(hotkeys.get('toggle_translation', 'ctrl+alt+d'))
        )
        self.screenshot_hotkey_var = tk.StringVar(
            value=str(hotkeys.get('screenshot_translate', 'ctrl+alt+o'))
        )
        self.exit_hotkey_var = tk.StringVar(value=str(hotkeys.get('exit', 'ctrl+shift+q')))
        self.mouse_button_var = tk.StringVar(
            value=str(hotkeys.get('selection_translate_mouse_button', 'x2'))
        )

        self.auto_enabled_var = tk.BooleanVar(value=bool(auto.get('enabled', True)))
        self.start_paused_var = tk.BooleanVar(
            value=bool(behavior.get('start_paused', True))
        )
        self.auto_from_var = tk.StringVar(value=self._display_lang(auto.get('from_lang', 'en')))
        self.auto_to_var = tk.StringVar(value=self._display_lang(auto.get('to_lang', 'zh')))
        self.min_length_var = tk.StringVar(value=str(auto.get('min_length', 10)))
        self.min_words_var = tk.StringVar(value=str(auto.get('min_words', 2)))
        self.popup_seconds_var = tk.StringVar(value=str(auto.get('popup_seconds', 0)))
        self.excluded_var = tk.StringVar(
            value=', '.join(privacy.get('excluded_processes', []))
        )

        self.history_enabled_var = tk.BooleanVar(value=bool(history.get('enabled', True)))
        self.history_persist_var = tk.BooleanVar(value=bool(history.get('persist', False)))
        self.max_items_var = tk.StringVar(value=str(history.get('max_items', 50)))

        self.ocr_language_var = tk.StringVar(
            value=self._display_ocr_lang(ocr_config.get('language', ''))
        )
        self.speech_rate_var = tk.StringVar(value=str(speech_config.get('rate', 0)))
        self.speech_volume_var = tk.StringVar(value=str(speech_config.get('volume', 100)))

        self._layout()

    def _layout(self):
        self.status_var = tk.StringVar(value='部分密钥无法解密，留空将保留原密文'
                                       if self.unavailable_secrets else '')
        style = ttk.Style(self.window)
        style.theme_use('clam')
        style.configure('Field.TSpinbox', padding=6, bordercolor=BORDER, arrowsize=16)
        style.configure('Field.TCombobox', arrowsize=15, padding=7, bordercolor=BORDER,
                        arrowcolor=INK, lightcolor=CARD, darkcolor=CARD)
        style.map('Field.TCombobox', fieldbackground=[('readonly', CARD)],
                  background=[('readonly', BG)], selectbackground=[('readonly', CARD)],
                  selectforeground=[('readonly', TEXT)])
        self.window.config(bg=CARD)
        rail = tk.Frame(self.window, bg=BG, width=px(self.window, 194))
        rail.pack(side='left', fill='y')
        rail.pack_propagate(False)
        line(self.window, vertical=True)
        brand = label(rail, ' 翻译助手', TEXT, 14, True,
                      image=icon(rail, 'languages', ACCENT, 28), compound='left')
        brand.pack(fill='x', padx=20, pady=(25, 26))
        for name, title in NAV_ITEMS:
            tab = button(rail, title, lambda key=name: self._show_page(key),
                         NAV_ICONS[name], kind='flat', size=18)
            tab.config(anchor='w', pady=px(tab, 11))
            tab.pack(fill='x', padx=12, pady=2)
            tab.unbind('<Enter>')
            tab.unbind('<Leave>')
            tab.bind('<Enter>', lambda e, k=name: self._paint_tab(k, True))
            tab.bind('<Leave>', lambda e, k=name: self._paint_tab(k))
            self.nav_buttons[name] = tab
        footer = tk.Frame(rail, bg=BG, padx=22, pady=20)
        footer.pack(fill='x', side='bottom')
        label(footer, '主服务', MUTED, 9).pack(fill='x')
        label(footer, textvariable=self.provider_var, bold=True).pack(fill='x', pady=(4, 0))

        panel = tk.Frame(self.window, bg=CARD)
        panel.pack(fill='both', expand=True)
        actions = tk.Frame(panel, bg=CARD, padx=24, pady=14)
        actions.pack(side='bottom', fill='x')
        tk.Frame(panel, bg=BORDER, height=1).pack(side='bottom', fill='x')
        button(actions, '保存并生效', self.save, 'save', kind='accent').pack(side='right')
        button(actions, '取消', self.close, kind='flat').pack(side='right', padx=12)
        label(actions, textvariable=self.status_var, color=MUTED, size=9).pack(
            side='left', fill='x', expand=True)
        header = tk.Frame(panel, bg=CARD, padx=28, pady=18)
        header.pack(fill='x')
        self.heading = label(header, size=16, bold=True)
        self.heading.pack(side='left')
        button(header, '翻译历史', self.app.open_history, 'history').pack(side='right')
        line(panel)
        self.content = tk.Frame(panel, bg=CARD)
        self.content.pack(fill='both', expand=True)

        for name, _ in NAV_ITEMS:
            page = ScrollableFrame(self.content, bg=CARD)
            self.page_frames[name] = page
            self.page_scrolls[name] = page
            getattr(self, '_page_' + name)(page.inner)
            page.bind_wheel_children()
        self.window.bind('<Control-s>', lambda _: self.save() if not self.recording else None)
        self.window.bind('<Escape>', lambda _: self.close() if not self.recording else None)

    def _paint_tab(self, name, hovered=False):
        tab = self.nav_buttons[name]
        selected = self.active_page == name
        color = ACCENT_DARK if selected else INK
        tab.config(bg=ACCENT_SOFT if selected else HOVER if hovered else BG, fg=color,
                   font=(FONT, 10, 'bold' if selected else 'normal'),
                   image=icon(tab, NAV_ICONS[name], color, 18))

    def _show_page(self, name):
        self.active_page = name
        self.heading.config(text=dict(NAV_ITEMS)[name])
        for key, page in self.page_frames.items():
            self._paint_tab(key)
            if key == name:
                page.pack(fill='both', expand=True)
            else:
                page.pack_forget()

    def _section(self, parent, title):
        if parent.winfo_children():
            tk.Frame(parent, bg=BORDER, height=1).pack(fill='x', pady=15)
        label(parent, title, ACCENT, 10, True).pack(fill='x', pady=(4, 6))

    def _row(self, parent, name):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill='x', pady=8)
        label(row, name, INK).pack(side='left', padx=(0, 16), pady=4)
        return row

    def _switch(self, parent, title, variable):
        row = self._row(parent, title)
        control = toggle(row, variable)
        control.pack(side='right')
        row.winfo_children()[0].bind('<Button-1>', lambda _: control.invoke())
        return control

    def _choice(self, parent, var, choices, width=14):
        return ttk.Combobox(parent, textvariable=var, values=list(choices), width=width,
                            state='readonly', font=(FONT, 10), style='Field.TCombobox')

    def _number(self, parent, title, variable, lo, hi):
        row = self._row(parent, title)
        ttk.Spinbox(row, from_=lo, to=hi, width=8, textvariable=variable, justify='center',
                    font=(FONT, 10), style='Field.TSpinbox').pack(side='right')

    def _field(self, parent, text, var, secret=False):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill='x', pady=6)
        label(row, text, INK, width=16).pack(side='left')
        edge = tk.Frame(row, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        edge.pack(side='left', fill='x', expand=True)
        entry = tk.Entry(edge, textvariable=var, bg=CARD, fg=TEXT, font=(FONT, 10),
                         relief='flat', highlightthickness=0, insertbackground=ACCENT,
                         width=6, show='•' if secret else '')
        entry.bind('<FocusIn>', lambda _: edge.config(highlightbackground=ACCENT))
        entry.bind('<FocusOut>', lambda _: edge.config(highlightbackground=BORDER))
        if secret:
            def reveal():
                visible = bool(entry['show'])
                entry.config(show='' if visible else '•')
                eye.config(image=icon(eye, 'eye-off' if visible else 'eye', INK, 16))
            eye = button(edge, '', reveal, 'eye', kind='flat', hint='显示或隐藏密钥')
            eye.pack(side='right')
        entry.pack(side='left', fill='x', expand=True, padx=10, ipady=7)
        return entry

    def _language_pair(self, parent, source, target):
        row = self._row(parent, '翻译方向')
        dest = self._choice(row, target, [k for k, v in self.code_by_label.items()
                                           if v != 'auto'], 10)
        dest.pack(side='right')

        def swap():
            a, b = source.get(), target.get()
            if self.code_by_label.get(a) != 'auto':
                source.set(b)
                target.set(a)

        flip = button(row, '', swap, 'arrow-left-right', kind='flat', hint='交换语言')
        flip.pack(side='right', padx=6)
        src = self._choice(row, source, self.code_by_label, 10)
        src.pack(side='right')
        direction = label(row, '中文 → 英文    其他语言 → 中文', MUTED)

        def update(*_):
            locked = source is self.from_var and self.auto_direction_var.get()
            if locked:
                for field in (src, flip, dest):
                    field.pack_forget()
                direction.pack(side='right')
            else:
                direction.pack_forget()
                dest.pack(side='right')
                flip.pack(side='right', padx=6)
                src.pack(side='right')
            disabled = locked or self.code_by_label.get(source.get()) == 'auto'
            flip.config(state='disabled' if disabled else 'normal')

        self.auto_direction_var.trace_add('write', update)
        source.trace_add('write', update)
        update()

    def _page_basic(self, parent):
        self._section(parent, '翻译功能')
        row = self._row(parent, '当前状态')
        self.state_button = button(row, '开启翻译', self._toggle_translation, 'play',
                                   kind='tint', size=15)
        self.state_button.pack(side='right')
        self.state_label = label(row, '', MUTED)
        self.state_label.pack(side='right', padx=(0, 10))
        self._switch(parent, '启动时先暂停翻译', self.start_paused_var)
        self.hint_label = label(parent, '', MUTED, 9, justify='left')
        self.hint_label.pack(fill='x', pady=(2, 10))
        self._section(parent, '语言')
        self._switch(parent, '智能判断中英文方向', self.auto_direction_var)
        self._language_pair(parent, self.from_var, self.to_var)
        self._section(parent, '剪贴板')
        self._switch(parent, '剪贴板翻译后显示弹窗', self.show_popup_var)
        self._switch(parent, '选中翻译后恢复原剪贴板', self.restore_clipboard_var)
        self._switch(parent, '复制英文时自动翻译', self.auto_enabled_var)
        self._section(parent, '更新')
        self._switch(parent, '启动时检查新版本', self.update_check_var)
        self.start_paused_var.trace_add('write', lambda *_: self._refresh_state_labels())
        self._refresh_state_labels()

    def _toggle_translation(self):
        """在设置窗口里切换翻译总开关。"""
        self.app.toggle_translation()
        self._refresh_state_labels()

    def _refresh_state_labels(self):
        """同步显示当前翻译功能状态与快捷键提示。"""
        enabled = bool(getattr(self.app, 'translation_enabled', True))
        hotkey = str(getattr(self.app, 'toggle_translation_hotkey', '') or '').upper()
        if enabled:
            self.state_label.config(text='已开启', fg=SUCCESS)
            self.state_button.config(text='暂停翻译',
                                     image=icon(self.state_button, 'square', ACCENT_DARK, 16))
        else:
            self.state_label.config(text='已暂停', fg=DANGER)
            self.state_button.config(text='开启翻译',
                                     image=icon(self.state_button, 'play', ACCENT_DARK, 16))

        tip = f'快捷键 {hotkey} 随时开启或暂停。' if hotkey else ''
        note = '当前设置在下次启动时生效：启动后先暂停，需手动恢复。' \
            if self.start_paused_var.get() else '当前设置在下次启动时生效：启动后可直接使用翻译。'
        self.hint_label.config(text=f'{tip}\n{note}' if tip else note)

    def _page_service(self, parent):
        self._section(parent, '主服务')
        row = self._row(parent, '翻译引擎')
        self.provider_combo = self._choice(row, self.provider_var, PROVIDER_LABELS.values(), 20)
        self.provider_combo.pack(side='right')
        self.provider_combo.bind('<<ComboboxSelected>>', self._on_provider_change)
        self.edit_var = tk.StringVar(value=self.provider_var.get())
        self._section(parent, '服务配置')
        header = self._row(parent, '正在编辑')
        self.edit_combo = self._choice(header, self.edit_var, PROVIDER_LABELS.values(), 20)
        self.edit_combo.pack(side='right')
        self.edit_combo.bind('<<ComboboxSelected>>', self._edit_provider)
        self.provider_container = tk.Frame(parent, bg=CARD)
        self.provider_container.pack(fill='x')
        self.provider_frames = {}
        self._build_provider_frames()
        test = tk.Frame(parent, bg=CARD)
        test.pack(fill='x', pady=(8, 0))
        self.test_button = button(test, '测试翻译', self.test_translation, 'plug-zap', kind='tint')
        self.test_button.pack(side='right')
        self.test_status = label(test, color=MUTED, size=9)
        self.test_status.pack(side='left', fill='x', expand=True, padx=(0, 8))
        self._section(parent, '备用服务')
        self.fallback_container = tk.Frame(parent, bg=CARD)
        self.fallback_container.pack(fill='x')
        self.fallback_checks = {}
        self.fallback_status = {}
        self.fallback_buttons = {}
        self.fallback_rows = {}
        for key, title in PROVIDER_LABELS.items():
            row = tk.Frame(self.fallback_container, bg=CARD)
            check = tk.Checkbutton(
                row, text=title, variable=self.fallback_vars[key],
                font=(FONT, 10), fg=INK, bg=CARD, activebackground=CARD, anchor='w',
                selectcolor=CARD, cursor='hand2', bd=0, width=14, padx=0,
                command=self._on_fallback_toggle)
            check.pack(side='left')
            status = label(row, '', MUTED, 9)
            status.pack(side='left', padx=(6, 8))
            configure = button(row, '配置', lambda k=key: self._edit_fallback(k),
                               'settings-2', kind='flat', size=14)
            configure.pack(side='right')
            self.fallback_checks[key] = check
            self.fallback_status[key] = status
            self.fallback_buttons[key] = configure
            self.fallback_rows[key] = row
        self._on_provider_change()
        label(parent, '勾选备用服务后，主服务失败时原文会发送给它们；'
                      '点「配置」填写对应服务的密钥。', MUTED, 9,
              wraplength=430, justify='left').pack(fill='x', pady=10)

    def _on_fallback_toggle(self):
        """勾选备用服务后刷新配置状态提示。"""
        self._refresh_fallback_status()

    def _edit_fallback(self, key):
        """跳到指定备用服务的配置表单。"""
        self.fallback_vars[key].set(True)
        self.edit_var.set(PROVIDER_LABELS[key])
        self._edit_provider()
        self._refresh_fallback_status()

    def _refresh_fallback_status(self):
        """显示每个备用服务是否已填好必填项。"""
        base = config_utils.normalize_config({'providers': self._provider_values()})
        current = self._current_provider()
        for key, status in self.fallback_status.items():
            if key == current:
                status.config(text='主服务', fg=MUTED)
            elif config_utils.provider_configured(base, key):
                status.config(text='已配置', fg=SUCCESS)
            elif self.fallback_vars[key].get():
                status.config(text='缺少密钥', fg=DANGER)
            else:
                status.config(text='未配置', fg=MUTED)

    def _build_provider_frames(self):
        specs = {
            'baidu': [
                ('APP ID', self.baidu_app_id_var, False),
                ('密钥', self.baidu_secret_var, True),
            ],
            'deepl': [
                ('API Key', self.deepl_key_var, True),
                ('API 地址', self.deepl_endpoint_var, False),
            ],
            'openai': [
                ('API Key', self.openai_key_var, True),
                ('Base URL', self.openai_base_url_var, False),
                ('模型', self.openai_model_var, False),
            ],
            'ollama': [
                ('Base URL', self.ollama_base_url_var, False),
                ('模型', self.ollama_model_var, False),
            ],
            'google': [
                ('API Key', self.google_key_var, True),
                ('API 地址', self.google_endpoint_var, False),
            ],
            'azure': [
                ('API Key', self.azure_key_var, True),
                ('区域', self.azure_region_var, False),
                ('API 地址', self.azure_endpoint_var, False),
            ],
            'tencent': [
                ('SecretId', self.tencent_id_var, False),
                ('SecretKey', self.tencent_key_var, True),
                ('区域', self.tencent_region_var, False),
            ],
        }

        for key, fields in specs.items():
            frame = tk.Frame(self.provider_container, bg=CARD)
            for name, var, secret in fields:
                self._field(frame, name, var, secret)
                var.trace_add('write', self._reset_test)
            self.provider_frames[key] = frame

    def _current_provider(self):
        return LABEL_TO_PROVIDER[self.provider_var.get()]

    def _reset_test(self, *_):
        self.test_status.config(text='')
        self.test_revision = getattr(self, 'test_revision', 0) + 1
        if getattr(self, 'fallback_status', None):
            self._refresh_fallback_status()

    def _on_provider_change(self, event=None):
        current = self._current_provider()
        self.edit_var.set(self.provider_var.get())
        self._edit_provider()
        for key, row in self.fallback_rows.items():
            row.pack_forget()
            if key != current:
                row.pack(fill='x', pady=1)
        self._refresh_fallback_status()

    def _edit_provider(self, event=None):
        self._reset_test()
        for name, frame in self.provider_frames.items():
            if name == LABEL_TO_PROVIDER[self.edit_var.get()]:
                frame.pack(fill='x')
            else:
                frame.pack_forget()
        if getattr(self, 'fallback_status', None):
            self._refresh_fallback_status()

    def _page_hotkeys(self, parent):
        self._section(parent, '键盘')
        for name, var in [
            ('剪贴板翻译', self.clipboard_hotkey_var),
            ('选中翻译', self.selection_hotkey_var),
            ('截图翻译', self.screenshot_hotkey_var),
            ('开启或暂停翻译', self.toggle_translation_hotkey_var),
            ('暂停或恢复自动翻译', self.toggle_auto_hotkey_var),
            ('退出程序', self.exit_hotkey_var),
        ]:
            row = tk.Frame(parent, bg=CARD)
            row.pack(fill='x')
            record = button(row, '录制', None, 'keyboard')
            record.config(command=lambda v=var, b=record: self.start_record(v, b))
            record.pack(side='right', padx=(12, 0))
            self._field(row, name, var)
        self._section(parent, '鼠标')
        self._choice(self._row(parent, '选中翻译侧键'), self.mouse_button_var,
                     MOUSE_BUTTONS).pack(side='right')

    def _page_auto(self, parent):
        self._section(parent, '英文剪贴板')
        self._switch(parent, '复制英文时自动翻译', self.auto_enabled_var)
        self._language_pair(parent, self.auto_from_var, self.auto_to_var)
        self._number(parent, '最少字符数', self.min_length_var, 1, 500)
        self._number(parent, '最少英文词数', self.min_words_var, 1, 50)
        self._number(parent, '自动关闭秒数（0 为常驻）', self.popup_seconds_var, 0, 60)
        self._section(parent, '隐私')
        self._field(parent, '排除程序', self.excluded_var)

    def _page_extensions(self, parent):
        self._section(parent, '截图识别')
        self._choice(self._row(parent, 'OCR 语言'), self.ocr_language_var,
                     self.ocr_code_by_label, 18).pack(side='right')
        self._section(parent, '译文朗读')
        self._number(parent, '语速', self.speech_rate_var, -10, 10)
        self._number(parent, '音量', self.speech_volume_var, 0, 100)
        button(parent, '测试朗读', self._test_speech, 'volume-2', kind='tint').pack(
            anchor='e', pady=12)

    def _test_speech(self):
        try:
            rate = max(-10, min(10, int(self.speech_rate_var.get())))
            volume = max(0, min(100, int(self.speech_volume_var.get())))
        except ValueError:
            messagebox.showerror('无法朗读', '语速和音量必须是数字。', parent=self.window)
            return

        try:
            speech.speak(
                '这是一段朗读测试，一键翻译助手已就绪。',
                rate=rate,
                volume=volume,
            )
            self.status_var.set('正在朗读测试…')
        except speech.SpeechError as exc:
            messagebox.showerror('朗读失败', str(exc), parent=self.window)

    # ------------------------------------------------------------------ 历史页

    def _page_history(self, parent):
        self._section(parent, '记录与存储')
        self._switch(parent, '记录翻译历史', self.history_enabled_var)
        self._switch(parent, '保存到本机', self.history_persist_var)
        self._number(parent, '最多保留条数', self.max_items_var, 1, 500)

    def _page_about(self, parent):
        label(parent, ' 一键翻译助手', TEXT, 15, True, image=icon(parent, 'languages',
              ACCENT, 32), compound='left').pack(anchor='w', pady=(12, 6))
        label(parent, f'v{app_paths.APP_VERSION}   ·   MIT License', MUTED).pack(anchor='w')
        self._section(parent, '应用')
        for name, glyph, action in [
            ('检查更新', 'refresh-cw', self.app.check_updates),
            ('打开配置文件', 'file-text', self.app.open_config_file),
            ('打开日志目录', 'folder-open', self._open_log_dir),
            ('项目主页', 'external-link', self._open_project_page),
        ]:
            control = button(parent, name, action, glyph, kind='flat')
            control.config(anchor='w')
            control.pack(fill='x', pady=4)

    def _open_log_dir(self):
        try:
            os.startfile(str(app_paths.log_path().parent))
        except OSError as exc:
            messagebox.showerror('打开失败', str(exc), parent=self.window)

    def _open_project_page(self):
        webbrowser.open('https://github.com/wsc-123/translation-tool')

    # ------------------------------------------------------------------ 服务测试

    def _provider_values(self):
        return {
            'baidu': {
                'app_id': self.baidu_app_id_var.get().strip(),
                'secret_key': self.baidu_secret_var.get().strip(),
            },
            'deepl': {
                'api_key': self.deepl_key_var.get().strip(),
                'endpoint': self.deepl_endpoint_var.get().strip(),
            },
            'openai': {
                'api_key': self.openai_key_var.get().strip(),
                'base_url': self.openai_base_url_var.get().strip(),
                'model': self.openai_model_var.get().strip(),
            },
            'ollama': {
                'base_url': self.ollama_base_url_var.get().strip(),
                'model': self.ollama_model_var.get().strip(),
            },
            'google': {
                'api_key': self.google_key_var.get().strip(),
                'endpoint': self.google_endpoint_var.get().strip(),
            },
            'azure': {
                'api_key': self.azure_key_var.get().strip(),
                'region': self.azure_region_var.get().strip(),
                'endpoint': self.azure_endpoint_var.get().strip(),
            },
            'tencent': {
                'secret_id': self.tencent_id_var.get().strip(),
                'secret_key': self.tencent_key_var.get().strip(),
                'region': self.tencent_region_var.get().strip(),
            },
        }

    def _validate_current_provider(self, provider, values):
        if provider == 'baidu':
            if not values['baidu']['app_id'] or not values['baidu']['secret_key']:
                return '请填写百度翻译 APP ID 和密钥。'
        elif provider == 'deepl':
            if not values['deepl']['api_key']:
                return '请填写 DeepL API Key。'
        elif provider == 'openai':
            if not values['openai']['api_key']:
                return '请填写 OpenAI API Key。'
            if not values['openai']['model']:
                return '请填写 OpenAI 模型名称。'
        elif provider == 'ollama':
            if not values['ollama']['model']:
                return '请填写 Ollama 模型名称。'
        elif provider == 'google':
            if not values['google']['api_key']:
                return '请填写 Google Cloud Translation API Key。'
        elif provider == 'azure':
            if not values['azure']['api_key']:
                return '请填写 Azure Translator API Key。'
        elif provider == 'tencent':
            if not values['tencent']['secret_id'] or not values['tencent']['secret_key']:
                return '请填写腾讯云 SecretId 和 SecretKey。'
        return ''

    def test_translation(self):
        provider = LABEL_TO_PROVIDER[self.edit_var.get()]
        self.running_revision = self.test_revision
        values = self._provider_values()
        error = self._validate_current_provider(provider, values)
        if error:
            messagebox.showwarning('提示', error, parent=self.window)
            return

        config = config_utils.normalize_config({
            'translation': {
                'provider': provider,
                'from_lang': 'zh',
                'to_lang': 'en',
                'max_retries': 1,
                'timeout': 20,
            },
            'providers': values,
        })

        self.test_button.config(state='disabled', text='测试中...')
        self.test_status.config(text='正在请求翻译服务...', fg=MUTED)
        threading.Thread(target=self._run_test, args=(config,), daemon=True).start()

    def _run_test(self, config):
        try:
            translator = create_translator(
                str(app_paths.config_path()), config=config, strict=True
            )
            result = translator.translate('你好，世界', from_lang='zh', to_lang='en')
            self.test_queue.put(('ok', result))
        except (TranslationError, ConfigError) as exc:
            self.test_queue.put(('error', str(exc)))
        except Exception as exc:
            self.test_queue.put(('error', f'测试失败: {exc}'))

    # ------------------------------------------------------------------ 录制/轮询

    def start_record(self, variable, button):
        if self.recording:
            return

        self.recording = True
        self.recording_var = variable
        self.recording_button = button
        self.app.hotkeys_suspended = True
        button.config(text='请按键...', state='disabled')

        def worker():
            try:
                combination = keyboard.read_hotkey(suppress=False)
            except Exception:
                combination = ''
            self.record_queue.put(('hotkey', combination))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_record(self, combination):
        self.recording = False
        self.app.hotkeys_suspended = False

        if self.recording_var is not None and combination:
            self.recording_var.set(combination)
        if self.recording_button is not None:
            self.recording_button.config(text='录制', state='normal')

        self.recording_var = None
        self.recording_button = None

    def _poll(self):
        if not self.window.winfo_exists():
            return

        while True:
            try:
                kind, payload = self.record_queue.get_nowait()
            except queue.Empty:
                break
            if kind == 'hotkey':
                self._finish_record(payload)

        while True:
            try:
                status, message = self.test_queue.get_nowait()
            except queue.Empty:
                break

            self.test_button.config(state='normal', text='测试翻译')
            if self.running_revision != self.test_revision:
                continue
            if status == 'ok':
                preview = ' '.join(message.split())[:36]
                self.test_status.config(text=f'✓ 成功：{preview}', fg=SUCCESS)
            else:
                self.test_status.config(text=f'✗ {message[:60]}', fg=DANGER)

        self.window.after(120, self._poll)

    # ------------------------------------------------------------------ 保存

    def save(self):
        if self.recording:
            messagebox.showinfo('提示', '请先完成快捷键录制。', parent=self.window)
            return

        provider = self._current_provider()
        values = self._provider_values()
        error = self._validate_current_provider(provider, values)
        if error:
            self._show_page('service')
            self._on_provider_change()
            messagebox.showerror('无法保存', error, parent=self.window)
            return

        from_lang = self.code_by_label.get(self.from_var.get())
        to_lang = self.code_by_label.get(self.to_var.get())
        if not from_lang or not to_lang:
            messagebox.showerror('无法保存', '请选择源语言和目标语言。', parent=self.window)
            return

        auto_from = self.code_by_label.get(self.auto_from_var.get())
        auto_to = self.code_by_label.get(self.auto_to_var.get())
        if not auto_from or not auto_to:
            messagebox.showerror('无法保存', '请选择自动翻译方向。', parent=self.window)
            return

        fallback = [
            key for key in PROVIDER_LABELS
            if key != provider and self.fallback_vars[key].get()
        ]
        for key in fallback:
            error = self._validate_current_provider(key, values)
            if error:
                self._show_page('service')
                self.edit_var.set(PROVIDER_LABELS[key])
                self._edit_provider()
                messagebox.showerror(
                    '无法保存',
                    f'备用服务「{PROVIDER_LABELS[key]}」配置不完整：{error}',
                    parent=self.window,
                )
                return

        clipboard_hotkey = self.clipboard_hotkey_var.get().strip()
        exit_hotkey = self.exit_hotkey_var.get().strip()
        if not clipboard_hotkey or not exit_hotkey:
            messagebox.showerror('无法保存', '快捷键不能为空。', parent=self.window)
            return

        try:
            validate_hotkeys(
                clipboard_hotkey,
                exit_hotkey,
                self.mouse_button_var.get(),
                selection_hotkey=self.selection_hotkey_var.get().strip(),
                toggle_hotkey=self.toggle_auto_hotkey_var.get().strip(),
                screenshot_hotkey=self.screenshot_hotkey_var.get().strip(),
                toggle_translation_hotkey=self.toggle_translation_hotkey_var.get().strip(),
            )
        except ConfigError as exc:
            self._show_page('hotkeys')
            messagebox.showerror('无法保存', str(exc), parent=self.window)
            return

        try:
            min_length = max(1, int(self.min_length_var.get()))
            min_words = max(1, int(self.min_words_var.get()))
            popup_seconds = max(0, int(self.popup_seconds_var.get()))
            max_items = max(1, int(self.max_items_var.get()))
            speech_rate = max(-10, min(10, int(self.speech_rate_var.get())))
            speech_volume = max(0, min(100, int(self.speech_volume_var.get())))
        except ValueError:
            messagebox.showerror('无法保存', '数字项填写不合法。', parent=self.window)
            return

        ocr_language = self.ocr_code_by_label.get(self.ocr_language_var.get(), '')

        updates = {
            'translation': {
                'provider': provider,
                'fallback': fallback,
                'from_lang': from_lang,
                'to_lang': to_lang,
                'auto_direction': bool(self.auto_direction_var.get()),
                'show_popup': bool(self.show_popup_var.get()),
            },
            'providers': values,
            'baidu': {
                'app_id': values['baidu']['app_id'],
                'secret_key': values['baidu']['secret_key'],
            },
            'hotkeys': {
                'clipboard_translate': clipboard_hotkey,
                'selection_translate': self.selection_hotkey_var.get().strip(),
                'selection_translate_mouse_button': self.mouse_button_var.get(),
                'toggle_translation': self.toggle_translation_hotkey_var.get().strip(),
                'toggle_auto_translate': self.toggle_auto_hotkey_var.get().strip(),
                'screenshot_translate': self.screenshot_hotkey_var.get().strip(),
                'exit': exit_hotkey,
            },
            'auto_translate': {
                'enabled': bool(self.auto_enabled_var.get()),
                'from_lang': auto_from,
                'to_lang': auto_to,
                'min_length': min_length,
                'min_words': min_words,
                'popup_seconds': popup_seconds,
            },
            'history': {
                'enabled': bool(self.history_enabled_var.get()),
                'persist': bool(self.history_persist_var.get()),
                'max_items': max_items,
            },
            'privacy': {
                'excluded_processes': config_utils.split_process_list(
                    self.excluded_var.get()
                ),
            },
            'behavior': {
                'restore_clipboard_after_selection': bool(
                    self.restore_clipboard_var.get()
                ),
                'start_paused': bool(self.start_paused_var.get()),
            },
            'updates': {
                'check_on_startup': bool(self.update_check_var.get()),
            },
            'ocr': {
                'language': ocr_language,
            },
            'speech': {
                'rate': speech_rate,
                'volume': speech_volume,
            },
        }

        for path in self.unavailable_secrets:
            section = updates
            for key in path[:-1]:
                section = section[key]
            if not section.get(path[-1]):
                section.pop(path[-1], None)

        try:
            self.app.save_settings(updates)
        except Exception as exc:
            logging.exception('保存设置失败')
            messagebox.showerror('保存失败', str(exc), parent=self.window)
            return

        self.close()
        self.app.show_notification('设置已保存', '新配置已立即生效')

    def close(self):
        if self.recording:
            self.app.hotkeys_suspended = False

        speech.stop()
        self.app.settings_window = None
        try:
            self.window.destroy()
        except tk.TclError:
            pass


class HistoryWindow:
    def __init__(self, app):
        self.app = app
        self.entries = {}

        self.window = tk.Toplevel(app.root)
        self.window.title('翻译助手 - 历史记录')
        self.window.configure(bg=BG)
        self.window.resizable(True, True)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        try:
            self.window.iconbitmap(str(app_paths.icon_path()))
        except tk.TclError:
            pass
        # 先隐藏再布局，避免窗口在定位前于屏幕左上角闪一下
        self.window.withdraw()

        self.status_var = tk.StringVar(value='')
        self.search_var = tk.StringVar(value='')
        self._build()
        self.search_var.trace_add('write', lambda *args: self.refresh())
        self.refresh()
        self._fit_window()

    def _fit_window(self):
        self.window.update_idletasks()
        left, top, work_width, work_height = self.app.get_work_area()
        scale = ui_scale(self.window)

        width = min(int(960 * scale), work_width - 40)
        height = min(int(640 * scale), work_height - 70)
        self.window.minsize(min(width, int(680 * scale)), min(height, 440))
        x = left + (work_width - width) // 2
        y = top + (work_height - height) // 2
        # 先摆好位置再显示，窗口不会先在左上角出现
        self.window.geometry(f'{width}x{height}+{x}+{y}')
        self.window.deiconify()
        self.window.lift()

    def _build(self):
        win = self.window
        win.config(bg=CARD)
        toolbar = tk.Frame(win, bg=CARD, padx=20, pady=14)
        toolbar.pack(fill='x')
        label(toolbar, ' 翻译历史', TEXT, 15, True, image=icon(win, 'history', ACCENT, 23),
              compound='left').pack(side='left')
        for title, action, glyph in [('清空全部', self.clear_history, 'trash-2'),
                                     ('导出全部', self.export_history, 'download'),
                                     ('刷新', self.refresh, 'refresh-cw')]:
            button(toolbar, '', action, glyph, kind='flat', hint=title, size=18).pack(
                side='right', padx=3)
        line(win)
        status = tk.Frame(win, bg=CARD, padx=18, pady=12)
        status.pack(side='bottom', fill='x')
        tk.Frame(win, bg=BORDER, height=1).pack(side='bottom', fill='x')
        self.copy_button = button(status, '复制译文', lambda: self.copy_selected('result'),
                                  'copy', kind='accent')
        self.copy_button.pack(side='right')
        label(status, textvariable=self.status_var, color=MUTED, size=9).pack(
            side='left', fill='x', expand=True)
        body = tk.Frame(win, bg=CARD)
        body.pack(fill='both', expand=True)
        rail = tk.Frame(body, bg=BG, width=px(win, 275))
        rail.pack(side='left', fill='y')
        rail.pack_propagate(False)
        line(body, True)
        find = tk.Frame(rail, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        find.pack(fill='x', padx=14, pady=16)
        label(find, image=icon(find, 'search')).pack(side='left', padx=8)
        self.search = tk.Entry(find, textvariable=self.search_var, bg=CARD, fg=TEXT,
                               relief='flat', bd=0, font=(FONT, 10), width=6)
        button(find, '', lambda: self.search_var.set(''), 'x', kind='flat',
               hint='清空搜索').pack(side='right')
        self.search.pack(side='left', fill='x', expand=True)
        win.bind('<Control-f>', lambda _: self.search.focus_set())
        win.bind('<Escape>', lambda _: self.close())
        style = ttk.Style(win)
        style.theme_use('clam')
        style.configure('History.Treeview', rowheight=px(win, 45), font=(FONT, 10),
                        background=BG, fieldbackground=BG, foreground=INK,
                        borderwidth=0, padding=0)
        style.map('History.Treeview', foreground=[('selected', ACCENT_DARK)],
                  background=[('selected', ACCENT_SOFT)])
        self.tree = ttk.Treeview(rail, columns=('source_text',), show='',
                                 style='History.Treeview', selectmode='browse')
        self.tree.column('source_text', width=1, stretch=True)
        bar = ttk.Scrollbar(rail, command=self.tree.yview)
        def scroll(first, last):
            bar.set(first, last)
            if float(first) == 0 and float(last) == 1:
                bar.pack_forget()
            elif not bar.winfo_manager():
                bar.pack(side='right', fill='y', before=self.tree)
        self.tree.config(yscrollcommand=scroll)
        self.tree.pack(side='left', fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', self._show_entry)
        detail = tk.Frame(body, bg=CARD, padx=24, pady=14)
        detail.pack(side='left', fill='both', expand=True)
        actions = tk.Frame(detail, bg=CARD)
        actions.pack(fill='x', pady=(0, 12))
        self.delete_button = button(actions, '', self.delete_selected, 'trash-2',
                                    kind='danger', hint='删除记录')
        self.delete_button.pack(side='right')
        self.pin_button = button(actions, '', self.toggle_pin, 'pin', kind='flat',
                                 hint='置顶或取消置顶')
        self.pin_button.pack(side='right')
        self.meta = label(actions, color=MUTED, size=9)
        self.meta.pack(side='left', fill='x', expand=True)
        self.boxes = {}
        for field, title in [('source_text', '原文'), ('result', '译文')]:
            if field == 'result':
                line(detail)
            strip = tk.Frame(detail, bg=CARD)
            strip.pack(fill='x', pady=(10, 8))
            label(strip, title, ACCENT if field == 'result' else MUTED, bold=True).pack(side='left')
            if field == 'source_text':
                self.original_button = button(strip, '', lambda: self.copy_selected('source_text'),
                                              'copy', kind='flat', hint='复制原文')
                self.original_button.pack(side='right')
            self.boxes[field] = reader(detail, 12 if field == 'result' else 11,
                                       TEXT if field == 'result' else INK)

        self.tree.bind('<Double-1>', lambda event: self.copy_selected('result'))
        self.tree.bind('<Return>', lambda event: self.copy_selected('result'))
        self.tree.bind('<Delete>', lambda event: self.delete_selected())
        self.tree.bind('<Button-3>', self._show_context_menu)

        self.context_menu = tk.Menu(self.window, tearoff=0)
        self.context_menu.add_command(
            label='复制译文', command=lambda: self.copy_selected('result')
        )
        self.context_menu.add_command(
            label='复制原文', command=lambda: self.copy_selected('source_text')
        )
        self.context_menu.add_separator()
        self.context_menu.add_command(label='置顶/取消', command=self.toggle_pin)
        self.context_menu.add_command(label='删除', command=self.delete_selected)

    def _show_context_menu(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self.tree.selection_set(item)
            try:
                self.context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.context_menu.grab_release()

    def _show_entry(self, event=None):
        selected = self.tree.selection()
        item = self.entries.get(selected[0], {}) if selected else {}
        for key, box in self.boxes.items():
            set_text(box, item.get(key, ''))
        info = '   ·   '.join([item.get('source', ''), item.get('time', '')])
        self.meta.config(text=info if item else '没有匹配的记录' if self.search_var.get() else '暂无记录')
        for control in [self.delete_button, self.original_button, self.copy_button, self.pin_button]:
            control.config(state='normal' if item else 'disabled')
        name = 'pin-off' if item.get('pinned') else 'pin'
        self.pin_button.config(image=icon(self.pin_button, name, INK, 16))

    def refresh(self):
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        query = self.search_var.get().strip()
        self.entries = {}
        for item in self.app.history.items(query):
            iid = item.get('id') or str(len(self.entries))
            self.entries[iid] = item
            prefix = '  ★  ' if item.get('pinned') else '      '
            title = self._preview(item.get('source_text', ''))
            self.tree.insert('', 'end', iid=iid, values=(prefix + title,))
        if self.entries:
            iid = selected[0] if selected and selected[0] in self.entries else next(iter(self.entries))
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)
        self._show_entry()
        self.status_var.set(f'共 {len(self.entries)} 条记录')

    def _preview(self, text):
        return ' '.join(str(text).split())[:80]

    def copy_selected(self, field):
        selection = self.tree.selection()
        if not selection:
            self.status_var.set('请先选择一条记录')
            return

        entry = self.entries.get(selection[0])
        if not entry:
            return

        text = entry.get(field, '')
        if not text:
            return

        pyperclip.copy(text)
        self.app.remember_ignored_clipboard_text(text)
        self.status_var.set('已复制译文' if field == 'result' else '已复制原文')

    def toggle_pin(self):
        selection = self.tree.selection()
        if not selection:
            self.status_var.set('请先选择一条记录')
            return

        self.app.history.toggle_pin(selection[0])
        self.refresh()
        self.status_var.set('已更新置顶状态')

    def delete_selected(self):
        selection = self.tree.selection()
        if not selection:
            self.status_var.set('请先选择一条记录')
            return

        entry = self.entries.get(selection[0], {})
        preview = self._preview(entry.get('source_text', ''))[:30]
        if not messagebox.askyesno(
            '删除记录', f'确定删除这条记录？\n{preview}', parent=self.window
        ):
            return

        self.app.history.remove(selection[0])
        self.refresh()
        self.status_var.set('已删除记录')

    def export_history(self):
        if not self.app.history.items():
            self.status_var.set('暂无可导出的记录')
            return

        path = filedialog.asksaveasfilename(
            parent=self.window,
            title='导出翻译历史',
            defaultextension='.csv',
            initialfile='翻译历史.csv',
            filetypes=[('CSV 文件', '*.csv'), ('Markdown 文件', '*.md'), ('所有文件', '*.*')],
        )
        if not path:
            return

        try:
            self.app.history.export(path)
            self.status_var.set(f'已导出：{path}')
        except OSError as exc:
            messagebox.showerror('导出失败', str(exc), parent=self.window)

    def clear_history(self):
        if not self.app.history.items():
            return

        if not messagebox.askyesno('清空历史', '确定清空所有翻译历史？', parent=self.window):
            return

        self.app.history.clear()
        self.refresh()

    def close(self):
        self.app.history_window = None
        try:
            self.window.destroy()
        except tk.TclError:
            pass
