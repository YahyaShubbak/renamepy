#!/usr/bin/env python3
"""
Backup Journal - durable, on-disk persistence for pending undo data.

Why this exists
----------------
Several features in this application perform *destructive* in-place writes
to the user's original files:

  - "Sync EXIF date to file creation date" overwrites filesystem timestamps
    (exif_processor.sync_exif_date_to_file_date).
  - "EXIF Time Shift" overwrites EXIF date/time fields with
    ``-overwrite_original`` (dialogs.exif_time_shift_dialog.TimeShiftWorker).

Both features back up the *original* values before writing so the user can
undo later. Previously that backup only ever lived in memory
(RenamerState.timestamp_backup / exif_backup). If the application crashed,
was force-closed, or the user's machine lost power between the destructive
write and clicking "Undo", the backup was gone and the original file was
unrecoverable.

This module fixes that by giving those backups a durable home on disk,
written atomically and *before* the corresponding file is modified (see
``PersistedBackupDict`` below), and reloaded automatically the next time the
application starts.

Usage
-----
    from .backup_journal import PersistedBackupDict

    # Instead of: backup_data = {}
    backup_data = PersistedBackupDict("timestamp_backup")

    # Every assignment is durably persisted immediately:
    backup_data[file_path] = original_times   # <- written to disk here,
                                               #    before the destructive
                                               #    write happens

Recovery on startup and clearing after a successful undo are handled by
``load_journal()`` and ``clear_backup()`` respectively; see
``main_application.py`` (``_recover_pending_backups``) and
``handlers/undo_handler.py`` for the call sites.
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict

from .logger_util import get_logger

log = get_logger()

# A single process-wide lock. Writes are small and infrequent (one per file
# processed), so a coarse lock is simple and sufficient - this only needs to
# protect the on-disk journal from interleaved read-modify-write cycles if
# multiple worker threads happen to touch it around the same time.
_journal_lock = threading.Lock()

_JOURNAL_FILENAME = "pending_undo.json"

# How long to wait for another window's write (each takes milliseconds)
_LOCK_TIMEOUT_MS = 10_000

# Recognized top-level keys in the journal. Kept as a constant so typos in
# call sites fail loudly during development rather than silently creating a
# new, never-read key.
KNOWN_BACKUP_KEYS = ("timestamp_backup", "exif_backup", "original_filenames")


def get_app_data_dir() -> str:
    """Return a writable, per-user application-data directory.

    Uses Qt's standard application-data directory rather than a path next
    to the source code, so this works regardless of whether the app is run
    from a cloned repo or installed somewhere read-only (e.g. Program Files).
    Falls back to the user's home directory if Qt is unavailable for any
    reason (e.g. running headless utility scripts/tests).

    Keeps the undo journal in a predictable, writable place.
    """
    try:
        from PyQt6.QtCore import QStandardPaths

        directory = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )
    except Exception:
        directory = ""

    if not directory:
        directory = os.path.join(os.path.expanduser("~"), ".renamepy")

    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as e:
        log.warning(f"Could not create app data directory {directory!r}: {e}")

    return directory


def _journal_path() -> str:
    """Return the path to the journal file in the writable app-data directory."""
    return os.path.join(get_app_data_dir(), _JOURNAL_FILENAME)


class _JournalBusy(OSError):
    """Another running instance holds the journal."""


@contextmanager
def _exclusive_journal():
    """Hold the journal for one read-modify-write, also against other
    running instances of the application (they share the file).

    Raises:
        _JournalBusy: If another instance does not release it in time.
    """
    with _journal_lock:
        try:
            from PyQt6.QtCore import QLockFile
        except ImportError:  # headless use without Qt
            yield
            return
        lock = QLockFile(f"{_journal_path()}.lock")
        # Polled here: tryLock(timeout) sleeps up to several seconds between
        # attempts and hardly ever meets a gap while another window is busy.
        deadline = time.monotonic() + _LOCK_TIMEOUT_MS / 1000
        while not lock.tryLock(0):
            if lock.error() != QLockFile.LockError.LockFailedError:
                # No lock file can be created here (e.g. the folder is
                # missing); the write itself then reports the problem.
                break
            if time.monotonic() >= deadline:
                raise _JournalBusy("The undo journal is in use by another window")
            time.sleep(0.005)
        try:
            yield
        finally:
            lock.unlock()


def _set_aside_corrupt_journal(path: str, reason: str) -> None:
    """Move a journal that cannot be parsed out of the way.

    The next write would otherwise replace it and destroy whatever could
    still be recovered from it by hand.

    Raises:
        OSError: If it cannot be moved (it must then not be overwritten).
    """
    corrupt_path = f"{path}.corrupt-{int(time.time())}"
    try:
        os.replace(path, corrupt_path)
        log.error(f"Undo journal is corrupt ({reason}) - kept as {corrupt_path!r}, starting fresh")
    except OSError as e:
        log.error(f"Undo journal is corrupt ({reason}) and could not be set aside: {e}")
        raise


def _read_journal_unlocked() -> Dict[str, Any]:
    """Read the journal file. Caller must hold ``_journal_lock``.

    Raises:
        OSError: If the journal exists but cannot be read (locked, no
            permission). It still holds undo data, so callers must not
            write a new journal over it.
    """
    path = _journal_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except ValueError as e:  # includes JSONDecodeError and UnicodeDecodeError
        _set_aside_corrupt_journal(path, str(e))
        return {}
    if not isinstance(data, dict):
        _set_aside_corrupt_journal(path, f"unexpected format {type(data).__name__}")
        return {}
    return data


def _read_for_update_unlocked() -> Dict[str, Any] | None:
    """The journal, or None if it must not be written now (see above)."""
    try:
        return _read_journal_unlocked()
    except OSError as e:
        log.error(f"Could not read undo journal, leaving it unchanged: {e}")
        return None


@contextmanager
def _writable_journal():
    """The journal for one read-modify-write; None if it must not be written."""
    try:
        with _exclusive_journal():
            yield _read_for_update_unlocked()
    except _JournalBusy as e:
        log.error(str(e))
        yield None


def _write_journal_unlocked(data: Dict[str, Any]) -> bool:
    """Atomically and durably write the journal file.

    Caller must hold ``_journal_lock``.

    Returns:
        True if the journal is on disk. False if it could not be written;
        callers about to modify a file must then not proceed, because the
        backup only exists in memory.
    """
    path = _journal_path()
    tmp_path = f"{path}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
            # Make the data durable before the rename, otherwise a power
            # loss can leave an empty journal behind the atomic replace.
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)  # atomic on POSIX and Windows
        return True
    except OSError as e:
        log.error(f"Could not persist undo journal to {path!r}: {e}")
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False


def load_journal() -> Dict[str, Dict[str, Any]]:
    """Load the full on-disk journal (all backup keys at once).

    Returns a dict like ``{"timestamp_backup": {...}, "exif_backup": {...}}``.
    Missing keys are simply absent - callers should use ``.get(key, {})``.
    An unreadable journal gives ``{}``: it must not keep the app from starting.
    """
    with _journal_lock:
        return _read_for_update_unlocked() or {}


def save_backup(key: str, data: Dict[str, Any]) -> bool:
    """Persist ``data`` under ``key`` in the on-disk journal (full replace).

    This overwrites any previous contents for ``key``, including entries of
    another running instance; use ``update_entries`` to change single ones.

    Returns:
        True if the journal was written.
    """
    with _writable_journal() as journal:
        if journal is None:
            return False
        if data:
            journal[key] = data
        else:
            journal.pop(key, None)
        journal["_last_updated"] = time.time()
        return _write_journal_unlocked(journal)


def clear_backup(key: str) -> bool:
    """Remove ``key`` from the journal (e.g. after a successful undo).

    Returns:
        True if the journal was written or nothing had to be removed.
    """
    with _writable_journal() as journal:
        if journal is None:
            return False
        if key not in journal:
            return True
        journal.pop(key, None)
        journal["_last_updated"] = time.time()
        return _write_journal_unlocked(journal)


def update_entries(changes: Dict[str, Dict[str, Any]]) -> bool:
    """Apply entry-level changes to several journal keys in one write.

    ``changes`` maps a journal key to ``{"set": {...}, "remove": [...]}``.
    Removals are applied before additions, so a rename can move an entry
    from its old path to its new path in a single call. Keys that end up
    empty are dropped from the journal.

    Returns:
        True if the journal was written.
    """
    with _writable_journal() as journal:
        if journal is None:
            return False
        for key, change in changes.items():
            entries = dict(journal.get(key) or {})
            for entry_key in change.get("remove", ()):
                entries.pop(entry_key, None)
            entries.update(change.get("set", {}))
            if entries:
                journal[key] = entries
            else:
                journal.pop(key, None)
        journal["_last_updated"] = time.time()
        return _write_journal_unlocked(journal)


def rekey_entries(entries: Dict[str, Any], path_mapping: Dict[str, str],
                  drop_stale: bool = False) -> Dict[str, Any]:
    """Return a copy of ``entries`` with keys moved from old to new paths.

    Backups are keyed by file path, so after a rename (or an undo of one)
    they must follow the file, otherwise a later restore looks for a path
    that no longer exists. The entry of a moved file replaces one already
    stored under its new path.

    Args:
        drop_stale: Also drop an entry stored under a new path if the file
            moving there has none. For renames: the name was free, so the
            entry belongs to a file that is gone. Not for an undo: after a
            crash between a rename and its re-keying, the backup is still
            stored under the original name the file now returns to.
    """
    moved = {old: new for old, new in path_mapping.items() if old != new}
    stale = set(moved.values()) if drop_stale else set()
    result = {path: value for path, value in entries.items() if path not in moved and path not in stale}
    result.update({new: entries[old] for old, new in moved.items() if old in entries})
    return result


def rekey_journal(path_mapping: Dict[str, str], keys=("timestamp_backup", "exif_backup"),
                  drop_stale: bool = False) -> bool:
    """Move journal entries of ``keys`` from old to new paths (see ``rekey_entries``).

    Returns:
        True if the journal was written or nothing had to be moved.
    """
    moved = {old: new for old, new in path_mapping.items() if old != new}
    if not moved:
        return True
    with _writable_journal() as journal:
        if journal is None:
            return False
        changed = False
        for key in keys:
            entries = journal.get(key)
            if entries and any(old in entries or new in entries for old, new in moved.items()):
                entries = rekey_entries(entries, moved, drop_stale)
                if entries:
                    journal[key] = entries
                else:
                    journal.pop(key)
                changed = True
        if not changed:
            return True
        journal["_last_updated"] = time.time()
        return _write_journal_unlocked(journal)


def clear_all() -> None:
    """Remove the entire journal file."""
    path = _journal_path()
    try:
        with _exclusive_journal():
            if os.path.exists(path):
                os.remove(path)
    except OSError as e:
        log.warning(f"Could not remove undo journal {path!r}: {e}")


class PersistedBackupDict(dict):
    """A dict that transparently persists itself to the undo journal.

    Every mutation is written to disk immediately (atomically), so the
    backup for a file is durable *before* the corresponding destructive
    write happens - not after the whole batch finishes and not only when
    the app shuts down cleanly.

    Drop-in replacement for a plain ``{}`` wherever a backup dict is built
    up incrementally inside a per-file loop, e.g.:

        backup_data = PersistedBackupDict("timestamp_backup")
        for file_path in files:
            backup_data[file_path] = original_times   # <- persisted here
            ... perform the destructive write for file_path ...
    """

    def __init__(self, journal_key: str, *args, load_existing: bool = True, **kwargs) -> None:
        if journal_key not in KNOWN_BACKUP_KEYS:
            log.debug(f"PersistedBackupDict using non-standard key: {journal_key!r}")
        super().__init__()
        self._journal_key = journal_key
        # Start from what is already pending on disk. Otherwise the first
        # write of a new batch would replace the journal key wholesale and
        # lose the backup of an earlier, not yet undone operation - i.e.
        # the only copy of the file's *original* values.
        self._loaded = not load_existing
        self._ensure_loaded()
        if args or kwargs:
            self.update(*args, **kwargs)

    def _ensure_loaded(self) -> bool:
        """Take over the entries on disk; False while they cannot be read.

        Nothing may be saved before the existing entries are known: they
        hold the files' original values and must win over later ones.
        """
        if not self._loaded:
            try:
                with _journal_lock:
                    existing = _read_journal_unlocked().get(self._journal_key)
            except OSError as e:
                log.error(f"Could not read undo journal: {e}")
                return False
            if isinstance(existing, dict):
                super().update(existing)
            self._loaded = True
        return True

    def _save(self, changed=(), removed=()) -> bool:
        """Write only the given entries: the journal may meanwhile hold
        entries of another window that this dict does not know."""
        return self._ensure_loaded() and update_entries({
            self._journal_key: {"set": {key: self[key] for key in changed}, "remove": list(removed)},
        })

    def record_original(self, key, value) -> bool:
        """Store ``value`` only if ``key`` has no backup yet (first write wins).

        A second sync or time shift of the same file must not replace the
        backup of its original values with already-modified ones.

        Returns:
            True if the value was recorded, False if a backup already existed.
        """
        if key in self:
            return False
        self[key] = value
        return True

    def record_originals(self, values: Dict[str, Any]) -> set:
        """Bulk version of :meth:`record_original` with a single journal write.

        Writing the whole journal once per file makes large batches
        quadratic; recording a chunk of files at once (before any of them is
        modified) keeps the "backup before the destructive write" guarantee.

        Returns:
            The keys that were recorded (keys with an existing backup are
            kept). Empty if the journal could not be written: the caller
            must then not modify those files.
        """
        if not self._ensure_loaded():
            return set()
        with _writable_journal() as journal:
            if journal is None:
                return set()
            # Another window may have backed up some of these files meanwhile
            entries = dict(journal.get(self._journal_key) or {})
            super().update(entries)
            new = {key: value for key, value in values.items() if key not in self}
            if new:
                journal[self._journal_key] = {**entries, **new}
                journal["_last_updated"] = time.time()
                if not _write_journal_unlocked(journal):
                    return set()
                super().update(new)
        return set(new)

    def remove_many(self, keys) -> None:
        """Remove several entries with a single journal write."""
        removed = [key for key in keys if key in self]
        for key in removed:
            super().pop(key, None)
        if removed:
            self._save(removed=removed)

    def __setitem__(self, key, value) -> None:
        super().__setitem__(key, value)
        self._save([key])

    def __delitem__(self, key) -> None:
        super().__delitem__(key)
        self._save(removed=[key])

    def update(self, *args, **kwargs) -> None:  # type: ignore[override]
        changes = dict(*args, **kwargs)
        super().update(changes)
        self._save(changes)

    def clear(self) -> None:
        super().clear()
        clear_backup(self._journal_key)

    def pop(self, key, *default):
        result = super().pop(key, *default)
        self._save(removed=[key])
        return result
