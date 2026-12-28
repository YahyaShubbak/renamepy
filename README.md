# RenameFiles - Advanced Photo Renaming Tool

A powerful and user-friendly PyQt6 application for batch renaming image files with EXIF data integration.

![File Renamer](https://img.shields.io/badge/Python-3.10+-blue.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

## ✨ Features

### 🖼️ **Smart Image Processing**
- **EXIF Data Extraction**: Automatic camera model, lens, and date detection
- **RAW File Support**: Works with CR2, NEF, ARW, DNG, and more
- **ExifTool Integration**: Professional-grade metadata extraction using the excellent https://exiftool.org/

### 🎯 **Flexible Naming System**
- **Interactive Preview**: Drag & drop components to customize filename order; the example is computed by the same code that renames, so it always matches the result
- **Multiple Date Formats**: YYYY-MM-DD, DD-MM-YYYY, YYYYMMDD, and more
- **Custom Prefixes**: Add camera identifiers (e.g., A7R3, D850)
- **Additional Fields**: Project names, locations, events
- **Sequential Numbering**: Automatic counter with collision detection

### 🔧 **Advanced Options**
- **Subdirectory Support**: Recursive folder scanning
- **File Safety**: Access validation and conflict resolution
- **Undo Functionality**: Restore original filenames, timestamps and EXIF dates — even after a crash or restart (undo journal)
- **Sidecar Files**: `.xmp`, `.pp3`, `.dop`, `.aae`, `.thm` are renamed together with their photo
- **Batch Processing**: Batched ExifTool calls; handles thousands of files
- **Themes**: Light, Dark, or follow the system (including dark mode)

### 🚀 **User Experience**
- **Drag & Drop Interface**: Easy file selection
- **Review Table**: Every old → new name is shown for confirmation before anything changes
- **Progress & Cancel**: Progress dialog; renames can be cancelled between files
- **Error Handling**: Detailed failure reports
- **Tooltips & Help**: Built-in guidance system

## 🖥️ Screenshots

| Light | Dark |
|---|---|
| ![Main window, light theme](docs/screenshots/main-light.png) | ![Main window, dark theme](docs/screenshots/main-dark.png) |

**Review before renaming** – every old → new name, sidecar files and name conflicts (orange) at a glance:

![Review dialog](docs/screenshots/review-dialog.png)

## 📋 Requirements

- **Windows 10 or newer, macOS 14 or newer, or Linux** (glibc 2.34 or newer, e.g. Ubuntu 22.04)
- About 500 MB of disk space (Python included)

You do not need to install Python, PyQt6 or PyExifTool yourself: the launcher does that, in a folder of its own.

## 🚀 Installation

Get the program with `git clone https://github.com/YahyaShubbak/renamepy.git`, or on GitHub with
**Code → Download ZIP** and extract it. Then:

- **Windows:** double-click `run.bat`
- **Linux:** double-click `run.sh`, or start `./run.sh` in a terminal
- **macOS:** start `./run.sh` in a terminal the first time; it offers an icon for the desktop

The same file installs, starts, updates and uninstalls RenamePy. It asks before every step; Enter takes the
answer in capital letters. It uses [uv](https://docs.astral.sh/uv/), which it offers to install if it is missing.

| Command | |
|---|---|
| `./run.sh` | install; later a menu: start, update, settings, uninstall |
| `./run.sh --start` | start without the menu |
| `./run.sh --update` | look for a new version of RenamePy and of its packages; if they do not work, the old ones come back |
| `./run.sh --install` | repair the installation |
| `./run.sh --uninstall` | remove it, but keep your settings and the undo data |
| `--yes` after `--install`, `--update` or `--uninstall` | ask nothing, take the default answers |

On Windows, write `run.bat` instead of `./run.sh`.

### ExifTool (required for EXIF data)

Without [ExifTool](https://exiftool.org), RenamePy can only use the dates of the files.

- **Windows:** the installer offers to download it into the program folder and compares it with the SHA-256
  checksum from exiftool.org. You can do that later as well: `run.bat`, then **Settings**. To do it by hand,
  extract the ZIP from exiftool.org into the program folder; no renaming is necessary.
- **Linux (pacman, apt, dnf) and macOS with Homebrew:** the installer offers the package of your system, as well
  as the libraries Qt needs.
- **openSUSE:** `sudo zypper install exiftool libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0`

### Coming from the old installer (`install.sh`, `install.bat`)

Get the new version and start `run.sh` or `run.bat`. Your settings and the undo data stay, the old icon is replaced,
and on Windows you are asked whether the old `renamepy` folder may go.

- If `git pull` complains about `activate_env.bat`, which the old installer has changed, run
  `git checkout activate_env.bat` first.
- A conda environment is not used any more. To remove it: `conda env remove -n renamepy`

### What stays after uninstalling

- **Undo data** (`pending_undo.json`): `%APPDATA%\FileRenamer\File Renamer` on Windows,
  `~/.local/share/FileRenamer/File Renamer` on Linux, `~/Library/Application Support/FileRenamer/File Renamer`
  on macOS (or `~/.renamepy` as a fallback). Delete it only when you no longer need to undo a rename.
- **Settings:** the registry key `HKCU\Software\RenamePy\FileRenamer` on Windows,
  `~/.config/RenamePy/FileRenamer.conf` on Linux, `~/Library/Preferences/com.renamepy.FileRenamer.plist` on macOS.
- **uv, ExifTool and other packages of your system**, because other programs may use them.

## 📖 Usage Guide

### Basic Workflow
1. **Select Files**: Use buttons or drag & drop (files already in the list are skipped)
2. **Configure Settings**: Set date format, prefixes, etc.
3. **Preview Results**: Check the interactive preview
4. **Customize Order**: Drag components to reorder
5. **Rename Files**: Click the rename button, review the table of old → new names, confirm
6. **Undo if Needed**: Use the restore function (also works after restarting the app); **Tools → Forget Undo Data…** once you are happy

### Advanced Features

#### Custom Filename Order
Drag components in the Interactive Preview to customize order:
- Date → Camera Prefix → Additional → Camera Model → Lens → Number

#### Date Format Options
- `YYYY-MM-DD`: 2025-07-25
- `YYYYMMDD`: 20250725
- `DD-MM-YYYY`: 25-07-2025
- `MM_DD_YYYY`: 07_25_2025

#### Separator Options
- **Dash (--)**: `2025-07-25-A7R3-vacation-001.jpg`
- **Underscore (_)**: `2025_07_25_A7R3_vacation_001.jpg`
- **None**: `20250725A7R3vacation001.jpg`

### Safety Features
- **File Access Validation**: Checks before renaming
- **Path Length Validation**: Prevents Windows path issues
- **Collision Detection**: Handles duplicate names
- **Undo Functionality**: Restore original names
- **Error Reporting**: Detailed failure information

## 🔧 Configuration

### EXIF Method
1. **ExifTool** (required) - Best performance and compatibility
2. **File timestamps** (fallback when ExifTool unavailable)

### Supported File Formats
- **JPEG**: .jpg, .jpeg
- **RAW Files**: .cr2, .cr3, .nef, .arw, .dng, .orf, .rw2, .raf, .pef, .srw and more
- **HEIF / modern formats**: .heic, .heif, .avif, .webp
- **TIFF**: .tif, .tiff
- **Others**: .png, .bmp, .gif
- **Videos**: .mp4, .mov, .m4v, .mts, .avi, .mkv and more (date from QuickTime metadata)

Folder scans skip hidden folders, NAS thumbnail folders (e.g. Synology `@eaDir`) and macOS `._*` resource-fork files.

### Undo and Safety
- Nothing is renamed before you confirm the full list of old → new names; a running rename can be cancelled between files.
- Renames never overwrite an existing file; name conflicts get `(1)`, `(2)` suffixes (sidecar files are never suffixed – if their name is taken they are left alone).
- Before any file is renamed or its timestamps/EXIF dates are changed, the original values are written to an undo journal in the per-user app-data folder. After a crash or restart, **Restore** can still undo the operation.
- Repeating a timestamp sync or EXIF time shift keeps the backup of the *original* values.
- Only successfully restored entries are removed from the journal; **Tools → Forget Undo Data…** discards everything once you are happy with the result.
- **Save original filename to metadata** stores the name in the standard XMP tag `PreservedFileName` (only if not already set; this modifies the files, including RAW files). Names read back from file metadata are validated before a restore: only plain file names in the same folder with the same extension are accepted, and you see the full list before anything is renamed.

## 🐛 Troubleshooting

### Common Issues

**Q: "No EXIF support available" message, or ExifTool not detected**
A: See [ExifTool](#exiftool-required-for-exif-data). The application looks for it in this order:
   1. Subfolders of the program folder whose name starts with "exiftool" (newest version first)
   2. System PATH
   3. `C:\exiftool` and `C:\Program Files\exiftool`

**Q: The program does not start**
A: Start `run.bat` or `./run.sh` in a terminal to see the messages. With `--install`, everything is installed
   again. For more details, set `RENAMEPY_LOG_LEVEL=DEBUG`.

**Q: Files not renaming**
A: Check file permissions and ensure files aren't locked by other programs

**Q: RAW files not supported**
A: Install ExifTool for full RAW format support

**Q: Dark theme issues**
A: Try switching to Light theme in the dropdown menu

### Performance Tips
- Process files in smaller batches for very large collections
- Use ExifTool for better performance with RAW files
- Close other applications when processing many files

## 🤝 Contributing

Contributions are welcome! Please feel free to submit issues and pull requests.

### Development Setup
```bash
git clone https://github.com/YahyaShubbak/renamepy.git
cd renamepy
uv sync
# Static checks (syntax errors, undefined names, unused imports/variables)
uv run ruff check modules scripts RenameFiles.py Tests
# Run tests (headless; tests against a real ExifTool run if one is installed)
QT_QPA_PLATFORM=offscreen uv run pytest
```

### Reporting Issues
Please include:
- Operating system
- Error messages and logs
- Steps to reproduce the issue
- Sample files (if applicable)

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- **ExifTool** by Phil Harvey - Excellent metadata extraction
- **PyQt6** - Powerful GUI framework
- **Python Community** - For the amazing ecosystem

## 📞 Support

- **Issues**: [GitHub Issues](https://github.com/YahyaShubbak/renamepy/issues)
- **Discussions**: [GitHub Discussions](https://github.com/YahyaShubbak/renamepy/discussions)

---

**Made with ❤️ for photographers**
