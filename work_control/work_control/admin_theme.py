"""ToolMate visual styles for the Tk administrator monitor."""
import tkinter as tk
from tkinter import font, ttk

PAGE = '#EDF0F3'
WHITE = '#FFFFFF'
LINE = '#DDE4EE'
NAVY = '#111827'
VIDEO = '#1E2939'
INK = '#142034'
MUTED = '#526176'
BLUE = '#2359E8'
RED = '#D9252B'
STATE = {
    'CHECKING': ('점검 중', '#E0EAFF', '#203E78'),
    'READY': ('준비', '#DCF7E8', '#14563B'),
    'BUSY': ('작업 중', '#FEF0BF', '#783607'),
    'WAIT_WORKER': ('작업자 대기', '#E0EAFF', '#203E78'),
    'STOPPED': ('정지', '#FDE2E4', '#8A1D29'),
}
OFFLINE = ('연결 대기', '#E2E8F0', '#334155')


def install_theme(root):
    families = set(font.families(root))
    family = next((name for name in ('Noto Sans CJK KR', 'NanumBarunGothic') if name in families), 'Sans')
    for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
        font.nametofont(name, root).configure(family=family, size=-14)

    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background=WHITE, foreground=INK)
    style.configure('TPanedwindow', background=PAGE, sashthickness=10)
    style.configure('TNotebook', background=WHITE, borderwidth=0, bordercolor=LINE)
    style.configure('TNotebook.Tab', foreground=MUTED, padding=(8, 6), borderwidth=0,
                    bordercolor=LINE, lightcolor=WHITE, darkcolor=LINE)
    style.map('TNotebook.Tab', background=[('selected', '#EAF0FF'), ('active', PAGE)],
              foreground=[('selected', '#1B47BE')])
    style.configure('TButton', background='#F2F5F9', foreground=INK, bordercolor=LINE, padding=(6, 4))
    style.map('TButton', background=[('disabled', '#F8FAFC'), ('active', '#EAF0FF')],
              foreground=[('disabled', '#68788D')])
    style.configure('Primary.TButton', background=BLUE, foreground=WHITE, bordercolor=BLUE, padding=(10, 5))
    style.map('Primary.TButton', background=[('disabled', '#E9EDF3'), ('active', '#1947BE')],
              foreground=[('disabled', MUTED)])
    style.configure('Camera.Toolbutton', background='#F2F5F9', foreground=MUTED, padding=(8, 4))
    style.map('Camera.Toolbutton', background=[('selected', '#DFE9FF'), ('active', '#EAF0FF')],
              foreground=[('selected', '#1B47BE')])
    style.configure('Muted.TLabel', foreground=MUTED)
    style.configure('Treeview', background=WHITE, fieldbackground=WHITE, foreground=INK)
    style.configure('Treeview.Heading', background='#F2F5F9', foreground=MUTED)
    return family


class Card(tk.Frame):
    """Rounded outer frame with conventional Tk layout inside."""

    def __init__(self, parent, color=WHITE, border=LINE, padding=12):
        super().__init__(parent, background=PAGE)
        self.color, self.border = color, border
        self.backdrop = tk.Canvas(self, background=PAGE, highlightthickness=0, borderwidth=0)
        self.backdrop.place(relwidth=1, relheight=1)
        self.body = tk.Frame(self, background=color)
        self.body.pack(fill='both', expand=True, padx=padding, pady=padding)
        self.bind('<Configure>', self._redraw)

    def surface(self, color, border):
        if (color, border) != (self.color, self.border):
            self.color, self.border = color, border
            self.body.configure(background=color)
            self._redraw()

    def _redraw(self, _event=None):
        w, h = self.winfo_width() - 1, self.winfo_height() - 1
        if w < 2 or h < 2:
            return
        r = min(21, w // 2, h // 2)
        edge = (r, 1, w-r, 1, w, 1, w, r, w, h-r, w, h,
                w-r, h, r, h, 1, h, 1, h-r, 1, r, 1, 1)
        self.backdrop.delete('surface')
        self.backdrop.create_polygon(edge, smooth=True, splinesteps=20, tags='surface',
                                     fill=self.color, outline=self.border)
