"""
app.py - GUI for the File Management System (Tkinter / ttk, standard library only).

Run:  python app.py
"""
from __future__ import annotations

import mimetypes
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from tkinter import font as tkfont

import file_ops as fo
from file_preview import read_preview
from file_views import VIEW_MODES, IconView, file_icon, fit_text

THEMES = {
    "light": dict(bg="#f3f4f8", panel="#ffffff", fg="#1f2430", muted="#6b7280",
                  accent="#3b82f6", accent_dark="#2563eb", sel="#dbeafe", border="#e2e5ec"),
    "dark": dict(bg="#1b1e26", panel="#242833", fg="#e6e8ee", muted="#9aa3b2",
                 accent="#4f8ef7", accent_dark="#3b79e0", sel="#34405c", border="#363c4b"),
}
DETAIL_FIELDS = ["Name", "Type", "Size", "Modified", "Created", "Permissions"]
COLUMN_LABELS = {"name": "Name", "type": "Type", "size": "Size", "modified": "Date modified"}


def _key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


class FileManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("File Manager")
        self.scale = float(self.tk.call("tk", "scaling")) / (96 / 72)
        width = min(self.px(1150), self.winfo_screenwidth() - self.px(32))
        height = min(self.px(720), self.winfo_screenheight() - self.px(90))
        self.geometry(f"{width}x{height}")
        self.minsize(min(width, self.px(660)), min(height, self.px(430)))

        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self.theme_name = "light"
        self.row_font = tkfont.nametofont("TkDefaultFont").copy()
        self.row_font.configure(size=10)
        self.heading_font = self.row_font.copy()
        self.heading_font.configure(weight="bold")
        self.muted_font = self.row_font.copy()
        self.muted_font.configure(size=9)
        self._icons = {}

        self.cwd = Path.home()
        self.history: list[Path] = []
        self.hist_idx = -1
        self.items: list[fo.FileInfo] = []
        self.iid_map: dict[str, fo.FileInfo] = {}
        self.key_to_iid: dict[str, str] = {}
        self.clipboard: list[str] = []
        self.clip_mode: str | None = None  # "copy" or "cut"
        self.sort_col = "name"
        self.sort_rev = False

        self.show_hidden = tk.BooleanVar(value=False)
        self.view_mode = tk.StringVar(value="Details")
        self.show_details = tk.BooleanVar(value=True)
        self.show_preview = tk.BooleanVar(value=False)
        self._preview_key = (False, None)
        self._preview_image = None
        self._preview_source = None
        self._details_key = None
        self._toolbar_idle = None
        self.address_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")
        self.detail_vars = {k: tk.StringVar(value="—") for k in DETAIL_FIELDS}

        self._q: queue.Queue = queue.Queue()
        self.side_paths: dict[str, str] = {}
        self.dummy_nodes: set[str] = set()
        self.side_depths: dict[str, int] = {}
        self.side_min_width = self.px(165)

        self._build_menu()
        self._style_trees()
        self._build_ui()
        self._bind_keys()
        self.apply_theme()
        self._size_columns()
        self.navigate(self.cwd)
        self._poll()

    # ------------------------------------------------------------------ UI --
    def px(self, logical_pixels):
        return max(1, round(logical_pixels * self.scale))

    def icon(self, size, folder):
        key = (size, folder)
        if key not in self._icons:
            self._icons[key] = file_icon(self, self.px(size), folder)
        return self._icons[key]

    def _build_menu(self):
        self.menu = tk.Menu(self, tearoff=0)
        m = self.menu
        m.add_command(label="Open", command=self.open_selected)
        m.add_separator()
        m.add_command(label="New File", command=self.new_file)
        m.add_command(label="New Folder", command=self.new_folder)
        m.add_separator()
        m.add_command(label="Cut", command=self.cut_selected)
        m.add_command(label="Copy", command=self.copy_selected)
        m.add_command(label="Paste", command=self.paste)
        m.add_separator()
        m.add_command(label="Rename", command=self.rename_selected)
        m.add_command(label="Delete", command=self.delete_selected)
        m.add_separator()
        m.add_command(label="Properties", command=self.show_properties)

    def _build_ui(self):
        # Navigation row ---------------------------------------------------
        top = ttk.Frame(self, padding=tuple(self.px(n) for n in (10, 10, 10, 6)))
        top.pack(fill="x")
        self.btn_back = ttk.Button(top, text="◀", width=3, command=self.go_back)
        self.btn_fwd = ttk.Button(top, text="▶", width=3, command=self.go_forward)
        self.btn_up = ttk.Button(top, text="▲", width=3, command=self.go_up)
        refresh_button = ttk.Button(top, text="⟳", width=3, command=self.refresh)
        for b in (self.btn_back, self.btn_fwd, self.btn_up, refresh_button):
            b.pack(side="left", padx=(0, 4))
        self.address_entry = ttk.Entry(top, width=1, textvariable=self.address_var)
        self.address_entry.pack(side="left", fill="x", expand=True, padx=8)
        self.address_entry.bind("<Return>", self._on_address_enter)
        ttk.Label(top, text="Search").pack(side="left")
        self.search_entry = ttk.Entry(top, textvariable=self.search_var, width=15)
        self.search_entry.pack(side="left", padx=(4, 0))
        self.search_var.trace_add("write", lambda *_: self._render())

        # Action row -------------------------------------------------------
        self._build_toolbar()

        # Bottom bars (packed before the expanding area) --------------------
        ttk.Label(self, textvariable=self.status_var, style="Status.TLabel",
                  anchor="w").pack(side="bottom", fill="x")
        self.details_pane = det = ttk.Frame(self, style="Panel.TFrame", padding=(14, 8))
        det.pack(side="bottom", fill="x", padx=10, pady=8)
        for i, key in enumerate(DETAIL_FIELDS):
            r, c = divmod(i, 3)
            ttk.Label(det, text=key.upper(), style="PanelMuted.TLabel").grid(
                row=r * 2, column=c, sticky="w", padx=(0, 24))
            value = self.detail_vars[key]
            label = ttk.Label(det, style="Panel.TLabel", width=1, anchor="w")
            label.grid(row=r * 2 + 1, column=c, sticky="ew", padx=(0, 12), pady=(0, 6))
            def show_value(*_, field=value, widget=label):
                widget.configure(text=fit_text(field.get(), self.row_font, widget.winfo_width()))
            label.bind("<Configure>", show_value)
            value.trace_add("write", show_value)
            det.columnconfigure(c, weight=1, uniform="d")

        # Main area --------------------------------------------------------
        self.paned = paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10)

        sidebar_width = min(self.px(195), self.minsize()[0] // 3)
        side = ttk.Frame(paned, style="Panel.TFrame", width=sidebar_width)
        side.grid_propagate(False)
        self.sidebar = ttk.Treeview(side, show="tree", selectmode="browse")
        self.sidebar.column("#0", width=self.side_min_width, minwidth=self.side_min_width)
        self._scrollable(side, self.sidebar, horizontal=True)
        paned.add(side, weight=0)
        self._populate_sidebar()
        self.sidebar.bind("<<TreeviewOpen>>", self._on_side_open)
        self.sidebar.bind("<<TreeviewSelect>>", self._on_side_select)

        main = ttk.Frame(paned, style="Panel.TFrame", width=self.px(700))
        self.file_area = ttk.Frame(main, style="Panel.TFrame")
        self.file_area.pack(side="left", fill="both", expand=True)
        self.table_area = ttk.Frame(self.file_area, style="Panel.TFrame")
        self.icon_area = ttk.Frame(self.file_area, style="Panel.TFrame")
        columns = tuple(column for column in COLUMN_LABELS if column != "name")
        self.files = self.table = ttk.Treeview(self.table_area, columns=columns, selectmode="extended")
        for column in COLUMN_LABELS:
            target = "#0" if column == "name" else column
            self.table.heading(target, anchor="e" if column == "size" else "w",
                               command=lambda col=column: self.sort_by(col))
        self._scrollable(self.table_area, self.table, horizontal=True)
        self.icon_view = IconView(self.icon_area, self)
        self._scrollable(self.icon_area, self.icon_view)
        self.table_area.pack(fill="both", expand=True)
        self._build_preview_pane(main)
        main.pack_propagate(False)
        main.bind("<Configure>", self._size_preview_pane)
        paned.add(main, weight=1)
        self._update_headings()

        for view in (self.table, self.icon_view):
            view.bind("<<TreeviewSelect>>", self._on_select)
            view.bind("<Double-1>", self._on_double_click)
            view.bind("<Button-1>", self._on_click)
            view.bind("<Button-3>", self._show_menu)
            if sys.platform == "darwin":
                view.bind("<Button-2>", self._show_menu)
                view.bind("<Control-Button-1>", self._show_menu)

    def _build_toolbar(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=self.px(10), pady=(0, self.px(8)))
        groups = (
            (("New File", self.new_file), ("New Folder", self.new_folder)),
            (("Copy", self.copy_selected), ("Cut", self.cut_selected), ("Paste", self.paste)),
            (("Rename", self.rename_selected), ("Delete", self.delete_selected), ("Open", self.open_selected)),
        )
        frames = []
        for index, actions in enumerate(groups):
            group = ttk.Frame(bar)
            frames.append(group)
            for title, command in actions:
                ttk.Button(group, text=title, command=command,
                           style="Accent.TButton" if index == 0 else "TButton").pack(
                               side="left", padx=(0, self.px(4)))
        view_controls = ttk.Frame(bar)
        frames.append(view_controls)
        self._build_view_menu(view_controls)
        self.btn_theme = ttk.Button(view_controls, text="Dark", command=self.toggle_theme)
        self.btn_theme.pack(side="left", padx=(self.px(6), 0))

        def arrange_toolbar(_event=None):
            width = bar.winfo_width()
            height = max(group.winfo_reqheight() for group in frames)
            gap = self.px(6)
            x = y = 0
            for group in frames:
                group_width = group.winfo_reqwidth()
                if x and x + group_width > width:
                    x = 0
                    y += height + gap
                left = max(x, width - group_width) if group is view_controls else x
                group.place(x=left, y=y, height=height)
                x += group_width + gap
            bar.configure(height=y + height)

        bar.bind("<Configure>", arrange_toolbar)
        self._arrange_toolbar = arrange_toolbar

    def _scrollable(self, frame, widget, horizontal=False):
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        widget.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
        vertical.grid(row=0, column=1, sticky="ns")

        def scrolled(first, last):
            vertical.set(first, last)
            if isinstance(widget, IconView):
                widget.schedule_draw()

        widget.configure(yscrollcommand=scrolled)
        if horizontal:
            bar = ttk.Scrollbar(frame, orient="horizontal", command=widget.xview)
            bar.grid(row=1, column=0, sticky="ew")
            widget.configure(xscrollcommand=bar.set)

    def _build_view_menu(self, parent):
        button = ttk.Menubutton(parent, text="View", style="View.TMenubutton")
        button.pack(side="left")
        self.view_menu = menu = tk.Menu(button, tearoff=0)
        button.configure(menu=menu)
        for mode in VIEW_MODES:
            menu.add_radiobutton(label=mode, variable=self.view_mode, value=mode,
                                 command=self._change_view)
        menu.add_separator()
        self.sort_menu = tk.Menu(menu, tearoff=0)
        menu.add_cascade(label="Sort by", menu=self.sort_menu)
        for column, label in COLUMN_LABELS.items():
            self.sort_menu.add_command(label=label, command=lambda col=column: self.sort_by(col))
        menu.add_separator()
        menu.add_checkbutton(label="Details pane", variable=self.show_details,
                             command=self._toggle_details)
        menu.add_checkbutton(label="Preview pane", variable=self.show_preview,
                             command=self._toggle_preview)
        menu.add_checkbutton(label="Show hidden files", variable=self.show_hidden,
                             command=self._toggle_hidden)

    def _bind_keys(self):
        mods = ("Control", "Command") if sys.platform == "darwin" else ("Control",)
        for view in (self.table, self.icon_view):
            self._bind_file_keys(view, mods)
        for mod in mods:
            self.bind(f"<{mod}-l>", lambda e: (self.address_entry.focus_set(), "break")[1])
            self.bind(f"<{mod}-f>", lambda e: (self.search_entry.focus_set(), "break")[1])
            self.bind(f"<{mod}-n>", lambda e: (self.new_file(), "break")[1])
            self.bind(f"<{mod}-Shift-N>", lambda e: (self.new_folder(), "break")[1])
        self.bind("<F5>", lambda e: self.refresh())
        self.bind("<Alt-Left>", lambda e: self.go_back())
        self.bind("<Alt-Right>", lambda e: self.go_forward())
        self.bind("<Alt-Up>", lambda e: self.go_up())

    def _bind_file_keys(self, view, mods):
        for mod in mods:
            for ch, fn in (("c", self.copy_selected), ("x", self.cut_selected), ("v", self.paste)):
                for k in (ch, ch.upper()):
                    view.bind(f"<{mod}-{k}>", lambda e, f=fn: (f(), "break")[1])
            view.bind(f"<{mod}-a>", self._select_all)
            view.bind(f"<{mod}-A>", self._select_all)
        view.bind("<Delete>", lambda e: self.delete_selected())
        view.bind("<F2>", lambda e: self.rename_selected())
        view.bind("<Return>", lambda e: self.open_selected())
        view.bind("<BackSpace>", lambda e: self.go_up())
        for direction, command in (("Left", self.go_back), ("Right", self.go_forward),
                                   ("Up", self.go_up)):
            view.bind(f"<Alt-{direction}>", lambda e, f=command: (f(), "break")[1])

    # --------------------------------------------------------------- theme --
    @property
    def colors(self):
        return THEMES[self.theme_name]

    def apply_theme(self):
        c = self.colors
        s = self.style
        f, fb = self.row_font, self.heading_font
        self.configure(bg=c["bg"])
        s.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["panel"],
                    bordercolor=c["border"], font=f)
        s.configure("TFrame", background=c["bg"])
        s.configure("Panel.TFrame", background=c["panel"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure("Panel.TLabel", background=c["panel"], foreground=c["fg"])
        s.configure("PanelMuted.TLabel", background=c["panel"], foreground=c["muted"],
                    font=self.muted_font)
        s.configure("Status.TLabel", background=c["panel"], foreground=c["muted"], padding=(12, 5))
        s.configure("TButton", padding=(self.px(8), self.px(5)), background=c["panel"], foreground=c["fg"],
                    bordercolor=c["border"], focuscolor=c["panel"], relief="flat")
        s.map("TButton", background=[("active", c["sel"]), ("disabled", c["bg"])],
              foreground=[("disabled", c["muted"])])
        s.configure("Accent.TButton", background=c["accent"], foreground="#ffffff",
                    bordercolor=c["accent"], font=fb)
        s.map("Accent.TButton", background=[("active", c["accent_dark"])])
        self._style_trees()
        s.configure("TEntry", fieldbackground=c["panel"], foreground=c["fg"], padding=5,
                    insertcolor=c["fg"], bordercolor=c["border"])
        s.configure("View.TMenubutton", background=c["panel"], foreground=c["fg"],
                    arrowcolor=c["fg"], bordercolor=c["border"], padding=(self.px(8), self.px(5)))
        s.map("View.TMenubutton", background=[("active", c["sel"])])
        s.configure("TPanedwindow", background=c["bg"])
        for orient in ("Vertical", "Horizontal"):
            s.configure(f"{orient}.TScrollbar", background=c["bg"], troughcolor=c["panel"],
                        bordercolor=c["panel"], arrowcolor=c["muted"])
        for menu in (self.menu, self.view_menu, self.sort_menu):
            menu.configure(bg=c["panel"], fg=c["fg"], activebackground=c["sel"],
                           activeforeground=c["fg"], selectcolor=c["fg"], font=f, bd=0)
        self.icon_view.configure(bg=c["panel"])
        self.icon_view.schedule_draw()
        self.preview_text.configure(bg=c["panel"], fg=c["fg"], selectbackground=c["sel"],
                                    selectforeground=c["fg"], font=f)
        self.btn_theme.configure(text="Light" if self.theme_name == "dark" else "Dark")
        if self._toolbar_idle is None:
            self._toolbar_idle = self.after_idle(self._layout_toolbar)

    def _style_trees(self):
        c = self.colors
        style = self.style
        row_height = max(self.row_font.metrics("linespace"), self.icon(16, True).height())
        style.configure("Treeview", background=c["panel"], fieldbackground=c["panel"],
                        foreground=c["fg"], font=self.row_font, borderwidth=0,
                        rowheight=row_height + 2 * self.px(5), indent=self.px(18))
        style.map("Treeview", background=[("selected", c["sel"])],
                  foreground=[("selected", c["fg"])])
        style.configure("Treeview.Heading", background=c["bg"], foreground=c["fg"], relief="flat",
                        font=self.heading_font, padding=(self.px(8), self.px(5)))
        style.map("Treeview.Heading", background=[("active", c["sel"])])

    def _layout_toolbar(self):
        self._toolbar_idle = None
        self._arrange_toolbar()

    def _size_columns(self):
        widths = {"name": 350, "type": 126, "size": 95, "modified": 174}
        for name, label in COLUMN_LABELS.items():
            target = "#0" if name == "name" else name
            heading = self.heading_font.measure(f"{label} ▼") + self.px(22)
            sample = {"type": "Folder", "size": "1023.9 MB",
                      "modified": "2026-12-07  23:59"}.get(name, "")
            minimum = max(heading, self.row_font.measure(sample) + self.px(14),
                          self.px(140) if name == "name" else 0)
            self.table.column(target, minwidth=minimum, width=max(minimum, self.px(widths[name])),
                              stretch=name == "name", anchor="e" if name == "size" else "w")

    def toggle_theme(self):
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.apply_theme()

    # ---------------------------------------------------------- navigation --
    def navigate(self, path, push: bool = True) -> bool:
        try:
            p = Path(path).expanduser()
            if not p.exists():
                raise fo.FileOpError(f"Path does not exist: {p}")
            p = p.resolve()
            items = fo.list_dir(p, self.show_hidden.get())
        except (fo.FileOpError, OSError) as e:
            self._error(e)
            self.address_var.set(str(self.cwd))
            return False
        new_folder = _key(self.cwd) != _key(p)
        self.cwd = p
        if push:
            del self.history[self.hist_idx + 1:]
            self.history.append(p)
            self.hist_idx = len(self.history) - 1
        self.items = items
        self.address_var.set(str(p))
        if self.search_var.get():
            self.search_var.set("")  # The trace renders with the new folder's items.
        else:
            self._render(select=() if new_folder else None)
        self._update_nav_buttons()
        return True

    def go_back(self):
        if self.hist_idx > 0:
            self.hist_idx -= 1
            self.navigate(self.history[self.hist_idx], push=False)

    def go_forward(self):
        if self.hist_idx < len(self.history) - 1:
            self.hist_idx += 1
            self.navigate(self.history[self.hist_idx], push=False)

    def go_up(self):
        if self.cwd.parent != self.cwd:
            self.navigate(self.cwd.parent)

    def refresh(self, select=None):
        try:
            self.items = fo.list_dir(self.cwd, self.show_hidden.get())
        except fo.FileOpError as e:
            self._error(e)
            return
        self._render(select)

    def _update_nav_buttons(self):
        self.btn_back.state(["!disabled"] if self.hist_idx > 0 else ["disabled"])
        self.btn_fwd.state(["!disabled"] if self.hist_idx < len(self.history) - 1 else ["disabled"])
        self.btn_up.state(["!disabled"] if self.cwd.parent != self.cwd else ["disabled"])

    def _on_address_enter(self, _e=None):
        self.navigate(self.address_var.get())
        self.files.focus_set()

    # ------------------------------------------------------------- sidebar --
    def _places(self):
        home = Path.home()
        places = [("Home", home)]
        for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
            if (home / n).is_dir():
                places.append((n, home / n))
        if os.name == "nt":
            import string
            for d in string.ascii_uppercase:
                if os.path.exists(f"{d}:\\"):
                    places.append((f"{d}:", Path(f"{d}:\\")))
        else:
            places.append(("Root (/)", Path("/")))
        return places

    def _add_side_node(self, parent, text, path):
        node = self.sidebar.insert(parent, "end", text=text, image=self.icon(16, True))
        self.side_paths[node] = str(path)
        depth = self.side_depths.get(parent, -1) + 1
        self.side_depths[node] = depth
        width = self.row_font.measure(text) + self.px(18 * depth + 52)
        if width > self.side_min_width:
            self.side_min_width = width
            self.sidebar.column("#0", minwidth=width, width=max(width, self.sidebar.column("#0", "width")))
        dummy = self.sidebar.insert(node, "end", text="…")
        self.dummy_nodes.add(dummy)

    def _populate_sidebar(self):
        for label, path in self._places():
            self._add_side_node("", label, path)

    def _on_side_open(self, _e=None):
        self._load_side_children(self.sidebar.focus())

    def _load_side_children(self, node):
        kids = self.sidebar.get_children(node)
        if len(kids) == 1 and kids[0] in self.dummy_nodes:
            self.sidebar.delete(kids[0])
            self.dummy_nodes.discard(kids[0])
            try:
                dirs = [i for i in fo.list_dir(self.side_paths[node], self.show_hidden.get())
                        if i.is_dir]
            except fo.FileOpError:
                return
            for e in sorted(dirs, key=lambda x: x.name.lower()):
                self._add_side_node(node, e.name, e.path)

    def _toggle_hidden(self):
        expanded = {_key(path) for node, path in self.side_paths.items()
                    if self.sidebar.item(node, "open")}
        self.sidebar.delete(*self.sidebar.get_children())
        self.side_paths.clear()
        self.side_depths.clear()
        self.dummy_nodes.clear()
        self.side_min_width = self.px(165)
        self.sidebar.column("#0", width=self.side_min_width, minwidth=self.side_min_width)
        self._populate_sidebar()
        pending = list(self.sidebar.get_children())
        while pending:
            node = pending.pop()
            path = _key(self.side_paths[node])
            if path in expanded:
                self._load_side_children(node)
                self.sidebar.item(node, open=True)
                pending.extend(self.sidebar.get_children(node))
            if path == _key(self.cwd):
                self.sidebar.selection_set(node)
        self.refresh()

    def _on_side_select(self, _e=None):
        sel = self.sidebar.selection()
        if sel:
            path = self.side_paths.get(sel[0])
            if path and _key(path) != _key(self.cwd):
                self.navigate(path)

    # ------------------------------------------------------------ file list --
    def _change_view(self):
        selection = [info.path for info in self.selected_infos()]
        current = self.iid_map.get(self.files.focus())
        mode = self.view_mode.get()
        if mode in ("Details", "List"):
            self.icon_area.pack_forget()
            self.table.configure(show="tree headings" if mode == "Details" else "tree",
                                 displaycolumns="#all" if mode == "Details" else ())
            self.table_area.pack(fill="both", expand=True)
            self.files = self.table
        else:
            self.table_area.pack_forget()
            self.icon_view.mode = mode
            self.icon_area.pack(fill="both", expand=True)
            self.files = self.icon_view
        self._render(selection, current.path if current else None)
        self.files.focus_set()

    def sort_by(self, col):
        if self.sort_col == col:
            self.sort_rev = not self.sort_rev
        else:
            self.sort_col, self.sort_rev = col, False
        self._update_headings()
        self._render()

    def _update_headings(self):
        arrow = " ▼" if self.sort_rev else " ▲"
        for index, (col, label) in enumerate(COLUMN_LABELS.items()):
            target = "#0" if col == "name" else col
            title = label + (arrow if col == self.sort_col else "")
            self.table.heading(target, text=title)
            self.sort_menu.entryconfigure(index, label=title)

    def _render(self, select=None, focus_path=None):
        if select is None:
            select = [info.path for info in self.selected_infos()]
            focused = self.iid_map.get(self.files.focus())
            focus_path = focused.path if focused else None
        q = self.search_var.get().strip().lower()
        items = [i for i in self.items if q in i.name.lower()] if q else list(self.items)
        name_key = lambda i: i.name.lower()  # noqa: E731
        keys = {
            "name": name_key,
            "type": lambda i: (i.kind.lower(), i.name.lower()),
            "size": lambda i: i.size,
            "modified": lambda i: i.modified,
        }
        dir_key = keys[self.sort_col] if self.sort_col != "size" else name_key
        dirs = sorted((i for i in items if i.is_dir), key=dir_key, reverse=self.sort_rev)
        files = sorted((i for i in items if not i.is_dir), key=keys[self.sort_col],
                       reverse=self.sort_rev)

        self.iid_map = {f"i{n}": info for n, info in enumerate(dirs + files)}
        self.key_to_iid = {_key(info.path): iid for iid, info in self.iid_map.items()}
        if self.files is self.table:
            self.table.delete(*self.table.get_children())
            for iid, info in self.iid_map.items():
                self.table.insert("", "end", iid=iid, text=info.name,
                                  image=self.icon(16, info.is_dir), values=(
                                      info.kind, "" if info.is_dir else fo.format_size(info.size),
                                      info.modified.strftime("%Y-%m-%d  %H:%M")))
        else:
            self.icon_view.set_entries(self.iid_map.items())

        iids = [self.key_to_iid[_key(p)] for p in select if _key(p) in self.key_to_iid]
        if iids:
            self.files.selection_set(iids)
        focus = self.key_to_iid.get(_key(focus_path)) if focus_path is not None else None
        if focus or iids:
            focus = focus or iids[0]
            self.files.focus(focus)
            if self.files is self.icon_view:
                self.icon_view.reveal(focus)
            else:
                self.table.see(focus)
        self._on_select()

    def selected_infos(self) -> list[fo.FileInfo]:
        return [self.iid_map[i] for i in self.files.selection() if i in self.iid_map]

    def _select_all(self, _e=None):
        self.files.selection_set(self.files.get_children())
        return "break"

    def _file_at(self, event):
        if self.files is self.icon_view:
            return self.icon_view.hit(event.x, event.y)
        return self.table.identify_row(event.y)

    def _on_click(self, event):
        row = self._file_at(event)
        if self.files is self.icon_view:
            self.icon_view.click(row, event.state)
        elif not row and self.table.identify_region(event.x, event.y) not in ("heading", "separator"):
            self.table.selection_remove(*self.table.selection())

    def _on_double_click(self, event):
        row = self._file_at(event)
        if row:
            if row not in self.files.selection():
                self.files.selection_set(row)
            self.open_selected()
            return "break"

    def _on_select(self, _e=None):
        sel = self.selected_infos()
        self._update_status()
        self._update_preview(sel)
        if not self.show_details.get():
            return
        signature = (self.cwd, len(self.items), sel)
        if signature == self._details_key:
            return
        self._details_key = signature
        v = self.detail_vars
        if len(sel) == 1:
            i = sel[0]
            v["Name"].set(i.name)
            v["Type"].set(i.kind)
            v["Modified"].set(i.modified.strftime("%Y-%m-%d %H:%M:%S"))
            v["Created"].set(i.created.strftime("%Y-%m-%d %H:%M:%S"))
            v["Permissions"].set(i.permissions)
            if i.is_dir:
                v["Size"].set("Calculating…")
                self._bg(lambda p=i.path: fo.folder_size(p),
                         lambda res, p=i.path: self._set_folder_size(p, res))
            else:
                v["Size"].set(f"{fo.format_size(i.size)}  ({i.size:,} bytes)")
        elif len(sel) > 1:
            total = sum(i.size for i in sel if not i.is_dir)
            v["Name"].set(f"{len(sel)} items selected")
            v["Type"].set("Multiple")
            v["Size"].set(f"{fo.format_size(total)} (files only)")
            for k in ("Modified", "Created", "Permissions"):
                v[k].set("—")
        else:
            v["Name"].set(self.cwd.name or str(self.cwd))
            v["Type"].set("Current folder")
            v["Size"].set(f"{len(self.items)} items")
            for k in ("Modified", "Created", "Permissions"):
                v[k].set("—")

    def _toggle_details(self):
        self._details_key = None
        if self.show_details.get():
            self.details_pane.pack(side="bottom", fill="x", padx=10, pady=8,
                                   before=self.paned)
            self._on_select()
        else:
            self.details_pane.pack_forget()

    # ---------------------------------------------------------- preview pane --
    def _build_preview_pane(self, parent):
        self.preview_pane = ttk.Frame(parent, width=self.px(248), style="Panel.TFrame", padding=8)
        self.preview_pane.pack_propagate(False)
        ttk.Label(self.preview_pane, text="Preview", style="Panel.TLabel",
                  font=self.heading_font).pack(anchor="w", pady=(0, 6))
        box = ttk.Frame(self.preview_pane, style="Panel.TFrame")
        box.pack(fill="both", expand=True)
        self.preview_text = tk.Text(box, width=1, wrap="word", state="disabled",
                                    highlightthickness=0, borderwidth=0, padx=4, pady=4)
        self._scrollable(box, self.preview_text)
        self.preview_text.bind("<Configure>", self._fit_preview_image)
        self._preview_request = None
        self._preview_timer = None

    def _toggle_preview(self):
        if self.show_preview.get():
            self.preview_pane.pack(side="right", fill="y", before=self.file_area)
        else:
            self.preview_pane.pack_forget()
        self._update_preview(self.selected_infos())

    def _size_preview_pane(self, event):
        self.preview_pane.configure(width=min(self.px(248), max(1, event.width // 3)))

    def _update_preview(self, selected):
        enabled = self.show_preview.get()
        item = selected[0] if len(selected) == 1 and not selected[0].is_dir else None
        file_key = (item.path, item.size, item.modified) if item and enabled else None
        key = (enabled, file_key)
        if key == self._preview_key:
            return
        self._preview_key = key
        self._preview_request = request = object()
        if self._preview_timer is not None:
            self.after_cancel(self._preview_timer)
            self._preview_timer = None
        if file_key is None:
            self._display_preview("message", "Select one file to preview." if enabled else "")
            return
        self._display_preview("message", "Loading preview…")

        def load():
            self._preview_timer = None
            self._bg(lambda: read_preview(item.path), display)

        def display(result):
            if self._preview_request is request:
                self._display_preview(*(result or ("message", "Preview unavailable.")))

        self._preview_timer = self.after(100, load)

    def _display_preview(self, kind, data):
        text = self.preview_text
        text.configure(state="normal")
        text.delete("1.0", "end")
        self._preview_image = self._preview_source = None
        if kind in ("png", "gif"):
            try:
                self._preview_source = tk.PhotoImage(master=self, data=data, format=kind)
                text.image_create("1.0", name="preview", image=self._preview_source)
                self._fit_preview_image()
            except tk.TclError:
                text.insert("1.0", "This image could not be previewed.")
        else:
            text.insert("1.0", data)
        text.configure(state="disabled")

    def _fit_preview_image(self, _event=None):
        source = self._preview_source
        if source is None:
            return
        text = self.preview_text
        width = max(self.px(32), text.winfo_width() - self.px(12))
        height = max(self.px(32), text.winfo_height() - self.px(12))
        ratio = max(1, (source.width() + width - 1) // width, (source.height() + height - 1) // height)
        self._preview_image = source.subsample(ratio) if ratio > 1 else source
        text.image_configure("preview", image=self._preview_image)

    def _set_folder_size(self, path, result):
        sel = self.selected_infos()
        if len(sel) == 1 and sel[0].path == path:
            if result is None:
                self.detail_vars["Size"].set("Unavailable")
            else:
                size, count = result
                self.detail_vars["Size"].set(f"{fo.format_size(size)}  ({count} files)")

    def _update_status(self, message: str | None = None):
        if message:
            self.status_var.set(message)
            return
        shown = len(self.files.get_children())
        sel = len(self.files.selection())
        text = f"{shown} item(s)"
        if sel:
            text += f"   •   {sel} selected"
        if self.clipboard:
            text += f"   •   {len(self.clipboard)} in clipboard ({self.clip_mode})"
        self.status_var.set(text)

    # ------------------------------------------------------ context menu ----
    def _show_menu(self, event):
        row = self._file_at(event)
        self.files.focus_set()
        if row and row not in self.files.selection():
            self.files.selection_set(row)
        elif not row:
            self.files.selection_remove(*self.files.selection())
        if row:
            self.files.focus(row)
        n = len(self.files.selection())
        st = lambda ok: "normal" if ok else "disabled"  # noqa: E731
        for label, ok in (("Open", n == 1), ("Cut", n > 0), ("Copy", n > 0),
                          ("Paste", bool(self.clipboard)), ("Rename", n == 1),
                          ("Delete", n > 0)):
            self.menu.entryconfigure(label, state=st(ok))
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
        return "break"

    # ----------------------------------------------------------- operations --
    def new_file(self):
        name = simpledialog.askstring("New File", "File name:", initialvalue="New File.txt",
                                      parent=self)
        if not name:
            return
        try:
            path = fo.create_file(self.cwd, name)
        except fo.FileOpError as e:
            return self._error(e)
        self.refresh(select=[path])
        self._update_status(f"Created file '{path.name}'")

    def new_folder(self):
        name = simpledialog.askstring("New Folder", "Folder name:", initialvalue="New Folder",
                                      parent=self)
        if not name:
            return
        try:
            path = fo.create_folder(self.cwd, name)
        except fo.FileOpError as e:
            return self._error(e)
        self.refresh(select=[path])
        self._update_status(f"Created folder '{path.name}'")

    def copy_selected(self):
        sel = self.selected_infos()
        if sel:
            self.clipboard, self.clip_mode = [i.path for i in sel], "copy"
            self._update_status(f"Copied {len(sel)} item(s). Open a folder and press Paste.")

    def cut_selected(self):
        sel = self.selected_infos()
        if sel:
            self.clipboard, self.clip_mode = [i.path for i in sel], "cut"
            self._update_status(f"Cut {len(sel)} item(s). Open a folder and press Paste to move.")

    def paste(self):
        if not self.clipboard:
            return
        done, errors = [], []
        for src in self.clipboard:
            try:
                if self.clip_mode == "cut":
                    done.append(fo.move_item(src, self.cwd))
                else:
                    done.append(fo.copy_item(src, self.cwd))
            except fo.FileOpError as e:
                errors.append(str(e))
        verb = "Moved" if self.clip_mode == "cut" else "Pasted"
        if self.clip_mode == "cut":
            self.clipboard, self.clip_mode = [], None
        self.refresh(select=done)
        self._update_status(f"{verb} {len(done)} item(s)")
        if errors:
            messagebox.showerror("Paste", "\n".join(errors), parent=self)

    def rename_selected(self):
        sel = self.selected_infos()
        if len(sel) != 1:
            return
        info = sel[0]
        new = simpledialog.askstring("Rename", "New name:", initialvalue=info.name, parent=self)
        if not new or new.strip() == info.name:
            return
        try:
            path = fo.rename_item(info.path, new)
        except fo.FileOpError as e:
            return self._error(e)
        self.refresh(select=[path])
        self._update_status(f"Renamed '{info.name}' to '{path.name}'")

    def delete_selected(self):
        sel = self.selected_infos()
        if not sel:
            return
        names = "\n".join(f"  • {i.name}" for i in sel[:6]) + ("\n  …" if len(sel) > 6 else "")
        if fo.TRASH_AVAILABLE:
            text = f"Move {len(sel)} item(s) to the Recycle Bin / Trash?\n\n{names}"
        else:
            text = (f"Permanently delete {len(sel)} item(s)?\n\n{names}\n\n"
                    "This cannot be undone.")
        if not messagebox.askyesno("Confirm delete", text, icon="warning", parent=self):
            return
        errors, ok = [], 0
        for i in sel:
            try:
                fo.delete_item(i.path, use_trash=True)
                ok += 1
            except fo.FileOpError as e:
                errors.append(str(e))
        self.refresh()
        self._update_status(f"Deleted {ok} item(s)")
        if errors:
            messagebox.showerror("Delete", "\n".join(errors), parent=self)

    def open_selected(self):
        sel = self.selected_infos()
        if len(sel) != 1:
            return
        info = sel[0]
        if info.is_dir:
            self.navigate(info.path)
        else:
            try:
                fo.open_default(info.path)
            except fo.FileOpError as e:
                self._error(e)

    def show_properties(self):
        sel = self.selected_infos()
        try:
            info = sel[0] if len(sel) == 1 else fo.get_info(self.cwd)
        except fo.FileOpError as e:
            return self._error(e)

        win = tk.Toplevel(self)
        win.title(f"Properties - {info.name}")
        win.transient(self)
        win.resizable(False, False)
        win.configure(bg=THEMES[self.theme_name]["panel"])
        frame = ttk.Frame(win, style="Panel.TFrame", padding=20)
        frame.pack(fill="both", expand=True)

        size_var = tk.StringVar(value="Calculating…" if info.is_dir else
                                f"{fo.format_size(info.size)}  ({info.size:,} bytes)")
        mime = "—" if info.is_dir else (mimetypes.guess_type(info.name)[0] or "Unknown")
        rows = [
            ("Name", tk.StringVar(value=info.name)),
            ("Type", tk.StringVar(value=info.kind)),
            ("MIME type", tk.StringVar(value=mime)),
            ("Location", tk.StringVar(value=str(Path(info.path).parent))),
            ("Size", size_var),
            ("Created", tk.StringVar(value=info.created.strftime("%Y-%m-%d %H:%M:%S"))),
            ("Modified", tk.StringVar(value=info.modified.strftime("%Y-%m-%d %H:%M:%S"))),
            ("Permissions", tk.StringVar(value=info.permissions)),
            ("Hidden", tk.StringVar(value="Yes" if info.is_hidden else "No")),
        ]
        for r, (label, var) in enumerate(rows):
            ttk.Label(frame, text=label, style="PanelMuted.TLabel").grid(
                row=r, column=0, sticky="nw", padx=(0, 20), pady=4)
            ttk.Label(frame, textvariable=var, style="Panel.TLabel", wraplength=380,
                      justify="left").grid(row=r, column=1, sticky="w", pady=4)
        ttk.Button(frame, text="Close", command=win.destroy).grid(
            row=len(rows), column=0, columnspan=2, pady=(14, 0), sticky="e")

        if info.is_dir:
            def done(res):
                try:
                    if res is None:
                        size_var.set("Unavailable")
                    else:
                        size_var.set(f"{fo.format_size(res[0])}  ({res[1]} files)")
                except tk.TclError:
                    pass  # window was closed
            self._bg(lambda: fo.folder_size(info.path), done)

    # ------------------------------------------------------------- helpers --
    def _error(self, err):
        self._update_status(f"Error: {err}")
        messagebox.showerror("File Manager", str(err), parent=self)

    def _bg(self, func, callback):
        """Run func() in a thread; callback(result) runs later on the Tk thread."""
        def work():
            try:
                res = func()
            except Exception:  # noqa: BLE001
                res = None
            self._q.put((callback, res))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                cb, res = self._q.get_nowait()
                cb(res)
        except queue.Empty:
            pass
        self._poll_timer = self.after(100, self._poll)

    def destroy(self):
        for timer in (self._poll_timer, self._toolbar_idle, self._preview_timer):
            if timer is not None:
                self.after_cancel(timer)
        super().destroy()


def main():
    if sys.platform.startswith("win"):
        # Initialize Windows DPI awareness before Tk measures fonts and widgets.
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    FileManagerApp().mainloop()


if __name__ == "__main__":
    main()
