#!/usr/bin/env python3
"""
Undo must never write one photo's backup into another photo, must cover every
date the time shift changes, and must not lose the journal to a read error.
"""

import builtins
import datetime
import os
import shutil
import subprocess

import pytest

from modules import backup_journal
from modules.backup_journal import PersistedBackupDict, load_journal, rekey_entries, rekey_journal

EXIFTOOL = shutil.which("exiftool") or shutil.which("exiftool", path="/usr/bin/vendor_perl")
needs_exiftool = pytest.mark.skipif(not EXIFTOOL, reason="ExifTool not installed")


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def no_shared_service(monkeypatch):
    monkeypatch.setattr("modules.exif_processor._default_exif_service", None)


# ---------------------------------------------------------------------------
# A stale backup at a path that another photo uses now
# ---------------------------------------------------------------------------
class TestRekeyDropsStaleTargets:
    @pytest.mark.parametrize("drop_stale", [False, True])
    @pytest.mark.parametrize("order", [("/p/a", "/p/b"), ("/p/b", "/p/a")])
    def test_incoming_backup_wins(self, order, drop_stale):
        entries = {path: path for path in order}
        assert rekey_entries(entries, {"/p/a": "/p/b"}, drop_stale) == {"/p/b": "/p/a"}

    def test_file_without_backup_does_not_inherit_one(self):
        backup_journal.save_backup("exif_backup", {"/p/b": {"x": "old"}, "/p/c": {"x": "c"}})
        assert rekey_journal({"/p/a": "/p/b"}, drop_stale=True) is True
        assert load_journal()["exif_backup"] == {"/p/c": {"x": "c"}}

    def test_undo_after_a_crash_keeps_the_backup(self, tmp_path):
        """The app died after A -> B, before A's backup was moved to B."""
        from modules.handlers.undo_handler import _do_restore_filenames
        a, b = str(tmp_path / "A.jpg"), str(tmp_path / "B.jpg")
        (tmp_path / "B.jpg").write_bytes(b"x")
        backup_journal.save_backup("exif_backup", {a: {"x": "original"}})
        backup_journal.save_backup("original_filenames", {b: "A.jpg"})
        assert _do_restore_filenames([(b, "A.jpg")], lambda msg: None)[2] == {b: a}
        assert load_journal()["exif_backup"] == {a: {"x": "original"}}

    def test_chain_and_unchanged_names_keep_their_backups(self):
        entries = {"/p/a": 1, "/p/b": 2, "/p/c": 3}
        mapping = {"/p/a": "/p/b", "/p/b": "/p/d", "/p/c": "/p/c"}
        assert rekey_entries(entries, mapping) == {"/p/b": 1, "/p/d": 2, "/p/c": 3}


class TestPhotoIdentity:
    META = {"EXIF:Model": "ILCE-7CM2", "EXIF:SubSecTimeOriginal": 667,
            "EXIF:DateTimeOriginal": "2026:12:18 15:19:14"}

    def _entry(self):
        from modules.photo_identity import IDENTITY_KEY, photo_identity
        return {IDENTITY_KEY: photo_identity(self.META)}

    def test_time_shift_and_missing_tags_are_no_contradiction(self):
        from modules.photo_identity import is_other_photo
        shifted = dict(self.META, **{"EXIF:DateTimeOriginal": "2026:12:18 14:02:14"})
        assert not is_other_photo(self._entry(), shifted)
        assert not is_other_photo(self._entry(), {"EXIF:Model": "ILCE-7CM2"})
        assert not is_other_photo(self._entry(), {})
        assert not is_other_photo({"mtime": 1.0}, self.META)  # backup of an older version

    def test_next_frame_of_a_burst_is_another_photo(self):
        from modules.photo_identity import is_other_photo
        assert is_other_photo(self._entry(), dict(self.META, **{"EXIF:SubSecTimeOriginal": 833}))

    def test_merge_replaces_only_other_photos(self):
        from modules.photo_identity import merge_backups
        current = {"/a": {"v": 1, "_photo": {"s": "1"}}, "/b": {"v": 1, "_photo": {"s": "1"}}}
        merge_backups(current, {"/a": {"v": 2, "_photo": {"s": "1"}},
                                "/b": {"v": 2, "_photo": {"s": "2"}}, "/c": {"v": 2}})
        assert [current[p]["v"] for p in ("/a", "/b", "/c")] == [1, 2, 2]


def _exiftool(*args):
    return subprocess.run([EXIFTOOL, *map(str, args)], capture_output=True, text=True).stdout


def _photo(path, date, subsec, xmp=False):
    from PyQt6.QtGui import QImage
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    image.fill(0)
    assert image.save(str(path), "JPG")
    tags = [f"-AllDates={date}", f"-EXIF:SubSecTimeOriginal={subsec}"]
    if xmp:
        tags += [f"-XMP:{t}={date}" for t in ("DateTimeOriginal", "CreateDate", "ModifyDate")]
    _exiftool("-q", "-overwrite_original", *tags, path)
    return str(path)


def _dates(path):
    return _exiftool("-a", "-G1", "-s", "-AllDates", path)


def _shift(files):
    from modules.dialogs.exif_time_shift_dialog import TimeShiftWorker
    results = []
    worker = TimeShiftWorker(files, 1, 0, "forward", EXIFTOOL)
    worker.finished_signal.connect(lambda *args: results.append(args))
    worker.run()
    return results[0]


def _undo():
    from modules.handlers.undo_handler import _do_restore_timestamps
    journal = load_journal()
    return _do_restore_timestamps(journal.get("timestamp_backup", {}), journal.get("exif_backup", {}),
                                  EXIFTOOL, lambda msg: None)


@needs_exiftool
class TestReplacedPhoto:
    OLD, NEW = "2023:01:01 08:00:10", "2024:07:07 20:00:45"

    def test_shift_backs_up_the_new_photo(self, qapp, tmp_path):
        path = _photo(tmp_path / "DSC1.jpg", self.OLD, 100)
        _shift([path])
        _photo(path, self.NEW, 200)
        before = _dates(path)
        assert _shift([path])[0] == 1
        assert _undo()[2] == []
        assert _dates(path) == before

    def test_second_shift_still_keeps_the_first_backup(self, qapp, tmp_path):
        path = _photo(tmp_path / "DSC1.jpg", self.OLD, 100)
        before = _dates(path)
        _shift([path])
        _shift([path])
        _undo()
        assert _dates(path) == before

    def test_undo_leaves_a_replaced_photo_alone(self, qapp, tmp_path):
        path = _photo(tmp_path / "DSC1.jpg", self.OLD, 100)
        _shift([path])
        _photo(path, self.NEW, 200)
        before = _dates(path)
        restored_ts, restored_exif, errors = _undo()
        assert not restored_ts and not restored_exif
        assert len(errors) == 1 and "different photo" in errors[0]
        assert _dates(path) == before
        assert path in load_journal()["exif_backup"]

    @pytest.mark.parametrize("options", [
        None, {"use_custom": True, "custom_dt": datetime.datetime(2030, 1, 1)},
    ])
    def test_sync_backs_up_the_new_photo(self, qapp, tmp_path, options):
        from modules.exif_processor import batch_sync_exif_dates
        path = _photo(tmp_path / "DSC1.jpg", self.OLD, 100)
        os.utime(path, (1_600_000_000, 1_600_000_000))
        batch_sync_exif_dates([path], EXIFTOOL, options=options)
        _photo(path, self.NEW, 200)
        os.utime(path, (1_700_000_000, 1_700_000_000))
        batch_sync_exif_dates([path], EXIFTOOL, options=options)
        assert _undo()[2] == []
        assert os.path.getmtime(path) == 1_700_000_000


# ---------------------------------------------------------------------------
# XMP dates
# ---------------------------------------------------------------------------
@needs_exiftool
def test_undo_of_a_time_shift_restores_xmp_dates(qapp, tmp_path):
    path = _photo(tmp_path / "a.jpg", "2024:05:01 12:00:00", 1, xmp=True)
    before = _dates(path)
    assert "XMP-exif" in before
    assert _shift([path])[0] == 1
    assert "13:00:00" in _dates(path) and "12:00:00" not in _dates(path)
    assert _undo()[2] == []
    assert _dates(path) == before


@needs_exiftool
def test_time_shift_changes_nothing_without_a_backup(qapp, tmp_path):
    """-AllDates also moved PNG dates, which are not backed up."""
    from PyQt6.QtGui import QImage
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    image.fill(0)
    path = str(tmp_path / "a.png")
    assert image.save(path, "PNG")
    date = "2024:05:01 12:00:00"
    _exiftool("-q", "-overwrite_original", f"-EXIF:DateTimeOriginal={date}", f"-PNG:ModifyDate={date}", path)
    before = _dates(path)
    assert "[PNG]" in before
    assert _shift([path])[0] == 1
    assert _dates(path) != before
    assert _undo()[2] == []
    assert _dates(path) == before


# ---------------------------------------------------------------------------
# Unreadable journal
# ---------------------------------------------------------------------------
class TestUnreadableJournal:
    @pytest.fixture
    def locked(self, monkeypatch):
        """Journal with one entry whose reads fail until ``unlock()``."""
        backup_journal.save_backup("timestamp_backup", {"/old.jpg": {"mtime": 1}})
        path, real_open = backup_journal._journal_path(), builtins.open

        def failing_open(file, mode="r", *args, **kwargs):
            if file == path and "r" in mode:
                raise PermissionError(13, "locked", path)
            return real_open(file, mode, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(builtins, "open", failing_open)
            yield patch.undo

    def test_no_write_replaces_it(self, locked):
        assert load_journal() == {}
        assert backup_journal.save_backup("exif_backup", {"/n": {}}) is False
        assert backup_journal.update_entries({"original_filenames": {"set": {"/n": "o"}}}) is False
        assert backup_journal.clear_backup("timestamp_backup") is False
        assert backup_journal.rekey_journal({"/old.jpg": "/n"}) is False
        locked()
        assert load_journal()["timestamp_backup"] == {"/old.jpg": {"mtime": 1}}

    def test_backup_dict_refuses_then_recovers(self, locked):
        backups = PersistedBackupDict("timestamp_backup")
        assert backups.record_originals({"/new.jpg": {"mtime": 2}}) == set()
        locked()
        # Readable again: the old entry is kept and still wins
        assert backups.record_originals({"/new.jpg": {"mtime": 2}, "/old.jpg": {"mtime": 9}}) == {"/new.jpg"}
        assert load_journal()["timestamp_backup"] == {"/old.jpg": {"mtime": 1}, "/new.jpg": {"mtime": 2}}
