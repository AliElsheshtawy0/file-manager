# File Management System (Python)

Operating Systems course project: a desktop application that works with the
operating system's file system through a clean graphical interface.

## Features
- Create, delete, copy, move (cut and paste) and rename files and folders
- File information: size, type, created / last modified date, permissions
- Folder tree sidebar, back / forward / up navigation, editable address bar
- Live search, sortable file views, and a hidden-files toggle
- Right-click context menu, keyboard shortcuts, light / dark theme
- Safe delete (Recycle Bin / Trash when `send2trash` is installed), confirmation dialogs
- Friendly error messages (permission denied, name already exists, invalid names)
- Folder sizes are calculated in a background thread to keep the UI responsive

## Run and test

Use Python 3.9 or newer with Tkinter. On Debian or Ubuntu, Tkinter is available
as the `python3-tk` package.

```sh
python app.py
python -B -m unittest discover -s tests -v
```

To enable the Recycle Bin or Trash, install the optional dependency with
`python -m pip install -r requirements.txt`. With the dependency absent, the
app asks for confirmation before deleting files permanently. The file-operation
tests use temporary directories. The UI tests require Tkinter and a display.

## View menu

Open **View** in the toolbar to switch layouts. The menu marks the active mode,
and selected items stay selected when you switch.

| Mode | Layout |
|---|---|
| Extra large icons | Grid with the largest icons and file names underneath |
| Large icons | Grid with large icons and file names underneath |
| Medium icons | Grid with smaller icons and file names underneath |
| Small icons | Compact grid with icons beside file names |
| List | Single column of icons and file names |
| Details | Table with Name, Type, Size, and Date modified columns |
| Tiles | Cards with file name, type, and size |
| Content | Full-width rows with file name, type, size, and date modified |

- **Details pane** shows selection information such as size, dates, and
  permissions below the file list. It starts enabled.
- **Preview pane** opens to the right of the file list. Select one supported file
  to see a read-only preview. It supports UTF-8 or BOM-marked UTF-16 text in
  common formats such as TXT, Markdown, CSV, JSON, and HTML, plus PNG and GIF
  images. Text previews are limited to 32 KiB. Images are limited to 4 MiB and
  2048 pixels per side. GIF previews show the first frame.
- **Show hidden files** includes hidden entries in the file list and folder sidebar.
- **Sort by** changes the ordering in any layout. In Details, you can also click
  a column heading.

## Shortcuts
| Action | Keys |
|---|---|
| Copy / Cut / Paste | Ctrl+C / Ctrl+X / Ctrl+V |
| Rename | F2 |
| Delete | Delete |
| Open | Enter or double-click |
| New file / folder | Ctrl+N / Ctrl+Shift+N |
| Back / Forward / Up | Alt+Left / Alt+Right / Alt+Up (Backspace = up) |
| Refresh | F5 |
| Address bar / Search | Ctrl+L / Ctrl+F |
| Select all files in the current view | Ctrl+A |

## Project structure
```
file-manager/
├── .gitignore
├── app.py                 # Tkinter application and entry point
├── file_ops.py            # File-system operations and metadata
├── file_views.py          # Icon, tile, and content layouts
├── file_preview.py        # Bounded, read-only preview loading
├── requirements.txt      # Optional Trash support
├── tests/
│   ├── test_file_ops.py
│   └── test_file_views.py
└── README.md
```
`file_ops.py` contains the file-management operations. The Tkinter application
calls those functions for browsing, metadata, and file actions.

## OS concepts for the report (Ch1 and Ch2)
| Feature | Python call | Underlying system call |
|---|---|---|
| Create file | `open(path, "x")` | `open` with `O_CREAT \| O_EXCL` |
| Create folder | `os.mkdir` | `mkdir` |
| Delete file | `Path.unlink` | `unlink` |
| Delete folder | `shutil.rmtree` | `unlink` / `rmdir` (recursive) |
| Rename | `os.rename` | `rename` |
| Move | `shutil.move` | `rename` (same disk) or copy + unlink |
| Copy | `shutil.copy2` / `copytree` | `open`, `read`, `write`, `close` |
| File info | `Path.stat` | `stat` |
| List folder | `os.scandir` | `getdents` / `readdir` |

Windows uses the equivalent Win32 API calls (CreateFile, DeleteFile, MoveFile, ...).

## Suggested team split (for GitHub commits)
1. `file_ops.py` create / delete / rename + tests
2. `file_ops.py` copy / move / info + tests
3. GUI: layout, file list, sidebar, navigation
4. GUI: context menu, dialogs, theme, properties window
5. Report, slides and demo video
