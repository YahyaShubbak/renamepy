#!/usr/bin/env python3
"""
- two running instances do not erase each other's undo backups
- names that are not valid UTF-8 are read and never hide a finished rename
- bursts are ordered by fractions of a second
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from modules import backup_journal
from modules.backup_journal import PersistedBackupDict, load_journal
from modules.exif_service_new import ExifService, argfile_safe
from modules.rename_engine import RenamePlanner, RenameWorkerThread

EXIFTOOL = shutil.which("exiftool") or shutil.which("exiftool", path="/usr/bin/vendor_perl")
ROOT = str(Path(__file__).resolve().parent.parent)


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------------------
# Two instances
# ---------------------------------------------------------------------------
class TestTwoInstances:
    def test_overlapping_operations_keep_both_backups(self):
        a, b = PersistedBackupDict("timestamp_backup"), PersistedBackupDict("timestamp_backup")
        assert a.record_originals({"/a": {"mtime": 1}}) == {"/a"}
        assert b.record_originals({"/b": {"mtime": 2}}) == {"/b"}
        a["/c"] = {"mtime": 3}
        a.remove_many(["/a"])
        assert load_journal()["timestamp_backup"] == {"/b": {"mtime": 2}, "/c": {"mtime": 3}}

    def test_original_recorded_by_the_other_instance_wins(self):
        a, b = PersistedBackupDict("timestamp_backup"), PersistedBackupDict("timestamp_backup")
        a.record_originals({"/p": {"mtime": 1}})
        assert b.record_originals({"/p": {"mtime": 99}}) == set()
        assert b["/p"] == load_journal()["timestamp_backup"]["/p"] == {"mtime": 1}

    def test_parallel_processes_lose_nothing(self, isolated_app_data):
        code = (
            "import sys; sys.path.insert(0, sys.argv[1])\n"
            "from modules import backup_journal as j\n"
            "j.get_app_data_dir = lambda: sys.argv[2]\n"
            "for i in range(60):\n"
            "    assert j.update_entries({'original_filenames': {'set': {f'{sys.argv[3]}{i}': 'x'}}})\n"
        )
        processes = [subprocess.Popen([sys.executable, "-c", code, ROOT, str(isolated_app_data), name])
                     for name in "abc"]
        assert [p.wait(timeout=60) for p in processes] == [0, 0, 0]
        assert len(load_journal()["original_filenames"]) == 180

    def test_busy_journal_refuses_the_write(self, monkeypatch):
        from PyQt6.QtCore import QLockFile
        monkeypatch.setattr(backup_journal, "_LOCK_TIMEOUT_MS", 50)
        backups = PersistedBackupDict("timestamp_backup")
        other = QLockFile(backup_journal._journal_path() + ".lock")
        assert other.tryLock(0)
        assert backups.record_originals({"/a": {"mtime": 1}}) == set() and "/a" not in backups
        other.unlock()
        assert backups.record_originals({"/a": {"mtime": 1}}) == {"/a"}


# ---------------------------------------------------------------------------
# File names that are not valid UTF-8
# ---------------------------------------------------------------------------
def _worker(files, **options):
    return RenameWorkerThread(
        files, "", "", False, False, "exiftool", "-", EXIFTOOL, ["Date", "Number"],
        "YYYY-MM-DD", True, False, {}, False, **options)


def test_undecodable_name_is_not_argfile_safe():
    assert not argfile_safe("M\udcfcnchen.jpg")
    assert argfile_safe("München.jpg")


@pytest.mark.skipif(not EXIFTOOL or sys.platform != "linux", reason="needs ExifTool and byte file names")
def test_latin1_name_is_read_renamed_and_reported(qapp, tmp_path):
    from PyQt6.QtGui import QImage
    image = QImage(16, 16, QImage.Format.Format_RGB32)
    image.fill(0)
    good = str(tmp_path / "good.jpg")
    image.save(good)
    subprocess.run([EXIFTOOL, "-q", "-overwrite_original", "-AllDates=2020:02:03 10:00:00", good], check=True)
    bad = os.fsdecode(os.fsencode(tmp_path) + b"/M\xfcnchen.jpg")
    shutil.copy(good, bad)

    service = ExifService(EXIFTOOL)
    results, failures = [], []
    try:
        worker = _worker([good, bad], exif_service=service, save_original_to_exif=True)
        worker.rename_finished.connect(lambda *args: results.append(args))
        worker.error.connect(failures.append)
        worker.run()
    finally:
        service.cleanup()

    assert failures == []
    renamed, errors, _backup, mapping = results[0]
    # Both dates come from EXIF, not from the modification time
    assert sorted(map(os.path.basename, renamed)) == ["2020-02-03-001.jpg", "2020-02-03-002.jpg"]
    assert set(mapping.values()) == {good, bad}
    assert len(errors) == 1 and "original name not saved" in errors[0][1]


def test_failure_after_the_renames_still_reports_them(qapp, tmp_path, monkeypatch):
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"x")

    def fail(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("modules.rename_engine.batch_write_original_filenames", fail)
    worker = _worker([str(photo)], save_original_to_exif=True)
    worker.exiftool_path = "exiftool"
    renamed, errors, _backup, mapping = worker.optimized_rename_files()
    assert len(renamed) == 1 and list(mapping.values()) == [str(photo)]
    assert "boom" in errors[0][1]


# ---------------------------------------------------------------------------
# Bursts
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("meta, expected", [
    ({"EXIF:DateTimeOriginal": "2024:01:01 10:00:00", "EXIF:SubSecTimeOriginal": 667}, 0.667),
    ({"EXIF:DateTimeOriginal": "2024:01:01 10:00:00", "EXIF:SubSecTimeOriginal": "058"}, 0.058),
    ({"EXIF:DateTimeOriginal": "2024:01:01 10:00:00", "EXIF:SubSecTimeOriginal": "  "}, 0.0),
    ({"EXIF:CreateDate": "2024:01:01 10:00:00", "EXIF:SubSecTimeDigitized": 5}, 0.5),
    ({"XMP:DateTimeOriginal": "2024:01:01 10:00:00.25+01:00"}, 0.25),
    ({"EXIF:DateTimeOriginal": "2024:01:01 10:00:00"}, 0.0),
    ({}, 0.0),
])
def test_subseconds(meta, expected):
    assert ExifService.parse_subseconds_from_raw(meta) == pytest.approx(expected)


@pytest.mark.parametrize("continuous", [False, True])
def test_burst_across_a_file_number_restart(tmp_path, continuous):
    subseconds = {"DSC09999.JPG": 667, "DSC00001.JPG": 833}
    files = []
    for name in subseconds:
        (tmp_path / name).write_bytes(b"x")
        files.append(str(tmp_path / name))

    class Service:
        def batch_get_raw_metadata(self, paths, **_kwargs):
            return {p: {"EXIF:DateTimeOriginal": "2024:01:01 10:00:00",
                        "EXIF:SubSecTimeOriginal": subseconds[os.path.basename(p)]} for p in paths}

    entries, errors = RenamePlanner(
        files, custom_order=["Date", "Number"], exif_method="exiftool",
        exif_service=Service(), continuous_counter=continuous).build_plan()
    assert errors == []
    assert {os.path.basename(e.source): os.path.basename(e.target) for e in entries} == {
        "DSC09999.JPG": "2024-01-01-001.JPG", "DSC00001.JPG": "2024-01-01-002.JPG"}
