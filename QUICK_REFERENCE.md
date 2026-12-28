# RenamePy - Quick Reference Guide

## Install, start, update, uninstall

One file does all of it: `run.bat` on Windows (double-click), `./run.sh` on Linux and macOS.

| Command | |
|---|---|
| `./run.sh` | install; later a menu: start, update, settings, uninstall |
| `./run.sh --start` | start without the menu |
| `./run.sh --update` | newer version and packages |
| `./run.sh --install` | repair the installation |
| `./run.sh --uninstall` | remove it, but keep your settings and the undo data |

After installing, there is also a "RenamePy" icon in the application menu and on the desktop, if you wanted one.

## Renaming Workflow

1. Load files (buttons or drag & drop), choose the name components
2. Click **Rename Files** → a table shows every old → new name (sidecars included)
3. Confirm → progress dialog (can be cancelled between files)
4. **Restore** undoes renames, timestamp syncs and EXIF time shifts - also after a crash or restart
5. **Tools → Forget Undo Data…** once you are happy with the result

## Quick Solutions

- **ExifTool is missing**: Windows: `run.bat`, then **Settings**. Linux and macOS: `./run.sh --install`
- **RenamePy does not start**: `./run.sh --install` in a terminal installs everything again and tests it.
  For more details, set `RENAMEPY_LOG_LEVEL=DEBUG` before starting.
- Everything else: [README.md](README.md)
