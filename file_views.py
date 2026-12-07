"""Tk layout and interaction for the non-tabular file views."""
import math
import tkinter as tk

import file_ops as fo

VIEW_MODES = ("Extra large icons", "Large icons", "Medium icons", "Small icons",
              "List", "Details", "Tiles", "Content")
GRID_MODES = {
    "Extra large icons": (112, 164, 2),
    "Large icons": (72, 126, 2),
    "Medium icons": (40, 100, 2),
    "Small icons": (20, 172, 1),
    "Tiles": (40, 234, 2),
    "Content": (32, 0, 3),
}


def file_icon(master, size, folder):
    """Draw a small raster icon at its final pixel dimensions."""
    image = tk.PhotoImage(master=master, width=size, height=size)

    def rect(color, x1, y1, x2, y2):
        image.put(color, to=tuple(round(size * n / 16) for n in (x1, y1, x2, y2)))

    if folder:
        rect("#996118", 1, 3, 7, 6)
        rect("#996118", 1, 5, 15, 14)
        rect("#f5bb53", 2, 6, 14, 13)
        rect("#ffe1a2", 2, 6, 14, 7)
    else:
        rect("#6484ad", 3, 1, 13, 15)
        rect("#edf4ff", 4, 2, 12, 14)
        rect("#6484ad", 6, 6, 10, 7)
        rect("#6484ad", 6, 9, 10, 10)
    return image


def fit_text(text, font, width):
    text = " ".join(text.splitlines())
    if font.measure(text) <= width:
        return text
    if font.measure("…") > width:
        return ""
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if font.measure(text[:mid] + "…") <= width:
            low = mid
        else:
            high = mid - 1
    return text[:low] + "…"


class IconView(tk.Canvas):
    """Scrollable icon and card layouts with a path-independent row ID API."""

    def __init__(self, master, app):
        super().__init__(master, highlightthickness=0, borderwidth=0, takefocus=True)
        self.app = app
        self.mode = "Medium icons"
        self.entries = {}
        self.ids = ()
        self.indices = {}
        self.selected = set()
        self.cursor = self.anchor = ""
        self.columns = self.cell_width = self.row_height = 1
        self.pending = None
        self.reveal_id = ""
        self.bind("<Configure>", lambda _e: self.reflow())
        self.bind("<FocusIn>", lambda _e: self.schedule_draw())
        self.bind("<FocusOut>", lambda _e: self.schedule_draw())
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Button-4>", lambda _e: self._scroll(-1))
        self.bind("<Button-5>", lambda _e: self._scroll(1))
        for key in ("Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next", "space"):
            self.bind(f"<{key}>", self._move_selection)

    def set_entries(self, entries):
        self.entries = dict(entries)
        self.ids = tuple(self.entries)
        self.indices = {iid: index for index, iid in enumerate(self.ids)}
        self.selected.clear()
        self.cursor = self.anchor = ""
        self.reveal_id = ""
        self.reflow()
        self.yview_moveto(0)

    def reflow(self):
        icon, cell, lines = GRID_MODES[self.mode]
        px = self.app.px
        width = max(1, self.winfo_width())
        self.columns = max(1, width // px(cell)) if cell else 1
        self.cell_width = width // self.columns
        line_height = self.app.row_font.metrics("linespace") + px(2)
        if lines == 2 and self.mode != "Tiles":
            height = px(icon + 24) + line_height
        else:
            height = max(px(icon), line_height * lines) + px(12)
        self.row_height = height
        self.configure(scrollregion=(0, 0, width, math.ceil(len(self.ids) / self.columns) * height),
                       yscrollincrement=1)
        self.schedule_draw()

    def schedule_draw(self):
        if self.pending is None:
            self.pending = self.after_idle(self._draw)

    def _draw(self):
        self.pending = None
        self.delete("entry")
        if not self.winfo_ismapped():
            return
        if self.reveal_id:
            iid, self.reveal_id = self.reveal_id, ""
            self.see(iid)
        colors = self.app.colors
        font = self.app.row_font
        bold = self.app.heading_font
        pad = self.app.px(8)
        line = font.metrics("linespace") + self.app.px(2)
        icon_size, _, _ = GRID_MODES[self.mode]
        image_size = self.app.px(icon_size)
        top = max(0, int(self.canvasy(0)) // self.row_height)
        end = int(self.canvasy(self.winfo_height())) // self.row_height + 1
        centered = self.mode in ("Extra large icons", "Large icons", "Medium icons")
        for index in range(top * self.columns, min(len(self.ids), end * self.columns)):
            iid = self.ids[index]
            info = self.entries[iid]
            row, col = divmod(index, self.columns)
            x, y = col * self.cell_width, row * self.row_height
            selected = iid in self.selected
            focused = iid == self.cursor and self.focus_get() == self
            if selected or focused:
                self.create_rectangle(x + 2, y + 2, x + self.cell_width - 2,
                                      y + self.row_height - 2, tags="entry",
                                      fill=colors["sel"] if selected else "",
                                      outline=colors["accent"] if focused else "")
            image = self.app.icon(icon_size, info.is_dir)
            if centered:
                center = x + self.cell_width // 2
                self.create_image(center, y + pad, anchor="n", image=image, tags="entry")
                self.create_text(center, y + image_size + pad * 2, anchor="n", tags="entry",
                                 text=fit_text(info.name, font, self.cell_width - pad * 2),
                                 font=font, fill=colors["fg"])
                continue

            self.create_image(x + pad, y + self.row_height // 2, anchor="w", image=image, tags="entry")
            size = fo.format_size(info.size) if not info.is_dir else ""
            meta = "  ·  ".join(part for part in (info.kind, size) if part)
            lines = [(info.name, font, colors["fg"])]
            if self.mode == "Tiles":
                lines.append((meta, font, colors["muted"]))
            elif self.mode == "Content":
                lines = [(info.name, bold, colors["fg"]), (meta, font, colors["muted"]),
                         (info.modified.strftime("Modified %Y-%m-%d %H:%M"), font, colors["muted"])]
            left = x + image_size + pad * 2
            baseline = y + (self.row_height - line * len(lines)) // 2
            for offset, (text, face, fill) in enumerate(lines):
                self.create_text(left, baseline + offset * line, anchor="nw", tags="entry",
                                 text=fit_text(text, face, x + self.cell_width - left - pad),
                                 font=face, fill=fill)

    def hit(self, x, y):
        if not (0 <= x < self.columns * self.cell_width and 0 <= y < self.winfo_height()):
            return ""
        index = int(self.canvasy(y)) // self.row_height * self.columns + x // self.cell_width
        return self.ids[index] if 0 <= index < len(self.ids) else ""

    def get_children(self):
        return self.ids

    def selection(self):
        return tuple(sorted(self.selected, key=self.indices.__getitem__))

    def selection_set(self, ids):
        updated = {ids} if isinstance(ids, str) else set(ids)
        if updated != self.selected:
            self.selected = updated
            self.schedule_draw()
            self.event_generate("<<TreeviewSelect>>", when="tail")

    def selection_remove(self, *ids):
        self.selection_set(self.selected.difference(ids))

    def focus(self, iid=None):
        if iid is None:
            return self.cursor
        self.cursor = self.anchor = iid
        self.schedule_draw()

    def see(self, iid):
        start = (self.indices[iid] // self.columns) * self.row_height
        height = self.winfo_height()
        top = self.canvasy(0)
        total = math.ceil(len(self.ids) / self.columns) * self.row_height
        if start < top or start + self.row_height > top + height:
            target = max(0, min(start, start + self.row_height - height))
            if start < top:
                target = start
            self.yview_moveto(target / total)

    def reveal(self, iid):
        self.reveal_id = iid
        self.schedule_draw()

    def click(self, iid, state):
        self.focus_set()
        if iid:
            self._choose(iid, state, toggle=True)
        else:
            self.selection_set(())

    def _choose(self, iid, state, toggle=False):
        self.cursor = iid
        if state & 0x1 and self.anchor in self.indices:
            first, last = sorted((self.indices[self.anchor], self.indices[iid]))
            self.selection_set(self.ids[first:last + 1])
        elif state & 0x4:
            if toggle:
                self.selection_set(self.selected.symmetric_difference({iid}))
                self.anchor = iid
        else:
            self.anchor = iid
            self.selection_set(iid)
        self.schedule_draw()

    def _move_selection(self, event):
        if not self.ids:
            return "break"
        current = self.indices.get(self.cursor, 0)
        page = max(1, self.winfo_height() // self.row_height) * self.columns
        offsets = {"Left": -1, "Right": 1, "Up": -self.columns, "Down": self.columns,
                   "Prior": -page, "Next": page, "space": 0}
        if event.keysym == "Home":
            target = 0
        elif event.keysym == "End":
            target = len(self.ids) - 1
        elif self.cursor not in self.indices:
            target = 0
        else:
            target = max(0, min(len(self.ids) - 1, current + offsets[event.keysym]))
        iid = self.ids[target]
        self._choose(iid, event.state, toggle=event.keysym == "space")
        self.see(iid)
        return "break"

    def _scroll(self, direction):
        self.yview_scroll(direction * self.app.px(48), "units")
        return "break"

    def _wheel(self, event):
        return self._scroll(-1 if event.delta > 0 else 1)

    def destroy(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        super().destroy()
