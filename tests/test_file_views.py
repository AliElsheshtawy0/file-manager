import base64
import os
import struct
import tempfile
import time
import unittest
import zlib
from itertools import product
from pathlib import Path
from unittest.mock import patch

from file_preview import TEXT_LIMIT, read_preview

try:
    import tkinter as tk
    from app import VIEW_MODES, FileManagerApp
    from file_views import GRID_MODES
except ImportError as error:
    if error.name not in ("tkinter", "_tkinter"):
        raise
    tk = None


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


PNG = (b"\x89PNG\r\n\x1a\n" +
       png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
       png_chunk(b"IDAT", zlib.compress(b"\0\xff\0\0")) + png_chunk(b"IEND", b""))
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


class PreviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_text_is_bounded_and_markup_is_returned_literally(self):
        path = self.root / "test.html"
        path.write_bytes(b"<script>literal</script>" + b"a" * (TEXT_LIMIT - 25) +
                         "éignored".encode("utf-8"))
        kind, data = read_preview(path)
        self.assertEqual(kind, "text")
        self.assertTrue(data.startswith("<script>literal</script>"))
        self.assertTrue(data.endswith("[Preview truncated]"))
        self.assertNotIn("ignored", data)

    def test_preview_limits_and_formats(self):
        path = self.root / "bad.txt"
        path.write_bytes(b"a\x00b")
        self.assertEqual(read_preview(path)[0], "message")
        path.write_bytes("hello".encode("utf-16"))
        self.assertEqual(read_preview(path), ("text", "hello"))
        self.assertEqual(read_preview(self.root / "unknown.exe")[0], "message")
        self.assertEqual(read_preview(self.root / "missing.txt")[0], "message")
        (self.root / "directory.txt").mkdir()
        self.assertEqual(read_preview(self.root / "directory.txt")[0], "message")

        path = self.root / "test.png"
        path.write_bytes(PNG)
        self.assertEqual(read_preview(path)[0], "png")
        path.write_bytes(PNG[:16] + struct.pack(">II", 100_000, 1) + PNG[24:])
        self.assertEqual(read_preview(path)[0], "message")
        path = self.root / "test.gif"
        path.write_bytes(GIF)
        self.assertEqual(read_preview(path)[0], "gif")
        frame = GIF.index(b"\x2c")
        path.write_bytes(GIF[:frame + 5] + struct.pack("<H", 5000) + GIF[frame + 7:])
        self.assertEqual(read_preview(path)[0], "message")


@unittest.skipIf(tk is None, "Tkinter is unavailable")
class FileViewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.folder = self.root / "A folder"
        self.folder.mkdir()
        (self.root / ".hidden folder").mkdir()
        self.file = self.root / "Agypq sample.txt"
        self.file.write_text("literal preview", encoding="utf-8")
        self.image = self.root / "image.gif"
        self.image.write_bytes(GIF)
        self.png = self.root / "image.png"
        self.png.write_bytes(PNG)
        places = patch.object(FileManagerApp, "_places", return_value=[("Home", self.root)])
        places.start()
        self.addCleanup(places.stop)
        for index in range(20):
            path = self.root / f"file {index:02d} with an intentionally long name.txt"
            path.write_text("data", encoding="utf-8")

    def make_app(self, scale=1):
        original = tk.Tk.__init__

        def initialize(root):
            original(root)
            root.tk.call("tk", "scaling", scale * 96 / 72)

        try:
            with (patch.object(tk.Tk, "__init__", initialize),
                  patch.object(Path, "home", return_value=self.root)):
                app = FileManagerApp()
        except tk.TclError as error:
            if "display name" in str(error) or "connect to display" in str(error):
                self.skipTest(str(error))
            raise
        self.addCleanup(app.destroy)
        errors = []
        app.report_callback_exception = lambda _kind, value, _trace: errors.append(value)
        self.addCleanup(lambda: self.assertEqual(errors, []))
        app.update()
        return app

    def select(self, app, *paths):
        app.files.selection_set([app.key_to_iid[os.path.normcase(str(path))] for path in paths])
        app.update()

    def test_all_eight_modes_render_and_preserve_selection_sort_and_search(self):
        app = self.make_app()
        self.select(app, self.file, self.image)
        expected = {self.file.name, self.image.name}
        dimensions = []
        for theme, mode in product(("light", "dark"), VIEW_MODES):
            with self.subTest(mode=mode, theme=theme):
                if app.theme_name != theme:
                    app.toggle_theme()
                app.view_menu.invoke(mode)
                app.update()
                self.assertEqual(app.view_mode.get(), mode)
                self.assertEqual({info.name for info in app.selected_infos()}, expected)
                self.assertTrue(app.files.winfo_ismapped())
                for binding in ("<Return>", "<BackSpace>", "<F2>", "<Delete>", "<Control-c>",
                                "<Control-x>", "<Control-v>", "<Button-3>", "<Alt-Left>"):
                    self.assertTrue(app.files.bind(binding), binding)
                if mode in GRID_MODES:
                    view = app.icon_view
                    self.assertEqual(view.mode, mode)
                    view.yview_moveto(0)
                    app.update()
                    self.assertEqual(view.hit(5, 5), view.ids[0])
                    image_item = next(i for i in view.find_withtag("entry") if view.type(i) == "image")
                    x1, y1, x2, y2 = view.bbox(image_item)
                    self.assertEqual((x2 - x1, y2 - y1), (app.px(GRID_MODES[mode][0]),) * 2)
                    dimensions.append((view.columns, view.row_height))
                    for item in view.find_withtag("entry"):
                        if view.type(item) == "text":
                            _, top, _, bottom = view.bbox(item)
                            self.assertEqual(top // view.row_height, (bottom - 1) // view.row_height)
                else:
                    self.assertIs(app.files, app.table)
                    show = tuple(map(str, app.table.cget("show")))
                    self.assertEqual("headings" in show, mode == "Details")
        self.assertEqual(len(set(dimensions)), len(GRID_MODES))
        app.sort_menu.invoke(0)
        self.assertTrue(app.sort_rev)
        self.assertEqual({info.name for info in app.selected_infos()}, expected)
        app.search_var.set("AGYPQ")
        self.assertEqual([info.name for info in app.selected_infos()], [self.file.name])
        self.assertEqual(len(app.files.get_children()), 1)

    def test_theme_and_dpi_metrics_at_narrow_and_wide_sizes(self):
        for scale in (1, 1.25, 1.5, 2):
            with self.subTest(scale=scale):
                app = self.make_app(scale)
                self.assertAlmostEqual(app.scale, scale, delta=0.04)
                for theme in ("light", "dark"):
                    if app.theme_name != theme:
                        app.toggle_theme()
                    for width in (app.minsize()[0], min(app.winfo_screenwidth(), app.px(1150))):
                        with self.subTest(theme=theme, width=width):
                            app.geometry(f"{width}x{max(app.minsize()[1], 530)}")
                            app.update()
                            for tree in (app.sidebar, app.table):
                                iid = tree.get_children()[0]
                                _, y, _, height = tree.bbox(iid)
                                self.assertGreaterEqual(height, max(app.row_font.metrics("linespace"),
                                                                   app.icon(16, True).height()) + app.px(8))
                                self.assertEqual(tree.identify_region(10, y + height // 2), "tree")
                            _, heading_y, _, _ = app.table.bbox(app.table.get_children()[0])
                            self.assertGreaterEqual(heading_y, app.heading_font.metrics("linespace") + app.px(5))
                            for col in ("#0", "type", "size", "modified"):
                                self.assertGreater(app.table.column(col, "width"),
                                                   app.heading_font.measure(app.table.heading(col, "text")))
                            self.assertEqual(app.style.lookup("Treeview", "background"), app.colors["panel"])
                            bar = app.btn_theme.master.master
                            for group in bar.winfo_children():
                                self.assertTrue(group.winfo_ismapped())
                                self.assertLessEqual(group.winfo_x() + group.winfo_width(), bar.winfo_width())
                    app.view_menu.invoke("Small icons")
                    app.update()
                    wide = app.icon_view.columns
                    app.geometry(f"{app.minsize()[0]}x{max(app.minsize()[1], 530)}")
                    app.update()
                    self.assertLessEqual(app.icon_view.columns, wide)
                    self.assertEqual(app.icon_view.cget("background"), app.colors["panel"])
                    app.view_menu.invoke("Details")
                    app.update()
                app.withdraw()

    def test_panes_and_hidden_files(self):
        app = self.make_app()
        app.view_menu.invoke("Details pane")
        app.update()
        self.assertFalse(app.details_pane.winfo_ismapped())
        app.view_menu.invoke("Details pane")
        app.update()
        self.assertTrue(app.details_pane.winfo_ismapped())
        home = app.sidebar.get_children()[0]
        app.sidebar.item(home, open=True)
        app._load_side_children(home)
        self.assertNotIn(".hidden folder", {info.name for info in app.items})
        app.view_menu.invoke("Show hidden files")
        self.assertIn(".hidden folder", {info.name for info in app.items})
        self.assertIn(".hidden folder", {app.sidebar.item(iid, "text")
                                        for iid in app.sidebar.get_children(app.sidebar.get_children()[0])})
        app.view_menu.invoke("Show hidden files")
        self.assertNotIn(".hidden folder", {info.name for info in app.items})

        self.select(app, self.file)
        app.view_menu.invoke("Preview pane")
        self.wait_for_preview(app, lambda: "literal preview" in app.preview_text.get("1.0", "end"))
        self.select(app, self.image)
        self.wait_for_preview(app, lambda: app._preview_image is not None)
        self.select(app, self.png)
        self.wait_for_preview(app, lambda: app._preview_image is not None)
        app.geometry(f"{app.minsize()[0]}x{app.minsize()[1]}")
        app.update()
        self.assertIsNotNone(app._preview_image)
        app.view_menu.invoke("Preview pane")
        app.update()
        self.assertFalse(app.preview_pane.winfo_ismapped())
        self.assertIsNone(app._preview_image)

    def wait_for_preview(self, app, ready):
        deadline = time.monotonic() + 3
        while not ready() and time.monotonic() < deadline:
            app.update()
            time.sleep(0.01)
        self.assertTrue(ready(), app.preview_text.get("1.0", "end"))

    def test_file_actions_use_selection_in_multiple_layouts(self):
        app = self.make_app()
        app.view_menu.invoke("Tiles")
        self.select(app, self.file)
        app.copy_selected()
        self.select(app, self.folder)
        app.open_selected()
        self.assertEqual(app.cwd, self.folder)
        app.view_menu.invoke("List")
        app.paste()
        copy = self.folder / self.file.name
        self.assertTrue(copy.is_file())
        app.view_menu.invoke("Content")
        with patch("app.simpledialog.askstring", return_value="renamed.txt"):
            app.rename_selected()
        renamed = self.folder / "renamed.txt"
        self.assertTrue(renamed.is_file())
        app.cut_selected()
        app.go_back()
        app.view_menu.invoke("Large icons")
        app.paste()
        moved = self.root / renamed.name
        self.assertTrue(moved.is_file())
        self.assertFalse(renamed.exists())
        with patch("app.fo.open_default") as open_file:
            app.open_selected()
            open_file.assert_called_once_with(str(moved))
        with (patch("app.messagebox.askyesno", return_value=True),
              patch("app.fo.TRASH_AVAILABLE", False)):
            app.delete_selected()
        self.assertFalse(moved.exists())
