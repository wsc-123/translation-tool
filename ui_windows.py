"""设置窗口和翻译历史窗口。"""

import logging
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import keyboard
import pyperclip

import app_paths
from translator import BaiduTranslator, ConfigError, TranslationError

BG = '#f8fafc'
CARD = '#ffffff'
TEXT = '#0f172a'
MUTED = '#64748b'
ACCENT = '#2563eb'
ACCENT_DARK = '#1d4ed8'
BORDER = '#e2e8f0'
FONT = 'Microsoft YaHei UI'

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

MOUSE_BUTTONS = ['x2', 'x']


def ui_scale(widget):
    """按系统 DPI 返回缩放系数（96 DPI 为 1.0）。"""
    try:
        return max(1.0, widget.winfo_fpixels('1i') / 96.0)
    except tk.TclError:
        return 1.0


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
        self.window.resizable(False, False)
        self.window.protocol('WM_DELETE_WINDOW', self.close)

        self.code_by_label = dict(LANG_OPTIONS)
        self.label_by_code = {code: label for label, code in LANG_OPTIONS}

        self._build()
        self._fit_window()
        self.window.after(120, self._poll)

    def _fit_window(self):
        """按内容大小和当前 DPI 调整窗口，避免高缩放下内容被裁掉。"""
        self.window.update_idletasks()
        required_width = self.window.winfo_reqwidth()
        required_height = self.window.winfo_reqheight()
        left, top, work_width, work_height = self.app.get_work_area()

        width = min(max(required_width, 540), work_width - 40)
        height = min(max(required_height, 480), work_height - 60)
        x = left + max(0, (work_width - width) // 2)
        y = top + max(0, (work_height - height) // 2)
        self.window.geometry(f'{width}x{height}+{x}+{y}')

    def _display_lang(self, code):
        code = str(code or '')
        if code in self.label_by_code:
            return self.label_by_code[code]

        # 兼容百度支持但列表里没有的语言代码
        self.code_by_label[code] = code
        return code

    def _build(self):
        config = self.app.load_config()
        baidu = config.get('baidu', {})
        translation = config.get('translation', {})
        hotkeys = config.get('hotkeys', {})
        auto = config.get('auto_translate', {})
        history = config.get('history', {})

        self.app_id_var = tk.StringVar(value=str(baidu.get('app_id', '')))
        self.secret_var = tk.StringVar(value=str(baidu.get('secret_key', '')))
        self.show_secret = tk.BooleanVar(value=False)
        self.from_var = tk.StringVar(value=self._display_lang(translation.get('from_lang', 'zh')))
        self.to_var = tk.StringVar(value=self._display_lang(translation.get('to_lang', 'en')))
        self.clipboard_hotkey_var = tk.StringVar(value=str(hotkeys.get('clipboard_translate', 'f9')))
        self.exit_hotkey_var = tk.StringVar(value=str(hotkeys.get('exit', 'ctrl+shift+q')))
        self.mouse_button_var = tk.StringVar(
            value=str(hotkeys.get('selection_translate_mouse_button', 'x2'))
        )

        self.auto_enabled_var = tk.BooleanVar(value=bool(auto.get('enabled', True)))
        self.min_length_var = tk.StringVar(value=str(auto.get('min_length', 10)))
        self.min_words_var = tk.StringVar(value=str(auto.get('min_words', 2)))
        self.popup_seconds_var = tk.StringVar(value=str(auto.get('popup_seconds', 0)))

        self.history_enabled_var = tk.BooleanVar(value=bool(history.get('enabled', True)))
        self.history_persist_var = tk.BooleanVar(value=bool(history.get('persist', False)))
        self.max_items_var = tk.StringVar(value=str(history.get('max_items', 50)))

        if self.first_run:
            banner = tk.Frame(self.window, bg=ACCENT)
            banner.pack(fill='x')
            tk.Label(
                banner,
                text='首次使用：填入百度翻译 APP ID 和密钥，保存后即可开始。',
                bg=ACCENT,
                fg='#ffffff',
                font=(FONT, 9),
                anchor='w',
                justify='left',
                wraplength=int(520 * ui_scale(self.window)),
                padx=18,
                pady=10,
            ).pack(fill='x')

        notebook = ttk.Notebook(self.window)
        notebook.pack(fill='both', expand=True, padx=16, pady=(12, 0))

        basic = tk.Frame(notebook, bg=CARD, padx=22, pady=14)
        auto_tab = tk.Frame(notebook, bg=CARD, padx=22, pady=14)
        history_tab = tk.Frame(notebook, bg=CARD, padx=22, pady=14)
        notebook.add(basic, text='基础设置')
        notebook.add(auto_tab, text='自动弹窗')
        notebook.add(history_tab, text='历史记录')

        self._build_basic_tab(basic)
        self._build_automation_tab(auto_tab)
        self._build_history_tab(history_tab)

        buttons = tk.Frame(self.window, bg=BG)
        buttons.pack(fill='x', padx=16, pady=14)

        tk.Button(
            buttons,
            text='取消',
            command=self.close,
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            activeforeground=TEXT,
            relief='flat',
            bd=0,
            padx=18,
            pady=8,
            font=(FONT, 9),
            cursor='hand2',
        ).pack(side='right')

        tk.Button(
            buttons,
            text='保存并生效',
            command=self.save,
            bg=ACCENT,
            fg='#ffffff',
            activebackground=ACCENT_DARK,
            activeforeground='#ffffff',
            relief='flat',
            bd=0,
            padx=20,
            pady=8,
            font=(FONT, 9, 'bold'),
            cursor='hand2',
        ).pack(side='right', padx=(0, 10))

    def _section_title(self, parent, text, row):
        tk.Label(
            parent,
            text=text,
            bg=CARD,
            fg=TEXT,
            font=(FONT, 10, 'bold'),
        ).grid(row=row, column=0, columnspan=3, sticky='w', pady=(10, 4))

    def _separator(self, parent, row):
        tk.Frame(parent, height=1, bg=BORDER).grid(
            row=row, column=0, columnspan=3, sticky='ew', pady=(12, 0)
        )

    def _entry(self, parent, textvariable, row, column=1, show=''):
        entry = tk.Entry(
            parent,
            textvariable=textvariable,
            show=show,
            bg='#ffffff',
            fg=TEXT,
            relief='flat',
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            insertbackground=ACCENT,
            font=(FONT, 9),
        )
        entry.grid(row=row, column=column, sticky='ew', padx=(10, 6), pady=3, ipady=5)
        return entry

    def _row_label(self, parent, text, row):
        tk.Label(parent, text=text, bg=CARD, fg=MUTED, font=(FONT, 9)).grid(
            row=row, column=0, sticky='w', pady=3
        )

    def _build_basic_tab(self, parent):
        parent.columnconfigure(1, weight=1)

        self._section_title(parent, '百度翻译 API', 0)
        self._row_label(parent, 'APP ID', 1)
        self._entry(parent, self.app_id_var, 1)

        self._row_label(parent, '密钥', 2)
        self.secret_entry = self._entry(parent, self.secret_var, 2, show='*')
        tk.Checkbutton(
            parent,
            text='显示',
            variable=self.show_secret,
            command=self._toggle_secret,
            bg=CARD,
            fg=MUTED,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=CARD,
            font=(FONT, 8),
            bd=0,
        ).grid(row=2, column=2, sticky='w', padx=(0, 4))

        test_row = tk.Frame(parent, bg=CARD)
        test_row.grid(row=3, column=0, columnspan=3, sticky='ew', pady=(8, 0))
        self.test_button = tk.Button(
            test_row,
            text='测试翻译',
            command=self.test_translation,
            bg='#eff6ff',
            fg=ACCENT_DARK,
            activebackground='#dbeafe',
            activeforeground=ACCENT_DARK,
            relief='flat',
            bd=0,
            padx=14,
            pady=5,
            font=(FONT, 9),
            cursor='hand2',
        )
        self.test_button.pack(side='left')
        self.test_status = tk.Label(
            test_row,
            text='',
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor='w',
        )
        self.test_status.pack(side='left', padx=(10, 0), fill='x', expand=True)

        self._separator(parent, 4)

        self._section_title(parent, '翻译方向', 5)
        direction = tk.Frame(parent, bg=CARD)
        direction.grid(row=6, column=0, columnspan=3, sticky='ew')
        tk.Label(direction, text='源语言', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.from_combo = ttk.Combobox(
            direction,
            textvariable=self.from_var,
            values=list(self.code_by_label.keys()),
            state='readonly',
            width=10,
            font=(FONT, 9),
        )
        self.from_combo.pack(side='left', padx=(8, 20))
        tk.Label(direction, text='目标语言', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.to_combo = ttk.Combobox(
            direction,
            textvariable=self.to_var,
            values=list(self.code_by_label.keys()),
            state='readonly',
            width=10,
            font=(FONT, 9),
        )
        self.to_combo.pack(side='left', padx=8)

        self._separator(parent, 7)

        self._section_title(parent, '快捷键', 8)
        self._row_label(parent, '剪贴板翻译', 9)
        self._entry(parent, self.clipboard_hotkey_var, 9)
        self.clipboard_record_button = tk.Button(
            parent,
            text='录制',
            command=lambda: self.start_record(
                self.clipboard_hotkey_var, self.clipboard_record_button
            ),
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            relief='flat',
            bd=0,
            padx=10,
            pady=4,
            font=(FONT, 8),
            cursor='hand2',
        )
        self.clipboard_record_button.grid(row=9, column=2, padx=(0, 4))

        self._row_label(parent, '选中翻译鼠标键', 10)
        ttk.Combobox(
            parent,
            textvariable=self.mouse_button_var,
            values=MOUSE_BUTTONS,
            state='readonly',
            width=8,
            font=(FONT, 9),
        ).grid(row=10, column=1, sticky='w', padx=(10, 6), pady=3)
        tk.Label(
            parent,
            text='x2 通常是上侧键，x 是另一个',
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
        ).grid(row=10, column=2, sticky='w', padx=(0, 4))

        self._row_label(parent, '退出程序', 11)
        self._entry(parent, self.exit_hotkey_var, 11)
        self.exit_record_button = tk.Button(
            parent,
            text='录制',
            command=lambda: self.start_record(self.exit_hotkey_var, self.exit_record_button),
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            relief='flat',
            bd=0,
            padx=10,
            pady=4,
            font=(FONT, 8),
            cursor='hand2',
        )
        self.exit_record_button.grid(row=11, column=2, padx=(0, 4))

    def _build_automation_tab(self, parent):
        parent.columnconfigure(1, weight=1)

        self._section_title(parent, '英文自动弹窗', 0)
        tk.Checkbutton(
            parent,
            text='复制英文时自动翻译并弹窗',
            variable=self.auto_enabled_var,
            bg=CARD,
            fg=TEXT,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=CARD,
            font=(FONT, 9),
            anchor='w',
        ).grid(row=1, column=0, columnspan=3, sticky='w', pady=3)

        self._row_label(parent, '最少字符数', 2)
        tk.Spinbox(
            parent,
            from_=1,
            to=500,
            width=6,
            textvariable=self.min_length_var,
            bg='#ffffff',
            fg=TEXT,
            relief='flat',
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT, 9),
        ).grid(row=2, column=1, sticky='w', padx=(10, 6), pady=3)

        self._row_label(parent, '最少英文词数', 3)
        tk.Spinbox(
            parent,
            from_=1,
            to=50,
            width=6,
            textvariable=self.min_words_var,
            bg='#ffffff',
            fg=TEXT,
            relief='flat',
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT, 9),
        ).grid(row=3, column=1, sticky='w', padx=(10, 6), pady=3)

        self._row_label(parent, '弹窗自动关闭（秒）', 4)
        tk.Spinbox(
            parent,
            from_=0,
            to=60,
            width=6,
            textvariable=self.popup_seconds_var,
            bg='#ffffff',
            fg=TEXT,
            relief='flat',
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT, 9),
        ).grid(row=4, column=1, sticky='w', padx=(10, 6), pady=3)
        tk.Label(
            parent,
            text='0 表示不自动关闭',
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
        ).grid(row=4, column=2, sticky='w')

        self._separator(parent, 5)

    def _build_history_tab(self, parent):
        parent.columnconfigure(1, weight=1)

        self._section_title(parent, '翻译历史', 0)
        tk.Checkbutton(
            parent,
            text='记录翻译历史（最多保留最近的记录）',
            variable=self.history_enabled_var,
            bg=CARD,
            fg=TEXT,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=CARD,
            font=(FONT, 9),
            anchor='w',
        ).grid(row=1, column=0, columnspan=3, sticky='w', pady=3)

        tk.Checkbutton(
            parent,
            text='保存到本地（关闭后新记录只在内存中）',
            variable=self.history_persist_var,
            bg=CARD,
            fg=TEXT,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=CARD,
            font=(FONT, 9),
            anchor='w',
        ).grid(row=2, column=0, columnspan=3, sticky='w', pady=3)

        self._row_label(parent, '最多条数', 3)
        tk.Spinbox(
            parent,
            from_=5,
            to=500,
            width=6,
            textvariable=self.max_items_var,
            bg='#ffffff',
            fg=TEXT,
            relief='flat',
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT, 9),
        ).grid(row=3, column=1, sticky='w', padx=(10, 6), pady=3)

    def _toggle_secret(self):
        self.secret_entry.config(show='' if self.show_secret.get() else '*')

    def test_translation(self):
        app_id = self.app_id_var.get().strip()
        secret = self.secret_var.get().strip()
        if not app_id or not secret:
            messagebox.showwarning('提示', '请先填写 APP ID 和密钥。', parent=self.window)
            return

        from_lang = self.code_by_label.get(self.from_var.get(), 'zh')
        to_lang = self.code_by_label.get(self.to_var.get(), 'en')
        config = {
            'baidu': {'app_id': app_id, 'secret_key': secret},
            'translation': {
                'from_lang': from_lang,
                'to_lang': to_lang,
                'max_retries': 1,
            },
        }

        self.test_button.config(state='disabled', text='测试中...')
        self.test_status.config(text='正在请求百度翻译...', fg=MUTED)
        threading.Thread(target=self._run_test, args=(config,), daemon=True).start()

    def _run_test(self, config):
        try:
            translator = BaiduTranslator(str(app_paths.config_path()), config=config)
            result = translator.translate('你好，世界')
            self.test_queue.put(('ok', result))
        except (TranslationError, ConfigError) as exc:
            self.test_queue.put(('error', str(exc)))
        except Exception as exc:
            self.test_queue.put(('error', f'测试失败: {exc}'))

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
            if status == 'ok':
                preview = ' '.join(message.split())[:36]
                self.test_status.config(text=f'✓ 成功：{preview}', fg='#16a34a')
            else:
                self.test_status.config(text=f'✗ {message[:60]}', fg='#dc2626')

        self.window.after(120, self._poll)

    def save(self):
        if self.recording:
            messagebox.showinfo('提示', '请先完成快捷键录制。', parent=self.window)
            return

        app_id = self.app_id_var.get().strip()
        secret = self.secret_var.get().strip()
        if not app_id or not secret:
            messagebox.showerror('无法保存', 'APP ID 和密钥不能为空。', parent=self.window)
            return

        from_lang = self.code_by_label.get(self.from_var.get())
        to_lang = self.code_by_label.get(self.to_var.get())
        if not from_lang or not to_lang:
            messagebox.showerror('无法保存', '请选择源语言和目标语言。', parent=self.window)
            return

        clipboard_hotkey = self.clipboard_hotkey_var.get().strip()
        exit_hotkey = self.exit_hotkey_var.get().strip()
        if not clipboard_hotkey or not exit_hotkey:
            messagebox.showerror('无法保存', '快捷键不能为空。', parent=self.window)
            return

        try:
            min_length = max(1, int(self.min_length_var.get()))
            min_words = max(1, int(self.min_words_var.get()))
            popup_seconds = max(0, int(self.popup_seconds_var.get()))
            max_items = max(1, int(self.max_items_var.get()))
        except ValueError:
            messagebox.showerror('无法保存', '数字项填写不合法。', parent=self.window)
            return

        updates = {
            'baidu': {'app_id': app_id, 'secret_key': secret},
            'translation': {'from_lang': from_lang, 'to_lang': to_lang},
            'hotkeys': {
                'clipboard_translate': clipboard_hotkey,
                'selection_translate_mouse_button': self.mouse_button_var.get(),
                'exit': exit_hotkey,
            },
            'auto_translate': {
                'enabled': bool(self.auto_enabled_var.get()),
                'min_length': min_length,
                'min_words': min_words,
                'popup_seconds': popup_seconds,
            },
            'history': {
                'enabled': bool(self.history_enabled_var.get()),
                'persist': bool(self.history_persist_var.get()),
                'max_items': max_items,
            },
        }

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

        self.status_var = tk.StringVar(value='')
        self._build()
        self.refresh()
        self._fit_window()

    def _fit_window(self):
        """按内容大小和当前 DPI 调整窗口。"""
        self.window.update_idletasks()
        required_width = self.window.winfo_reqwidth()
        required_height = self.window.winfo_reqheight()
        left, top, work_width, work_height = self.app.get_work_area()
        scale = ui_scale(self.window)

        width = min(max(required_width, int(720 * scale)), work_width - 40)
        height = min(max(required_height, int(480 * scale)), work_height - 60)
        x = left + max(0, (work_width - width) // 2)
        y = top + max(0, (work_height - height) // 2)
        self.window.geometry(f'{width}x{height}+{x}+{y}')

    def _build(self):
        header = tk.Frame(self.window, bg=CARD)
        header.pack(fill='x')
        tk.Label(
            header,
            text='翻译历史',
            bg=CARD,
            fg=TEXT,
            font=(FONT, 12, 'bold'),
            anchor='w',
            padx=18,
            pady=12,
        ).pack(side='left')
        tk.Label(
            header,
            text='双击记录复制译文',
            bg=CARD,
            fg=MUTED,
            font=(FONT, 8),
            anchor='e',
            padx=18,
        ).pack(side='right')

        body = tk.Frame(self.window, bg=BG, padx=14, pady=10)
        body.pack(fill='both', expand=True)

        style = ttk.Style(self.window)
        scale = ui_scale(self.window)
        style.configure('History.Treeview', rowheight=int(26 * scale), font=(FONT, 9))
        style.configure('History.Treeview.Heading', font=(FONT, 9, 'bold'))

        columns = ('time', 'source', 'source_text', 'result')
        self.tree = ttk.Treeview(
            body,
            columns=columns,
            show='headings',
            style='History.Treeview',
            selectmode='browse',
        )
        headings = {
            'time': ('时间', int(130 * scale), 'w'),
            'source': ('来源', int(70 * scale), 'w'),
            'source_text': ('原文', int(250 * scale), 'w'),
            'result': ('译文', int(250 * scale), 'w'),
        }
        for column, (text, width, anchor) in headings.items():
            self.tree.heading(column, text=text)
            self.tree.column(column, width=width, anchor=anchor, stretch=(column in ('source_text', 'result')))

        scrollbar = ttk.Scrollbar(body, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scrollbar.pack(side='right', fill='y')

        self.tree.bind('<Double-1>', lambda event: self.copy_selected('result'))

        footer = tk.Frame(self.window, bg=BG, padx=14, pady=12)
        footer.pack(fill='x')

        tk.Label(
            footer,
            textvariable=self.status_var,
            bg=BG,
            fg=MUTED,
            font=(FONT, 8),
        ).pack(side='left')

        tk.Button(
            footer,
            text='关闭',
            command=self.close,
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            activeforeground=TEXT,
            relief='flat',
            bd=0,
            padx=16,
            pady=7,
            font=(FONT, 9),
            cursor='hand2',
        ).pack(side='right')

        tk.Button(
            footer,
            text='刷新',
            command=self.refresh,
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            activeforeground=TEXT,
            relief='flat',
            bd=0,
            padx=14,
            pady=7,
            font=(FONT, 9),
            cursor='hand2',
        ).pack(side='right', padx=(0, 8))

        tk.Button(
            footer,
            text='清空',
            command=self.clear_history,
            bg='#fef2f2',
            fg='#dc2626',
            activebackground='#fee2e2',
            activeforeground='#dc2626',
            relief='flat',
            bd=0,
            padx=14,
            pady=7,
            font=(FONT, 9),
            cursor='hand2',
        ).pack(side='right', padx=(0, 8))

        tk.Button(
            footer,
            text='复制原文',
            command=lambda: self.copy_selected('source_text'),
            bg='#f1f5f9',
            fg='#334155',
            activebackground='#e2e8f0',
            activeforeground=TEXT,
            relief='flat',
            bd=0,
            padx=14,
            pady=7,
            font=(FONT, 9),
            cursor='hand2',
        ).pack(side='right', padx=(0, 8))

        tk.Button(
            footer,
            text='复制译文',
            command=lambda: self.copy_selected('result'),
            bg=ACCENT,
            fg='#ffffff',
            activebackground=ACCENT_DARK,
            activeforeground='#ffffff',
            relief='flat',
            bd=0,
            padx=16,
            pady=7,
            font=(FONT, 9, 'bold'),
            cursor='hand2',
        ).pack(side='right', padx=(0, 8))

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)

        self.entries = {}
        for index, entry in enumerate(self.app.history.items()):
            iid = str(index)
            self.tree.insert(
                '',
                'end',
                iid=iid,
                values=(
                    entry.get('time', ''),
                    entry.get('source', ''),
                    self._preview(entry.get('source_text', '')),
                    self._preview(entry.get('result', '')),
                ),
            )
            self.entries[iid] = entry

        count = len(self.entries)
        if count:
            self.status_var.set(f'共 {count} 条记录')
        else:
            self.status_var.set('暂无历史记录')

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

    def clear_history(self):
        if not self.entries:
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
