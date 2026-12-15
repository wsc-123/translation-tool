"""译文弹窗的布局、复制、朗读与候选译法。"""

import ctypes
import os
import tkinter as tk

import pyperclip

import speech
from ui_kit import (
    ACCENT,
    ACCENT_SOFT,
    BG,
    BORDER,
    CARD,
    FONT,
    INK,
    MUTED,
    TEXT,
    button,
    icon,
    label,
    line,
    reader,
    set_text,
)

LANG_LABELS = {
    'auto': '自动',
    'zh': '中文',
    'en': '英文',
    'jp': '日文',
    'kor': '韩文',
    'fra': '法语',
    'de': '德语',
    'spa': '西班牙语',
    'ru': '俄语',
}


def popup_size(text, work_width, work_height, scale, alternatives=False):
    margin = int(16 * scale)
    compact = len(text) <= 80 and text.count('\n') <= 2
    width = (490 if compact else 680) * scale
    height = (278 if compact else 490) * scale
    if compact and (len(text) > 35 or '\n' in text):
        height += 42 * scale
    return (
        min(int(width), max(1, work_width - margin * 2)),
        min(int(height), max(1, work_height - margin * 2)),
    )


def fade_in_popup(popup, target_alpha=1.0, current_alpha=0.0):
    """轻量淡入，让弹窗出现不那么突兀。"""
    if not popup.winfo_exists():
        return

    next_alpha = min(target_alpha, current_alpha + 0.14)
    try:
        popup.attributes('-alpha', next_alpha)
    except tk.TclError:
        return

    if next_alpha < target_alpha:
        popup.after(16, lambda: fade_in_popup(popup, target_alpha, next_alpha))


def language_label(code):
    """把语言代码转成弹窗里显示的名字。"""
    return LANG_LABELS.get(code, code.upper())


def get_cursor_position():
    """返回当前鼠标位置，用于把弹窗放在光标附近。"""
    if os.name != 'nt':
        return None
    try:
        from ctypes import wintypes

        point = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
            return int(point.x), int(point.y)
    except Exception:
        pass
    return None


def show_translation_popup(app, source_text, translated_text,
                           popup_title='英文自动翻译', from_lang=None, to_lang=None):
    """显示翻译结果小窗口。"""
    if app.root is None:
        return

    try:
        if app.current_popup is not None and app.current_popup.winfo_exists():
            app.current_popup.destroy()
    except tk.TclError:
        pass

    popup = tk.Toplevel(app.root)
    app.current_popup = popup
    popup.title(popup_title)
    popup.overrideredirect(True)
    popup.attributes('-topmost', True)
    popup.resizable(False, False)
    try:
        popup.attributes('-alpha', 0.0)
    except tk.TclError:
        pass

    work_left, work_top, work_width, work_height = app.get_work_area()
    try:
        scale = max(1.0, popup.winfo_fpixels('1i') / 96.0)
    except tk.TclError:
        scale = 1.0

    alternatives = getattr(app.translator, 'supports_alternatives', False)
    width, height = popup_size(translated_text, work_width, work_height, scale, alternatives)
    margin = int(16 * scale)

    cursor = get_cursor_position()
    if cursor is not None:
        cursor_x, cursor_y = cursor
        x = cursor_x + margin
        y = cursor_y + margin
        if x + width > work_left + work_width - margin:
            x = max(work_left + margin, work_left + work_width - width - margin)
        if y + height > work_top + work_height - margin:
            y = cursor_y - height - margin
        x = max(work_left + margin, x)
        y = max(work_top + margin, y)
    else:
        x = max(work_left, work_left + work_width - width - margin)
        y = max(work_top, work_top + work_height - height - margin)
    popup.geometry(f"{width}x{height}+{x}+{y}")

    popup.configure(bg=CARD, highlightthickness=1, highlightbackground='#bdced0')
    header = tk.Frame(popup, bg=CARD, padx=14, pady=8)
    header.pack(fill='x')
    mark = label(header, image=icon(header, 'languages', ACCENT, 22))
    mark.pack(side='left', padx=(3, 10))
    title = label(header, popup_title, TEXT, 11, True)
    title.pack(side='left')
    button(header, '', popup.destroy, 'x', kind='flat', hint='关闭', size=18).pack(side='right')
    source_lang = from_lang or app.auto_translate.get('from_lang', 'en')
    target_lang = to_lang or app.auto_translate.get('to_lang', 'zh')
    meta = label(header, f'{language_label(source_lang)}  →  {language_label(target_lang)}',
                 MUTED, 9)
    meta.pack(side='left', padx=12)
    line(popup)
    buttons = tk.Frame(popup, bg=CARD, padx=14, pady=10)
    buttons.pack(side='bottom', fill='x')
    tk.Frame(popup, bg=BORDER, height=1).pack(side='bottom', fill='x')
    body = tk.Frame(popup, bg=CARD)
    body.pack(fill='both', expand=True)
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=2, uniform='text')
    body.rowconfigure(1, weight=3, uniform='text')
    source = tk.Frame(body, bg=BG, padx=18, pady=10)
    source.grid(row=0, column=0, sticky='nsew')
    result = tk.Frame(body, bg=CARD, padx=18, pady=10)
    result.grid(row=1, column=0, sticky='nsew')
    source_box = reader(source, size=10, color=INK, height=1)
    set_text(source_box, source_text)
    options = tk.Frame(result, bg=CARD)
    options.pack(fill='x', pady=(0, 6))
    choices = []
    result_box = reader(result, size=12, height=1)
    set_text(result_box, translated_text)
    selected = translated_text
    status = label(options, '译文', ACCENT, 9, True)
    status.pack(side='left')
    feedback = label(options, '', MUTED, 9)
    feedback.pack(side='right')

    def copy(value, note):
        try:
            pyperclip.copy(value)
        except pyperclip.PyperclipException:
            feedback.config(text='复制失败')
            return
        app.remember_ignored_clipboard_text(value)
        feedback.config(text=note)

    def select(index):
        nonlocal selected
        selected = choices[index][0]
        set_text(result_box, selected)
        feedback.config(text='')
        if speech.is_speaking():
            speech.stop()
        for i, (_, tab) in enumerate(choices):
            tab.config(bg=ACCENT_SOFT if index == i else CARD,
                       fg=ACCENT if index == i else MUTED)

    def update_alternatives(items):
        alternatives_button.config(state='normal')
        if not items:
            feedback.config(text='暂无其他译法')
            return
        status.pack_forget()
        for _, tab in choices:
            tab.destroy()
        choices.clear()
        for i, value in enumerate([translated_text, *items[:3]]):
            tab = tk.Button(options, text=f'候选 {i}' if i else '原译文',
                            font=(FONT, 9), relief='flat', bd=0, padx=8, pady=3,
                            cursor='hand2', activebackground=BG, command=lambda n=i: select(n))
            tab.pack(side='left', padx=(0, 4))
            choices.append((value, tab))
        select(0)

    popup._update_alternatives = update_alternatives
    button(buttons, '复制译文', lambda: copy(selected, '已复制译文'), 'copy',
           kind='accent').pack(side='right')
    button(buttons, '', lambda: copy(source_text, '已复制原文'), 'file-text',
           kind='flat', hint='复制原文', size=18).pack(side='left')

    def speech_idle():
        if speech.is_speaking():
            popup.after(250, speech_idle)
        else:
            speak.config(image=icon(speak, 'volume-2', INK, 18))

    def play():
        if speech.is_speaking():
            speech.stop()
            return
        try:
            speech.speak(selected, rate=int(app.speech_config.get('rate', 0)),
                         volume=int(app.speech_config.get('volume', 100)))
        except speech.SpeechError as exc:
            app.show_notification('朗读失败', str(exc)[:150])
            return
        speak.config(image=icon(speak, 'square', INK, 18))
        speech_idle()

    speak = button(buttons, '', play, 'volume-2', kind='flat', hint='朗读或停止', size=18)
    speak.pack(side='left', padx=4)
    if alternatives:
        def load_alternatives():
            feedback.config(text='查询中…')
            alternatives_button.config(state='disabled')
            app.request_alternatives(popup, source_text, source_lang, target_lang)

        alternatives_button = button(buttons, '更多译法', load_alternatives, 'sparkles',
                                     kind='flat')
        alternatives_button.pack(side='left')

    def start_move(event):
        popup._drag_start_x = event.x_root - popup.winfo_x()
        popup._drag_start_y = event.y_root - popup.winfo_y()

    def move_popup(event):
        popup.geometry(
            f"+{event.x_root - popup._drag_start_x}"
            f"+{event.y_root - popup._drag_start_y}"
        )

    for drag_widget in (header, title, meta, mark):
        drag_widget.bind('<ButtonPress-1>', start_move)
        drag_widget.bind('<B1-Motion>', move_popup)

    # 弹窗默认不抢焦点，点击之后再接管键盘，Esc 才能生效
    popup.bind('<Button-1>', lambda event: popup.focus_force())
    popup.bind('<Escape>', lambda event: popup.destroy())

    def on_destroy(event):
        if event.widget is popup:
            app.current_popup = None
            if speech.is_speaking():
                speech.stop()

    popup.bind('<Destroy>', on_destroy)

    popup_seconds = int(app.auto_translate.get('popup_seconds', 0))
    if popup_seconds > 0:
        popup.after(popup_seconds * 1000, lambda: popup.winfo_exists() and popup.destroy())

    fade_in_popup(popup)
