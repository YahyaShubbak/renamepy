#!/usr/bin/env python3
"""
- original names that only Windows forbids, or that differ in case, are restored
- file metadata is never displayed as HTML
- dates in file names must be real dates
- files a timestamp sync leaves alone get no undo backup
- long names keep their sequence number and fit the file system
- writing metadata keeps the exact modification time
"""

import datetime
import os
import shutil
import types
from unittest.mock import MagicMock

import pytest

from modules.backup_journal import load_journal
from modules.file_utilities import is_case_sensitive, validate_path_length
from modules.filename_components import compose_filename
from modules.rename_engine import RenameWorkerThread, _date_from_filename

EXIFTOOL = shutil.which("exiftool") or shutil.which("exiftool", path="/usr/bin/vendor_perl")
needs_exiftool = pytest.mark.skipif(not EXIFTOOL, reason="ExifTool not installed")


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _worker(files, additional="", order=("Date", "Number"), **options):
    return RenameWorkerThread(
        files, "", additional, False, False, None, "-", None, list(order),
        "YYYY-MM-DD", True, False, {}, False, **options)


def _photo(path, date=None):
    from PyQt6.QtGui import QImage
    from modules.exif_service_new import run_exiftool_on_file
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(0)
    assert image.save(str(path), "JPEG")
    if date:
        result = run_exiftool_on_file(EXIFTOOL, ["-q", "-overwrite_original", f"-EXIF:DateTimeOriginal={date}"], str(path))
        assert result.returncode == 0, result.stderr
    return str(path)


# ---------------------------------------------------------------------------
# Restoring original names
# ---------------------------------------------------------------------------
class TestRestoreNames:
    def _rename_and_undo(self, folder, names):
        from modules.handlers.undo_handler import UndoHandler, _do_restore_filenames
        for i, name in enumerate(names):
            path = folder / name
            path.write_bytes(name.encode())
            os.utime(path, (1714550000 + i, 1714550000 + i))
        renamed, errors, _ts, _map = _worker([str(folder / n) for n in names]).optimized_rename_files()
        assert errors == [] and len(renamed) == len(names)
        assert not set(names) & set(os.listdir(folder))

        journal = load_journal()["original_filenames"]
        handler = UndoHandler(types.SimpleNamespace(original_filenames=journal))
        files = handler._validate_candidates(handler._journal_candidates())
        assert handler._rejected == []
        assert _do_restore_filenames(files, lambda msg: None)[1] == []
        assert {n: (folder / n).read_bytes().decode() for n in os.listdir(folder)} == {n: n for n in names}

    @pytest.mark.skipif(os.name == "nt", reason="names not possible on Windows")
    def test_names_windows_forbids(self, tmp_path):
        folder = tmp_path / "photos"
        folder.mkdir()
        self._rename_and_undo(folder, ["IMG 12:30:05.jpg", "what?.jpg", "a\\b.jpg", " space.jpg", "line\nbreak.jpg"])

    def test_names_that_differ_in_case(self, tmp_path):
        folder = tmp_path / "photos"
        folder.mkdir()
        probe = tmp_path / "probe.jpg"
        probe.write_bytes(b"")
        if not is_case_sensitive(str(probe)):
            pytest.skip("case-insensitive file system")
        self._rename_and_undo(folder, ["IMG_1.jpg", "img_1.jpg", "IMG_1.JPG"])

    def test_case_variants_stay_ambiguous_on_a_case_insensitive_file_system(self, tmp_path, monkeypatch):
        from modules.handlers import undo_handler
        monkeypatch.setattr(undo_handler, "is_case_sensitive", lambda path: False)
        handler = undo_handler.UndoHandler(types.SimpleNamespace(original_filenames={}))
        pairs = [(str(tmp_path / "1.jpg"), "IMG.jpg"), (str(tmp_path / "2.jpg"), "img.jpg")]
        assert handler._validate_candidates(pairs) == [] and len(handler._rejected) == 2


# ---------------------------------------------------------------------------
# Metadata as text
# ---------------------------------------------------------------------------
class TestNoHtmlFromMetadata:
    HTML = '<img src="/tmp/x.png">'

    def test_metadata_dialog(self, qapp, tmp_path):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QTextDocument
        from PyQt6.QtWidgets import QLabel
        from modules.ui.metadata_dialog_manager import MetadataDialogManager

        manager = MetadataDialogManager(MagicMock(selected_metadata={}))
        widget = manager.create_essential_metadata_widget("", str(tmp_path / "a.jpg"), {
            "EXIF:Model": self.HTML, "EXIF:LensModel": self.HTML, "EXIF:DateTimeOriginal": self.HTML,
            "XMP:PreservedFileName": self.HTML})
        labels = [label for label in widget.findChildren(QLabel) if "<img" in label.text()]
        assert len(labels) == 4
        assert all(label.textFormat() == Qt.TextFormat.PlainText for label in labels)
        tips = [label.toolTip() for label in labels if label.toolTip()]
        assert len(tips) == 1
        document = QTextDocument()
        document.setHtml(tips[0])
        assert self.HTML in document.toPlainText()

    def test_tooltip_is_only_escaped_if_needed(self, qapp):
        from modules.utils.ui_helpers import plain_tooltip
        assert plain_tooltip("File: a & b.jpg\nPath: /x") == "File: a & b.jpg\nPath: /x"
        assert "<img" not in plain_tooltip(f"File: {self.HTML}")


# ---------------------------------------------------------------------------
# Dates in file names
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name, expected", [
    ("IMG_20240501_103000.jpg", "20240501"),
    ("PXL20240229.jpg", "20240229"),
    ("20240501103000.jpg", "20240501"),
    ("20123456_20240501.jpg", "20240501"),
    ("1620123456789.jpg", None),   # 2012-34-56
    ("1620120512345.jpg", None),   # inside a longer number
    ("IMG_20230229.jpg", None),    # no leap year
    ("DSC00001.jpg", None),
])
def test_date_from_filename(name, expected):
    assert _date_from_filename(f"/photos/{name}") == expected


# ---------------------------------------------------------------------------
# Timestamp sync
# ---------------------------------------------------------------------------
class TestSyncBackups:
    @needs_exiftool
    def test_file_without_a_date_gets_no_backup(self, qapp, tmp_path):
        from modules.exif_processor import batch_sync_exif_dates
        dated = _photo(tmp_path / "dated.jpg", "2024:05:01 10:00:00")
        undated = _photo(tmp_path / "undated.jpg")
        successes, errors, backup = batch_sync_exif_dates([dated, undated], EXIFTOOL)
        assert [p for p, _ in successes] == [dated] and [p for p, _ in errors] == [undated]
        assert list(backup) == list(load_journal()["timestamp_backup"]) == [dated]

    def test_files_not_reached_after_a_cancel_get_no_backup(self, tmp_path):
        from modules.exif_processor import batch_sync_exif_dates
        paths = [str(tmp_path / f"{i}.jpg") for i in range(3)]
        for path in paths:
            with open(path, "wb") as f:
                f.write(b"x")
        options = {"use_custom": True, "custom_dt": datetime.datetime(2024, 5, 1)}
        cancelled = lambda: os.path.getmtime(paths[0]) == datetime.datetime(2024, 5, 1).timestamp()  # noqa: E731
        _ok, errors, backup = batch_sync_exif_dates(paths, None, options=options, is_cancelled=cancelled)
        assert "2 file(s) not synchronized" in errors[-1][1]
        assert list(backup) == list(load_journal()["timestamp_backup"]) == paths[:1]

    def test_an_earlier_backup_is_kept(self, tmp_path):
        from modules.backup_journal import PersistedBackupDict
        from modules.exif_processor import batch_sync_exif_dates
        path = str(tmp_path / "a.jpg")
        with open(path, "wb") as f:
            f.write(b"x")
        PersistedBackupDict("timestamp_backup").record_originals({path: {"mtime": 1.0, "atime": 1.0}})
        batch_sync_exif_dates([path], None)  # no date to be found
        assert load_journal()["timestamp_backup"][path]["mtime"] == 1.0


# ---------------------------------------------------------------------------
# Long names
# ---------------------------------------------------------------------------
class TestLongNames:
    @pytest.mark.parametrize("title", ["x" * 300, "ü" * 150, "😀" * 100, "Hochzeit Müller & Söhne " * 12])
    def test_number_survives_and_the_rename_works(self, tmp_path, title):
        folder = tmp_path / "photos"
        folder.mkdir()
        if not validate_path_length(str(folder / ("x" * 205))):
            pytest.skip("Windows without long path support")
        files = []
        for i in range(1, 4):
            for ext in (".arw", ".jpeg"):
                path = folder / f"DSC{i:05d}{ext}"
                path.write_bytes(b"x")
                os.utime(path, (1714550000 + i, 1714550000 + i))
                files.append(str(path))
        renamed, errors, _ts, _map = _worker(files, title, ("Additional", "Date", "Number")).optimized_rename_files()
        assert errors == []
        stems = {}
        for path in renamed:
            stem, ext = os.path.splitext(os.path.basename(path))
            stems.setdefault(stem, []).append(ext)
        assert [s[-15:] for s in sorted(stems)] == [f"-{datetime.date.fromtimestamp(1714550000)}-00{i}" for i in (1, 2, 3)]
        assert all(sorted(exts) == [".arw", ".jpeg"] for exts in stems.values())

    def test_normal_names_are_not_touched(self):
        parts = ["Hochzeit_Schloß", "2024-05-01", "001"]
        assert compose_filename(parts, "-", ".jpg") == "Hochzeit_Schloß-2024-05-01-001.jpg"
        assert compose_filename(["x" * 180, "001"], "-", ".jpg") == "x" * 180 + "-001.jpg"

    def test_length_is_counted_like_the_file_system_does(self):
        assert validate_path_length("/p/" + "ü" * 125 + ".jpg") is True
        assert validate_path_length("/p/" + "ü" * 126 + ".jpg") is (os.name == "nt")
        assert validate_path_length("/p/" + "😀" * 126 + ".jpg") is False


# ---------------------------------------------------------------------------
# Modification time
# ---------------------------------------------------------------------------
@needs_exiftool
class TestExactModificationTime:
    NS = 1714550000_833_000_000

    @pytest.fixture
    def photo(self, qapp, tmp_path):
        path = _photo(tmp_path / "a.jpg", "2024:05:01 10:00:00")
        os.utime(path, ns=(self.NS, self.NS))
        return path

    def test_time_shift_and_undo(self, photo):
        from modules.dialogs.exif_time_shift_dialog import TimeShiftWorker
        from modules.exif_processor import batch_restore_exif_timestamps, restore_exif_timestamps
        worker = TimeShiftWorker([photo], 1, 0, "forward", EXIFTOOL)
        results = []
        worker.finished_signal.connect(lambda *args: results.append(args))
        worker.run()
        assert results[0][:2] == (1, [])
        assert os.stat(photo).st_mtime_ns == self.NS
        backup = results[0][2]
        assert batch_restore_exif_timestamps(backup, EXIFTOOL)[1] == []
        assert os.stat(photo).st_mtime_ns == self.NS
        assert restore_exif_timestamps(photo, backup[photo], EXIFTOOL)[0]
        assert os.stat(photo).st_mtime_ns == self.NS

    def test_saving_the_original_name(self, photo):
        from modules.exif_undo_manager import batch_write_original_filenames, clear_original_filename_from_exif
        assert batch_write_original_filenames([(photo, "DSC1.jpg")], EXIFTOOL) == ([photo], [])
        assert os.stat(photo).st_mtime_ns == self.NS
        assert clear_original_filename_from_exif(photo, EXIFTOOL)[0]
        assert os.stat(photo).st_mtime_ns == self.NS

    def test_a_new_time_is_left_alone(self, photo):
        from modules.exif_service_new import keep_mtime_fraction
        with keep_mtime_fraction([photo, photo + ".missing"]):
            os.utime(photo, (1, 1))
        assert os.path.getmtime(photo) == 1
