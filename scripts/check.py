"""Checks after installing and updating whether the packages really work together.

Called by the launcher, see [tool.launcher] in pyproject.toml. An import alone proves little: errors between
packages often show only when a window is drawn or a photo is read. Uses neither the user's settings nor the
undo journal.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("RENAMEPY_LOG_LEVEL", "ERROR")

from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from modules import backup_journal, main_application, settings_manager
from modules.exif_processor import find_exiftool_path
from modules.exif_service_new import EXIFTOOL_AVAILABLE, ExifService, run_exiftool_on_file


def open_window(folder: Path) -> str:
    """Draw the main window, with settings and journal in `folder`."""
    settings_manager.QSettings = lambda *_: QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat)
    main_application.FileRenamerApp.check_exiftool_warning = lambda self: None
    backup_journal.get_app_data_dir = lambda: str(folder)

    app = QApplication([])
    window = main_application.FileRenamerApp()
    window.show()
    app.processEvents()
    assert not window.grab().isNull(), "nothing was drawn"
    window.close()
    return "the window opens"


def read_photo(folder: Path) -> str:
    """Write a date into a new photo and read it again."""
    assert EXIFTOOL_AVAILABLE, "the package PyExifTool is missing"
    exiftool = find_exiftool_path()
    if not exiftool:
        return "not tested with a photo, because ExifTool is not installed (yet)"
    photo = str(folder / "photo.jpg")
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(0)
    assert image.save(photo, "JPEG"), "Qt could not save a photo"
    written = run_exiftool_on_file(exiftool, ["-EXIF:DateTimeOriginal=2024:05:01 10:20:30"], photo)
    assert written.returncode == 0, written.stderr
    service = ExifService(exiftool)
    try:
        date = service.parse_date_from_raw(service.extract_raw_exif(photo))
    finally:
        service.cleanup()
    assert date == "20240501", f"wrong date: {date}"
    return "the date of a photo is read"


def main() -> int:
    """Run all checks and return the exit code."""
    failed = 0
    # Windows may still hold a file for a moment
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for check in (open_window, read_photo):
            try:
                print(f"  [OK] {check(Path(folder))}")
            except Exception as error:
                failed = 1
                print(f"  [!] {check.__name__}: {type(error).__name__}: {error}")
    return failed


if __name__ == "__main__":
    sys.exit(main())
