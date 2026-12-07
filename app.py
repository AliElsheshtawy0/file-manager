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

THEMES = {
    "light": dict(bg="#f3f4f8", panel="#ffffff", fg="#1f2430", muted="#6b7280",
                  accent="#3b82f6", accent_dark="#2563eb", sel="#dbeafe", border="#e2e5ec"),
    "dark": dict(bg="#1b1e26", panel="#242833", fg="#e6e8ee", muted="#9aa3b2",
                 accent="#4f8ef7", accent_dark="#3b79e0", sel="#34405c", border="#363c4b"),
}
DETAIL_FIELDS = ["Name", "Type", "Size", "Modified", "Created", "Permissions"]


def _key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


class FileManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("File Manager")
        self.geometry("1150x720")
        self.minsize(900, 520)

        self.style = ttk.Style(self)
        self.theme_name = "light"
        self.base_font = tkfont.nametofont("TkDefaultFont").actual("family")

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
        self.address_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")
        self.detail_vars = {k: tk.StringVar(value="—") for k in DETAIL_FIELDS}

        self._q: queue.Queue = queue.Queue()
        self.side_paths: dict[str, str] = {}
        self.dummy_nodes: set[str] = set()

        self._build_menu()
        self._build_ui()
        self._bind_keys()
        self.apply_theme()
        self.navigate(Path.home())
        self._poll()

    # ------------------------------------------------------------------ UI --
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
        top = ttk.Frame(self, padding=(10, 10, 10, 6))
        top.pack(fill="x")
        self.btn_back = ttk.Button(top, text="◀", width=3, command=self.go_back)
        self.btn_fwd = ttk.Button(top, text="▶", width=3, command=self.go_forward)
        self.btn_up = ttk.Button(top, text="▲", width=3, command=self.go_up)
        self.btn_refresh = ttk.Button(top, text="⟳", width=3, command=self.refresh)
        for b in (self.btn_back, self.btn_fwd, self.btn_up, self.btn_refresh):
            b.pack(side="left", padx=(0, 4))
        self.address_entry = ttk.Entry(top, textvariable=self.address_var)
        self.address_entry.pack(side="left", fill="x", expand=True, padx=8)
        self.address_entry.bind("<Return>", self._on_address_enter)
        ttk.Label(top, text="🔍").pack(side="left")
        self.search_entry = ttk.Entry(top, textvariable=self.search_var, width=24)
        self.search_entry.pack(side="left", padx=(4, 0))
        self.search_var.trace_add("write", lambda *_: self._render())

        # Action row -------------------------------------------------------
        bar = ttk.Frame(self, padding=(10, 0, 10, 8))
        bar.pack(fill="x")

        def btn(text, cmd, style="TButton"):
            b = ttk.Button(bar, text=text, command=cmd, style=style)
            b.pack(side="left", padx=(0, 6))
            return b

        def sep():
            ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)

        btn("＋ New File", self.new_file, "Accent.TButton")
        btn("📁 New Folder", self.new_folder, "Accent.TButton")
        sep()
        btn("Copy", self.copy_selected)
        btn("Cut", self.cut_selected)
        btn("Paste", self.paste)
        sep()
        btn("Rename", self.rename_selected)
        btn("Delete", self.delete_selected)
        btn("Open", self.open_selected)
        self.btn_theme = ttk.Button(bar, text="🌙 Dark", command=self.toggle_theme)
        self.btn_theme.pack(side="right")
        ttk.Checkbutton(bar, text="Show hidden", variable=self.show_hidden,
                        command=self.refresh).pack(side="right", padx=12)

        # Bottom bars (packed before the expanding area) --------------------
        ttk.Label(self, textvariable=self.status_var, style="Status.TLabel",
                  anchor="w").pack(side="bottom", fill="x")
        det = ttk.Frame(self, style="Panel.TFrame", padding=(14, 10))
        det.pack(side="bottom", fill="x", padx=10, pady=(8, 8))
        for i, key in enumerate(DETAIL_FIELDS):
            r, c = divmod(i, 3)
            ttk.Label(det, text=key.upper(), style="PanelMuted.TLabel").grid(
                row=r * 2, column=c, sticky="w", padx=(0, 24))
            ttk.Label(det, textvariable=self.detail_vars[key], style="Panel.TLabel").grid(
                row=r * 2 + 1, column=c, sticky="w", padx=(0, 24), pady=(0, 6))
            det.columnconfigure(c, weight=1, uniform="d")

        # Main area --------------------------------------------------------
        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10)

        side = ttk.Frame(paned, style="Panel.TFrame")
        self.sidebar = ttk.Treeview(side, show="tree", selectmode="browse")
        sb1 = ttk.Scrollbar(side, orient="vertical", command=self.sidebar.yview)
        self.sidebar.configure(yscrollcommand=sb1.set)
        self.sidebar.pack(side="left", fill="both", expand=True)
        sb1.pack(side="right", fill="y")
        paned.add(side, weight=1)
        self._populate_sidebar()
        self.sidebar.bind("<<TreeviewOpen>>", self._on_side_open)
        self.sidebar.bind("<<TreeviewSelect>>", self._on_side_select)

        main = ttk.Frame(paned, style="Panel.TFrame")
        cols = ("type", "size", "modified")
        self.files = ttk.Treeview(main, columns=cols, selectmode="extended")
        self.files.heading("#0", text="Name", anchor="w", command=lambda: self.sort_by("name"))
        self.files.heading("type", text="Type", anchor="w", command=lambda: self.sort_by("type"))
        self.files.heading("size", text="Size", anchor="e", command=lambda: self.sort_by("size"))
        self.files.heading("modified", text="Date modified", anchor="w",
                           command=lambda: self.sort_by("modified"))
        self.files.column("#0", width=380, stretch=True)
        self.files.column("type", width=130, stretch=False)
        self.files.column("size", width=100, stretch=False, anchor="e")
        self.files.column("modified", width=160, stretch=False)
        sb2 = ttk.Scrollbar(main, orient="vertical", command=self.files.yview)
        self.files.configure(yscrollcommand=sb2.set)
        self.files.pack(side="left", fill="both", expand=True)
        sb2.pack(side="right", fill="y")
        paned.add(main, weight=4)
        self._update_headings()

        self.files.bind("<<TreeviewSelect>>", self._on_select)
        self.files.bind("<Double-1>", self._on_double_click)
        self.files.bind("<Button-1>", self._on_click)
        self.files.bind("<Button-3>", self._show_menu)
        if sys.platform == "darwin":
            self.files.bind("<Button-2>", self._show_menu)
            self.files.bind("<Control-Button-1>", self._show_menu)

    def _bind_keys(self):
        mods = ["Control"] + (["Command"] if sys.platform == "darwin" else [])
        for mod in mods:
            for ch, fn in (("c", self.copy_selected), ("x", self.cut_selected), ("v", self.paste)):
                for k in (ch, ch.upper()):
                    self.files.bind(f"<{mod}-{k}>", lambda e, f=fn: (f(), "break")[1])
            self.files.bind(f"<{mod}-a>", self._select_all)
            self.files.bind(f"<{mod}-A>", self._select_all)
            self.bind(f"<{mod}-l>", lambda e: (self.address_entry.focus_set(), "break")[1])
            self.bind(f"<{mod}-f>", lambda e: (self.search_entry.focus_set(), "break")[1])
            self.bind(f"<{mod}-n>", lambda e: (self.new_file(), "break")[1])
            self.bind(f"<{mod}-Shift-N>", lambda e: (self.new_folder(), "break")[1])
        self.files.bind("<Delete>", lambda e: self.delete_selected())
        self.files.bind("<F2>", lambda e: self.rename_selected())
        self.files.bind("<Return>", lambda e: self.open_selected())
        self.files.bind("<BackSpace>", lambda e: self.go_up())
        self.bind("<F5>", lambda e: self.refresh())
        self.bind("<Alt-Left>", lambda e: self.go_back())
        self.bind("<Alt-Right>", lambda e: self.go_forward())
        self.bind("<Alt-Up>", lambda e: self.go_up())

    # --------------------------------------------------------------- theme --
    def apply_theme(self):
        c = THEMES[self.theme_name]
        s = self.style
        s.theme_use("clam")
        f, fb = (self.base_font, 10), (self.base_font, 10, "bold")
        self.configure(bg=c["bg"])
        s.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["panel"],
                    bordercolor=c["border"], font=f)
        s.configure("TFrame", background=c["bg"])
        s.configure("Panel.TFrame", background=c["panel"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure("Panel.TLabel", background=c["panel"], foreground=c["fg"])
        s.configure("PanelMuted.TLabel", background=c["panel"], foreground=c["muted"],
                    font=(self.base_font, 8, "bold"))
        s.configure("Status.TLabel", background=c["panel"], foreground=c["muted"], padding=(12, 5))
        s.configure("TButton", padding=(10, 5), background=c["panel"], foreground=c["fg"],
                    bordercolor=c["border"], focuscolor=c["panel"], relief="flat")
        s.map("TButton", background=[("active", c["sel"]), ("disabled", c["bg"])],
              foreground=[("disabled", c["muted"])])
        s.configure("Accent.TButton", background=c["accent"], foreground="#ffffff",
                    bordercolor=c["accent"], font=fb)
        s.map("Accent.TButton", background=[("active", c["accent_dark"])])
        s.configure("Treeview", background=c["panel"], fieldbackground=c["panel"],
                    foreground=c["fg"], rowheight=28, borderwidth=0)
        s.map("Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["fg"])])
        s.configure("Treeview.Heading", background=c["bg"], foreground=c["fg"], relief="flat",
                    font=fb, padding=6)
        s.map("Treeview.Heading", background=[("active", c["sel"])])
        s.configure("TEntry", fieldbackground=c["panel"], foreground=c["fg"], padding=5,
                    insertcolor=c["fg"], bordercolor=c["border"])
        s.configure("TCheckbutton", background=c["bg"], foreground=c["fg"])
        s.map("TCheckbutton", background=[("active", c["bg"])])
        s.configure("TSeparator", background=c["border"])
        s.configure("TPanedwindow", background=c["bg"])
        s.configure("Vertical.TScrollbar", background=c["bg"], troughcolor=c["panel"],
                    bordercolor=c["panel"], arrowcolor=c["muted"])
        self.menu.configure(bg=c["panel"], fg=c["fg"], activebackground=c["sel"],
                            activeforeground=c["fg"], bd=0)
        self.btn_theme.configure(text="☀ Light" if self.theme_name == "dark" else "🌙 Dark")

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
        self.cwd = p
        if push:
            del self.history[self.hist_idx + 1:]
            self.history.append(p)
            self.hist_idx = len(self.history) - 1
        self.items = items
        self.address_var.set(str(p))
        self.search_var.set("")
        self._render()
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
        places = [("🏠 Home", home)]
        for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"):
            if (home / n).is_dir():
                places.append((f"📁 {n}", home / n))
        if os.name == "nt":
            import string
            for d in string.ascii_uppercase:
                if os.path.exists(f"{d}:\\"):
                    places.append((f"💽 {d}:", Path(f"{d}:\\")))
        else:
            places.append(("💽 Root (/)", Path("/")))
        return places

    def _add_side_node(self, parent, text, path):
        node = self.sidebar.insert(parent, "end", text=text)
        self.side_paths[node] = str(path)
        dummy = self.sidebar.insert(node, "end", text="…")
        self.dummy_nodes.add(dummy)
        return node

    def _populate_sidebar(self):
        for label, path in self._places():
            self._add_side_node("", label, path)

    def _on_side_open(self, _e=None):
        node = self.sidebar.focus()
        kids = self.sidebar.get_children(node)
        if len(kids) == 1 and kids[0] in self.dummy_nodes:
            self.sidebar.delete(kids[0])
            self.dummy_nodes.discard(kids[0])
            try:
                with os.scandir(self.side_paths[node]) as it:
                    dirs = []
                    for e in it:
                        try:
                            if e.is_dir() and not e.name.startswith("."):
                                dirs.append(e)
                        except OSError:
                            pass
            except OSError:
                return
            for e in sorted(dirs, key=lambda x: x.name.lower()):
                self._add_side_node(node, f"📁 {e.name}", e.path)

    def _on_side_select(self, _e=None):
        sel = self.sidebar.selection()
        if sel:
            path = self.side_paths.get(sel[0])
            if path and _key(path) != _key(self.cwd):
                self.navigate(path)

    # ------------------------------------------------------------ file list --
    def sort_by(self, col):
        if self.sort_col == col:
            self.sort_rev = not self.sort_rev
        else:
            self.sort_col, self.sort_rev = col, False
        self._update_headings()
        self._render()

    def _update_headings(self):
        names = {"name": "Name", "type": "Type", "size": "Size", "modified": "Date modified"}
        arrow = " ▼" if self.sort_rev else " ▲"
        for col, label in names.items():
            target = "#0" if col == "name" else col
            self.files.heading(target, text=label + (arrow if col == self.sort_col else ""))

    def _render(self, select=None):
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

        self.files.delete(*self.files.get_children())
        self.iid_map.clear()
        self.key_to_iid.clear()
        for n, info in enumerate(dirs + files):
            iid = f"i{n}"
            icon = "📁" if info.is_dir else "📄"
            self.files.insert("", "end", iid=iid, text=f" {icon}  {info.name}", values=(
                info.kind,
                "" if info.is_dir else fo.format_size(info.size),
                info.modified.strftime("%Y-%m-%d  %H:%M"),
            ))
            self.iid_map[iid] = info
            self.key_to_iid[_key(info.path)] = iid

        if select:
            iids = [self.key_to_iid[_key(p)] for p in select if _key(p) in self.key_to_iid]
            if iids:
                self.files.selection_set(iids)
                self.files.see(iids[0])
        self._on_select()

    def selected_infos(self) -> list[fo.FileInfo]:
        return [self.iid_map[i] for i in self.files.selection() if i in self.iid_map]

    def _select_all(self, _e=None):
        self.files.selection_set(self.files.get_children())
        return "break"

    def _on_click(self, event):
        if not self.files.identify_row(event.y) and self.files.identify_region(event.x, event.y) != "heading":
            self.files.selection_remove(*self.files.selection())

    def _on_double_click(self, event):
        if self.files.identify_row(event.y):
            self.open_selected()

    def _on_select(self, _e=None):
        sel = self.selected_infos()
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
        self._update_status()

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
        row = self.files.identify_row(event.y)
        if row and row not in self.files.selection():
            self.files.selection_set(row)
        elif not row:
            self.files.selection_remove(*self.files.selection())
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
        self.after(100, self._poll)


def main():
    if sys.platform.startswith("win"):
        try:  # crisp text on high-DPI Windows screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    FileManagerApp().mainloop()


if __name__ == "__main__":
    main()
