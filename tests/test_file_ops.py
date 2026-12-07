import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import file_ops as fo  # noqa: E402


class FileOpsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_create_file_and_folder(self):
        f = fo.create_file(self.root, "a.txt")
        d = fo.create_folder(self.root, "docs")
        self.assertTrue(f.is_file())
        self.assertTrue(d.is_dir())

    def test_duplicate_name_rejected(self):
        fo.create_file(self.root, "a.txt")
        with self.assertRaises(fo.FileOpError):
            fo.create_file(self.root, "a.txt")

    def test_invalid_names(self):
        for bad in ("", "  ", "a/b", "a:b", "..", "x*y"):
            with self.assertRaises(fo.FileOpError):
                fo.validate_name(bad)

    def test_rename(self):
        f = fo.create_file(self.root, "old.txt")
        new = fo.rename_item(f, "new.txt")
        self.assertTrue(new.exists())
        self.assertFalse(f.exists())

    def test_rename_conflict(self):
        fo.create_file(self.root, "a.txt")
        b = fo.create_file(self.root, "b.txt")
        with self.assertRaises(fo.FileOpError):
            fo.rename_item(b, "a.txt")

    def test_copy_file_gets_unique_name(self):
        f = fo.create_file(self.root, "a.txt")
        f.write_text("hello")
        c1 = fo.copy_item(f, self.root)
        c2 = fo.copy_item(f, self.root)
        self.assertEqual(c1.name, "a - Copy.txt")
        self.assertEqual(c2.name, "a - Copy (2).txt")
        self.assertEqual(c1.read_text(), "hello")

    def test_copy_folder_recursive(self):
        d = fo.create_folder(self.root, "src")
        (d / "x.txt").write_text("x")
        dest = fo.create_folder(self.root, "dest")
        out = fo.copy_item(d, dest)
        self.assertTrue((out / "x.txt").exists())

    def test_copy_folder_into_itself_rejected(self):
        d = fo.create_folder(self.root, "src")
        inner = fo.create_folder(d, "inner")
        with self.assertRaises(fo.FileOpError):
            fo.copy_item(d, inner)

    def test_move(self):
        f = fo.create_file(self.root, "a.txt")
        dest = fo.create_folder(self.root, "dest")
        out = fo.move_item(f, dest)
        self.assertTrue(out.exists())
        self.assertFalse(f.exists())

    def test_move_conflict(self):
        f = fo.create_file(self.root, "a.txt")
        dest = fo.create_folder(self.root, "dest")
        fo.create_file(dest, "a.txt")
        with self.assertRaises(fo.FileOpError):
            fo.move_item(f, dest)

    def test_delete_file_and_folder(self):
        f = fo.create_file(self.root, "a.txt")
        d = fo.create_folder(self.root, "d")
        (d / "inner.txt").write_text("x")
        fo.delete_item(f, use_trash=False)
        fo.delete_item(d, use_trash=False)
        self.assertFalse(f.exists())
        self.assertFalse(d.exists())

    def test_info_and_listing(self):
        f = fo.create_file(self.root, "a.txt")
        f.write_text("12345")
        (self.root / ".secret").write_text("x")
        info = fo.get_info(f)
        self.assertEqual(info.size, 5)
        self.assertEqual(info.kind, "TXT File")
        names = {i.name for i in fo.list_dir(self.root)}
        self.assertNotIn(".secret", names)
        names_all = {i.name for i in fo.list_dir(self.root, show_hidden=True)}
        self.assertIn(".secret", names_all)

    def test_folder_size(self):
        d = fo.create_folder(self.root, "d")
        (d / "a").write_bytes(b"x" * 100)
        (d / "b").write_bytes(b"x" * 50)
        self.assertEqual(fo.folder_size(d), (150, 2))

    def test_format_size(self):
        self.assertEqual(fo.format_size(0), "0 B")
        self.assertEqual(fo.format_size(1536), "1.5 KB")
        self.assertEqual(fo.format_size(5 * 1024 ** 2), "5.0 MB")


if __name__ == "__main__":
    unittest.main()
