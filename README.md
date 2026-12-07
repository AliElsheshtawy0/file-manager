# File Management System (Python)

Operating Systems course project: a desktop application that works with the
operating system's file system through a clean graphical interface.

## Features
- Create, delete, copy, move (cut and paste) and rename files and folders
- File information: size, type, created / last modified date, permissions
- Folder tree sidebar, back / forward / up navigation, editable address bar
- Live search filter, click-to-sort columns, show / hide hidden files
- Right-click context menu, keyboard shortcuts, light / dark theme
- Safe delete (Recycle Bin / Trash when `send2trash` is installed), confirmation dialogs
- Friendly error messages (permission denied, name already exists, invalid names)
- Folder sizes are calculated in a background thread so the UI never freezes

## Run
```bash
python app.py                  # Python 3.9+ ; Tkinter ships with Python
pip install send2trash         # optional: delete to Recycle Bin / Trash
python -m unittest discover -s tests -v   # run the tests
```
On Linux you may need: `sudo apt install python3-tk`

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

## Project structure
```
file-manager/
├── app.py            # GUI (Tkinter / ttk)
├── file_ops.py       # file-system logic, no GUI code
├── tests/test_file_ops.py
├── requirements.txt
└── README.md
```
`file_ops.py` is the "OS layer" and `app.py` only calls it, which keeps the
design clean and easy to explain in the report.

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
