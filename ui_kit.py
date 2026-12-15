"""Shared Tk styling and Lucide controls for desktop windows."""

import tkinter as tk
from functools import lru_cache
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

import app_paths

FONT = 'Microsoft YaHei UI'
CARD = '#ffffff'
BG = '#f4f7f8'
TEXT = '#172831'
MUTED = '#60717b'
INK = '#394e59'
BORDER = '#dfe6e8'
HOVER = '#e9eff1'
ACCENT = '#007968'
ACCENT_DARK = '#006053'
ACCENT_SOFT = '#daf2eb'
DANGER = '#bb3448'
SUCCESS = '#08775c'
# lucide-static 0.468.0, glyphs in assets/lucide.png, 64 px per cell.
GLYPHS = 'languages sliders-horizontal cloud keyboard clipboard-list scan-text history info clock-3 save check x eye eye-off audio-lines volume-2 square copy arrow-right arrow-left-right sparkles search pin pin-off trash-2 download refresh-cw settings-2 folder-open external-link file-text shield-check plug-zap circle-check circle-alert chevron-right chevron-down list-filter play chevron-left book-open'.split()


def scale(widget):
    return max(1.0, widget.winfo_fpixels('1i') / 96)


def px(widget, n):
    return round(scale(widget) * n)


@lru_cache(maxsize=1)
def _sheet():
    with Image.open(app_paths.resource_dir() / 'assets' / 'lucide.png') as image:
        return image.copy()


def icon(widget, name, color=MUTED, size=17):
    root = widget._root()
    cache = vars(root).setdefault('_ui_icons', {})
    side = px(widget, size)
    key = (name, color, side)
    if key not in cache:
        left = 64 * GLYPHS.index(name)
        mask = _sheet().crop((left, 0, left + 64, 64))
        image = Image.new('RGBA', (side, side), color)
        image.putalpha(mask.resize(image.size, Image.Resampling.LANCZOS))
        cache[key] = ImageTk.PhotoImage(image, master=root)
    return cache[key]


def tooltip(widget, label):
    tip = None
    job = None

    def hide(event=None):
        nonlocal job, tip
        if job:
            widget.after_cancel(job)
            job = None
        if tip:
            tip.destroy()
            tip = None

    def show():
        nonlocal job, tip
        job = None
        tip = tk.Toplevel(widget)
        tip.overrideredirect(True)
        tip.attributes('-topmost', True)
        tk.Label(tip, text=label, bg=TEXT, fg=CARD, font=(FONT, 9),
                 padx=9, pady=4).pack()
        tip.update_idletasks()
        x = widget.winfo_rootx() + (widget.winfo_width() - tip.winfo_width()) // 2
        tip.geometry(f'+{x}+{widget.winfo_rooty() - tip.winfo_height() - 5}')

    def schedule(event):
        nonlocal job
        hide()
        job = widget.after(550, show)

    widget.bind('<Enter>', schedule, add='+')
    for event in ('<Leave>', '<ButtonPress>', '<Destroy>', '<Unmap>'):
        widget.bind(event, hide, add='+')


def button(parent, title, action, glyph=None, *, kind='soft', hint='', size=16):
    bg, fg, hover = {
        'soft': (BG, INK, HOVER),
        'flat': (parent['bg'], INK, HOVER),
        'accent': (ACCENT, CARD, ACCENT_DARK),
        'tint': (ACCENT_SOFT, ACCENT_DARK, '#c4eade'),
        'danger': (parent['bg'], DANGER, '#fff1f2'),
    }[kind]
    control = tk.Button(
        parent, text=title, command=action, bg=bg, fg=fg, activebackground=hover,
        activeforeground=fg, relief='flat', borderwidth=0, highlightthickness=0,
        disabledforeground='#94a2a9', cursor='hand2', takefocus=True,
        font=(FONT, 10, 'bold' if kind == 'accent' else 'normal'),
        padx=px(parent, 13 if title else 8), pady=px(parent, 7), compound='left',
    )
    if glyph:
        control.config(image=icon(control, glyph, fg, size))
        if not title:
            control.config(width=px(parent, 34), height=px(parent, 34))
    control.bind('<Enter>', lambda _: control.config(bg=hover))
    control.bind('<Leave>', lambda _: control.config(bg=bg))
    control.bind('<Return>', lambda _: control.invoke())
    if hint:
        tooltip(control, hint)
    return control


def toggle(parent, variable):
    images = []
    for bg, x in [('#abb9c1', 3), (ACCENT, 21)]:
        image = Image.new('RGBA', (160, 88))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((0, 0, 159, 87), radius=44, fill=bg)
        draw.ellipse((x*4, 12, x*4 + 63, 75), fill=CARD)
        image = image.resize((px(parent, 40), px(parent, 22)), Image.Resampling.LANCZOS)
        images.append(ImageTk.PhotoImage(image, master=parent))
    control = tk.Checkbutton(
        parent, image=images[0], selectimage=images[1], variable=variable,
        indicatoron=False, cursor='hand2', takefocus=True, padx=0, pady=0,
        relief='flat', offrelief='flat', bd=0, bg=CARD, selectcolor=CARD,
        activebackground=CARD, highlightbackground=CARD, highlightcolor=ACCENT,
    )
    control.images = images
    return control


def line(parent, vertical=False):
    if vertical:
        tk.Frame(parent, bg=BORDER, width=1).pack(side='left', fill='y')
    else:
        tk.Frame(parent, bg=BORDER, height=1).pack(fill='x')


def label(parent, text='', color=TEXT, size=10, bold=False, **kwargs):
    return tk.Label(parent, text=text, bg=parent['bg'], fg=color, bd=0, padx=0, pady=0,
                    font=(FONT, size, 'bold' if bold else 'normal'), anchor='w', **kwargs)


def reader(parent, size=11, color=TEXT, height=3):
    frame = tk.Frame(parent, bg=parent['bg'])
    frame.pack(fill='both', expand=True)
    box = tk.Text(frame, width=1, height=height, wrap='word', relief='flat', bd=0,
                  highlightthickness=0, state='disabled', font=(FONT, size), fg=color,
                  bg=frame['bg'], spacing2=4, spacing3=4, selectbackground='#bce7dd',
                  selectforeground=TEXT, exportselection=False)
    scrollbar = ttk.Scrollbar(frame, command=box.yview)

    def scroll(first, last):
        scrollbar.set(first, last)
        if float(first) == 0 and float(last) == 1:
            scrollbar.pack_forget()
        elif not scrollbar.winfo_manager():
            scrollbar.pack(side='right', fill='y', before=box)

    box.config(yscrollcommand=scroll)
    box.pack(side='left', fill='both', expand=True)
    return box


def set_text(box, text):
    box.config(state='normal')
    box.delete('1.0', 'end')
    box.insert('1.0', text)
    box.config(state='disabled')
    box.yview_moveto(0)
