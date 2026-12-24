#!/usr/bin/env python3
"""
ExifService - Modern EXIF data extraction service with instance-based caching.
Replaces global variables with instance variables for better thread safety and testability.
"""
from __future__ import annotations

import contextlib
import os
import re
import threading
import subprocess
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from .logger_util import get_logger
log = get_logger()

# EXIF processing imports
try:
    import exiftool
    EXIFTOOL_AVAILABLE = True
except ImportError:
    EXIFTOOL_AVAILABLE = False

# "-charset filename=utf8" makes ExifTool treat file names as UTF-8 (on
# Windows it otherwise uses the ANSI code page, so names with characters
# outside it silently fail). The pipe to the persistent ExifTool process must
# then be UTF-8 too - PyExifTool defaults to the locale encoding (cp1252 on
# most Windows systems).
EXIFTOOL_CHARSET_ARGS = ["-charset", "filename=utf8"]
EXIFTOOL_COMMON_ARGS = ["-G", "-n", *EXIFTOOL_CHARSET_ARGS]
EXIFTOOL_ENCODING = "utf-8"


def argfile_safe(value) -> bool:
    """False if *value* cannot be passed to ExifTool as one argument line.

    Argument files (``-@``) and the pipe to the persistent ExifTool process
    carry one argument per line, so a line break (or NUL) in a file name or
    a tag value would turn the rest into further ExifTool options - with
    write access to the user's files. A name that is not valid UTF-8 (Linux,
    e.g. from an old Latin-1 archive) cannot be written to an argument file.
    """
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    return not any(c in text for c in "\r\n\0") and _is_unicode(text)


def _is_unicode(text: str) -> bool:
    """False if *text* contains undecodable bytes (as lone surrogates)."""
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _read_argument(path: str):
    """*path* for a read through PyExifTool: raw bytes if it is not valid UTF-8."""
    return path if _is_unicode(path) else os.fsencode(path)


def argfile_path_line(path: str) -> str:
    """*path* as an argument line: a (relative) name starting with "-" or
    "#" would be read as an option or a comment."""
    return f"./{path}" if path[:1] in ("-", "#") else path


@contextlib.contextmanager
def keep_mtime_fraction(file_paths):
    """Put back the fraction of a second of the files' modification times.

    ExifTool's ``-P`` keeps them to the full second only. A time that differs
    by more than that was changed on purpose and stays.
    """
    before = {}
    for path in file_paths:
        try:
            before[path] = os.stat(path).st_mtime_ns
        except OSError:
            pass
    try:
        yield
    finally:
        for path, mtime in before.items():
            try:
                now = os.stat(path)
                if 0 < abs(now.st_mtime_ns - mtime) < 1_000_000_000:
                    os.utime(path, ns=(now.st_atime_ns, mtime))
            except OSError as e:
                log.debug(f"Could not restore the exact modification time of {path}: {e}")


def run_exiftool_on_files(exiftool_path: str, options: list[str], file_paths: list[str],
                          timeout: int = 60) -> subprocess.CompletedProcess:
    """Run one ExifTool command on several files (same options for all).

    File names go through a UTF-8 argument file (``-@``) rather than the
    command line: on Windows, Perl receives command-line arguments in the
    ANSI code page, which cannot represent every file name (e.g. emoji or
    non-Latin scripts), no matter which ``-charset`` is given. This also
    avoids the Windows command-line length limit.

    Names that cannot be one argument line (see :func:`argfile_safe`) are
    left out; callers verify their files' results anyway.
    """
    import tempfile

    safe_paths = [p for p in file_paths if argfile_safe(p)]
    if len(safe_paths) < len(file_paths):
        log.warning(f"Skipped {len(file_paths) - len(safe_paths)} file(s) with unsupported characters in the name")
    if not safe_paths:
        return subprocess.CompletedProcess(
            [exiftool_path, *options], 1, "", "Unsupported characters in file name"
        )

    fd, argfile = tempfile.mkstemp(prefix="renamepy_", suffix=".args")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(argfile_path_line(p) for p in safe_paths) + "\n")
        with keep_mtime_fraction(safe_paths):
            return subprocess.run(
                [exiftool_path, *options, *EXIFTOOL_CHARSET_ARGS, "-@", argfile],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
    finally:
        try:
            os.remove(argfile)
        except OSError:
            pass


def run_exiftool_on_file(exiftool_path: str, options: list[str], file_path: str,
                         timeout: int = 60) -> subprocess.CompletedProcess:
    """Run a one-shot ExifTool command on a single file (see run_exiftool_on_files)."""
    return run_exiftool_on_files(exiftool_path, options, [file_path], timeout)


def exiftool_write_timeout(file_paths, base: int = 60, per_file: int = 2,
                           min_bytes_per_second: int = 5 * 1024 * 1024) -> int:
    """Timeout in seconds for an ExifTool write to *file_paths*.

    A write rewrites every file completely, so the time it needs grows with
    the bytes, not just the number of files (a chunk of videos can be many
    GB). Sizes that cannot be read count as 0.
    """
    total_size = 0
    for path in file_paths:
        try:
            total_size += os.path.getsize(path)
        except OSError:
            pass
    return int(base + per_file * len(file_paths) + total_size / min_bytes_per_second)


# ExifTool writes "<file>_exiftool_tmp" and replaces the file with it when done.
EXIFTOOL_TMP_SUFFIX = "_exiftool_tmp"


def existing_exiftool_tmp_files(file_paths) -> set[str]:
    """ExifTool temporary files that currently exist next to *file_paths*."""
    return {p + EXIFTOOL_TMP_SUFFIX for p in file_paths if os.path.exists(p + EXIFTOOL_TMP_SUFFIX)}


def remove_exiftool_tmp_files(file_paths, keep=frozenset()) -> None:
    """Best-effort removal of the temporary files of a killed ExifTool write.

    Temporary files in *keep* existed before the write and are left alone:
    they are not ours and may be all that is left of an earlier crash.
    """
    for path in file_paths:
        tmp = path + EXIFTOOL_TMP_SUFFIX
        if tmp in keep:
            continue
        try:
            os.remove(tmp)
            log.info(f"Removed ExifTool leftover {tmp!r}")
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning(f"Could not remove ExifTool leftover {tmp!r}: {e}")


def new_exiftool_helper(executable: str | None = None):
    """Create an ExifToolHelper with the application's common arguments.

    ``check_execute=False``: ExifTool exits non-zero if *any* file of a call
    is unreadable, and the helper would then raise for the whole batch.
    Unreadable files instead come back as an entry with ``ExifTool:Error``
    (see :func:`usable_metadata`).
    """
    kwargs = {
        "common_args": list(EXIFTOOL_COMMON_ARGS),
        "encoding": EXIFTOOL_ENCODING,
        "check_execute": False,
    }
    if executable and os.path.exists(executable):
        kwargs["executable"] = executable
    helper = exiftool.ExifToolHelper(**kwargs)
    _refuse_line_breaks(helper)
    return helper


def _refuse_line_breaks(helper) -> None:
    """Make *helper* refuse arguments that contain a line break.

    PyExifTool sends the arguments to the persistent process separated by
    newlines (the same as an argument file), so a file name with a line
    break would inject options into a *read* - including tag assignments,
    which make ExifTool write. The read then fails for that file (callers
    treat it as unreadable) instead.
    """
    execute = helper.execute

    def checked_execute(*params, **kwargs):
        if not all(argfile_safe(param) for param in params):
            raise ValueError("Unsupported characters in file name")
        return execute(*params, **kwargs)

    helper.execute = checked_execute


def usable_metadata(meta) -> dict:
    """*meta* as returned by ExifTool, or ``{}`` for a file it could not read."""
    if not isinstance(meta, dict) or "ExifTool:Error" in meta:
        return {}
    return meta


# Capture date/time tags in priority order (ExifTool "-G" group-0 names).
# Videos carry no EXIF block: QuickTime:CreationDate (Apple "Keys") holds
# local time with a zone offset, QuickTime:CreateDate is the generic creation
# date. The unprefixed names cover callers that read without "-G".
CAPTURE_DATE_FIELDS = (
    "EXIF:DateTimeOriginal",
    "EXIF:CreateDate",
    "XMP:DateTimeOriginal",
    "XMP:CreateDate",
    "QuickTime:CreationDate",
    "QuickTime:CreateDate",
    "QuickTime:MediaCreateDate",
    "DateTimeOriginal",
    "CreateDate",
)

_SUBSECOND_TAGS = {
    "EXIF:DateTimeOriginal": "EXIF:SubSecTimeOriginal",
    "EXIF:CreateDate": "EXIF:SubSecTimeDigitized",
}

_DATETIME_RE = re.compile(
    r"^(\d{4})[:\-](\d{2})[:\-](\d{2})"
    r"(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?"
    r"\s*(Z|[+-]\d{2}:?\d{2})?"
)


def parse_exif_datetime(value) -> datetime | None:
    """Parse an EXIF/QuickTime date string.

    Accepts "YYYY:MM:DD HH:MM:SS" plus optional sub-seconds and time zone
    ("2024:05:01 12:00:00.123+02:00"), or a date alone. Returns None for
    unparseable or placeholder values such as "0000:00:00 00:00:00". A zone
    offset, if present, is kept (aware datetime) so the wall-clock date stays
    the one where the picture was taken.
    """
    if value is None or isinstance(value, bool):
        return None
    match = _DATETIME_RE.match(str(value).strip())
    if not match:
        return None
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if year == 0 or month == 0 or day == 0:
        return None
    hour = int(match.group(4) or 0)
    minute = int(match.group(5) or 0)
    second = int(match.group(6) or 0)
    try:
        dt = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    zone = match.group(7)
    if zone:
        if zone == "Z":
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            sign = -1 if zone[0] == "-" else 1
            digits = zone[1:].replace(":", "")
            offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:4]))
            dt = dt.replace(tzinfo=timezone(sign * offset))
    return dt


def format_exposure_time(value) -> str | None:
    """Format an exposure time the way ExifTool prints it ("1/60s", "0.3s", "2s").

    ``int(1/x)`` truncates 1/0.0166666666666667 (ExifTool's numeric value for
    1/60 s) to 59, so round like ExifTool's own PrintConv instead.
    """
    try:
        if isinstance(value, str) and "/" in value:
            num, den = value.split("/", 1)
            seconds = float(num) / float(den)
        else:
            seconds = float(value)
    except (ValueError, TypeError, ZeroDivisionError):
        return None
    if seconds <= 0:
        return None
    if seconds < 0.25001:
        return f"1/{int(0.5 + 1 / seconds)}s"
    return f"{seconds:.1f}".rstrip("0").rstrip(".") + "s"


class ExifService:
    """
    Service class for EXIF data extraction and caching.
    Replaces global variables with instance variables for better thread safety and testability.
    """
    
    def __init__(self, exiftool_path=None):
        """
        Initialize the EXIF service with optional exiftool path
        
        Args:
            exiftool_path: Path to exiftool executable. If None, will auto-detect.
        """
        # Instance variables instead of globals
        self._cache: OrderedDict = OrderedDict()
        self._cache_lock = threading.Lock()
        self._cache_max_size = 10000  # Prevent unbounded memory growth
        self._exiftool_instance = None
        self._exiftool_lock = threading.Lock()  # Thread safety for ExifTool instance
        self._exiftool_path = exiftool_path or self._find_exiftool_path()
        
        # Set default method based on availability
        self.current_method = "exiftool" if EXIFTOOL_AVAILABLE else None
    
    @staticmethod
    def _find_exiftool_path():
        """Find ExifTool executable.
        
        Delegates to exif_processor.find_exiftool_path() which performs
        thorough search with verification (project dir, legacy paths,
        system PATH, common Windows locations).
        """
        # Import lazily to avoid circular import at module load time
        from .exif_processor import find_exiftool_path
        return find_exiftool_path()
    
    def clear_cache(self) -> None:
        """Clear the EXIF cache for fresh processing."""
        with self._cache_lock:
            self._cache.clear()

    # ------------------------------------------------------------------
    # Batch extraction — reduces N ExifTool IPC calls to ceil(N/chunk)
    # ------------------------------------------------------------------

    def batch_get_raw_metadata(
        self, file_paths: list[str], chunk_size: int = 50, *,
        progress=None, is_cancelled=None,
    ) -> dict[str, dict]:
        """Batch-extract raw EXIF metadata for many files at once.

        Instead of one ExifTool IPC round-trip per file, this sends
        *chunk_size* file paths in a single ``get_metadata()`` call.
        For 300 files with chunk_size=50 this is 6 calls instead of 300.

        Args:
            file_paths: List of file paths to extract metadata from.
            chunk_size: Files per ExifTool batch call (default 50).
            progress: Optional ``progress(done, total)``, called before the
                first chunk and after every chunk (``total`` = all files).
            is_cancelled: Optional callable; when it returns True no further
                chunk is read and the files read so far are returned.

        Returns:
            Dict mapping each input file path to its raw metadata dict.
            Files that fail return an empty dict; after a cancel, files
            that were not read yet are missing.
        """
        results: dict[str, dict] = {}
        if not file_paths:
            return results

        # Normalize paths and filter to existing files
        path_pairs: list[tuple[str, str]] = []
        for fp in file_paths:
            norm = os.path.normpath(fp)
            if os.path.exists(norm):
                path_pairs.append((norm, fp))
            else:
                results[fp] = {}

        exiftool_path = self._exiftool_path
        temp_helper = None  # own process for threads that may not use the shared one
        total = len(file_paths)
        done = total - len(path_pairs)  # missing files need no read
        if progress is not None:
            progress(done, total)

        try:
            for i in range(0, len(path_pairs), chunk_size):
                if is_cancelled is not None and is_cancelled():
                    break
                chunk = path_pairs[i : i + chunk_size]
                # ExifTool reports a name that is not valid UTF-8 altered, so
                # its result could not be matched: read those one by one
                readable = [pair for pair in chunk if _is_unicode(pair[0])]
                chunk_norms = [norm for norm, _orig in readable]

                try:
                    batch_meta = None if readable else []
                    with self._exiftool_lock:
                        if readable and self._ensure_exiftool_running(exiftool_path):
                            batch_meta = self._exiftool_instance.get_metadata(chunk_norms)
                    if batch_meta is None:
                        if temp_helper is None:
                            temp_helper = new_exiftool_helper(exiftool_path)
                            temp_helper.__enter__()
                        batch_meta = temp_helper.get_metadata(chunk_norms)
                    results.update(self._map_batch_results(readable, batch_meta))
                except Exception as e:
                    # Usually one unreadable file makes ExifTool exit non-zero
                    # for the whole chunk; the process itself is fine.
                    log.warning(f"Batch ExifTool failed for chunk, falling back to per-file: {e}")
                for norm, orig in chunk:
                    if orig not in results:
                        results[orig] = self._read_single(norm, exiftool_path, temp_helper)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        finally:
            if temp_helper is not None:
                try:
                    temp_helper.__exit__(None, None, None)
                except Exception:
                    pass

        return results

    @staticmethod
    def _map_batch_results(chunk: list[tuple[str, str]], batch_meta: list[dict]) -> dict[str, dict]:
        """Assign ExifTool results to the requested paths.

        Matches by SourceFile (robust if ExifTool skips a file); falls back to
        the order of the results when SourceFile is missing.
        """
        if all(isinstance(meta, dict) and meta.get("SourceFile") for meta in batch_meta):
            by_norm = {os.path.normpath(str(meta["SourceFile"])): meta for meta in batch_meta}
            return {orig: usable_metadata(by_norm.get(norm)) for norm, orig in chunk}
        return {orig: usable_metadata(meta) for (_norm, orig), meta in zip(chunk, batch_meta)}

    def _read_single(self, normalized_path: str, exiftool_path, helper=None) -> dict:
        """Read one file with *helper* (if given) or the shared/temporary process."""
        try:
            if helper is not None:
                return usable_metadata(helper.get_metadata([_read_argument(normalized_path)])[0])
            return self._get_exiftool_metadata_shared(normalized_path, exiftool_path)
        except Exception as e:
            log.debug(f"Per-file ExifTool fallback failed for {normalized_path}: {e}")
            return {}

    # ------------------------------------------------------------------
    # Static helpers — parse fields from an already-fetched raw dict
    # ------------------------------------------------------------------

    @staticmethod
    def parse_datetime_from_raw(meta: dict) -> datetime | None:
        """Return the capture date/time from raw metadata (images and videos)."""
        if not meta:
            return None
        for field in CAPTURE_DATE_FIELDS:
            dt = parse_exif_datetime(meta.get(field))
            if dt is not None:
                return dt
        return None

    @staticmethod
    def parse_subseconds_from_raw(meta: dict) -> float:
        """Fraction of a second of the capture time (0.0 if not recorded)."""
        for field in CAPTURE_DATE_FIELDS:
            value = (meta or {}).get(field)
            if parse_exif_datetime(value) is None:
                continue
            # EXIF keeps the fraction in a tag of its own, others in the date
            subsec_tag = _SUBSECOND_TAGS.get(field)
            if subsec_tag:
                digits = str(meta.get(subsec_tag, "")).strip()
            else:
                match = re.search(r":\d{2}\.(\d+)", str(value))
                digits = match.group(1) if match else ""
            return float(f"0.{digits}") if digits.isascii() and digits.isdigit() else 0.0
        return 0.0

    @staticmethod
    def parse_date_from_raw(meta: dict) -> str | None:
        """Extract date string (YYYYMMDD) from raw EXIF metadata."""
        dt = ExifService.parse_datetime_from_raw(meta)
        return dt.strftime("%Y%m%d") if dt else None

    @staticmethod
    def parse_camera_from_raw(meta: dict) -> str | None:
        """Extract camera model from raw EXIF metadata."""
        camera = meta.get("EXIF:Model") or meta.get("Model")
        if camera:
            return str(camera).replace(" ", "-")
        return None

    @staticmethod
    def parse_lens_from_raw(meta: dict) -> str | None:
        """Extract lens model from raw EXIF metadata."""
        lens = (
            meta.get("EXIF:LensModel")
            or meta.get("LensModel")
            or meta.get("LensInfo")
        )
        if lens:
            return str(lens).replace(" ", "-")
        return None

    @staticmethod
    def parse_all_metadata_from_raw(meta: dict) -> dict:
        """Extract all relevant metadata fields from raw EXIF dict.

        Returns dict with keys: aperture, iso, focal_length, shutter_speed,
        camera, lens — same format as ``get_all_metadata()``.
        """
        metadata: dict = {}
        if not meta:
            return metadata

        # Aperture
        aperture = meta.get("EXIF:FNumber") or meta.get("FNumber") or meta.get("EXIF:ApertureValue")
        if aperture:
            try:
                if isinstance(aperture, str) and "/" in aperture:
                    num, den = aperture.split("/")
                    aperture_val = float(num) / float(den)
                else:
                    aperture_val = float(aperture)
                metadata["aperture"] = f"f{aperture_val:.1f}".replace(".0", "")
            except (ValueError, TypeError, ZeroDivisionError):
                pass

        # ISO
        iso = meta.get("EXIF:ISO") or meta.get("ISO")
        if iso:
            metadata["iso"] = str(iso)

        # Focal length
        focal = meta.get("EXIF:FocalLength") or meta.get("FocalLength")
        if focal:
            try:
                if isinstance(focal, str) and "/" in focal:
                    num, den = focal.split("/")
                    focal_val = float(num) / float(den)
                else:
                    focal_val = float(focal)
                metadata["focal_length"] = f"{focal_val:.0f}mm"
            except (ValueError, TypeError, ZeroDivisionError):
                pass

        # Shutter speed
        shutter = meta.get("EXIF:ExposureTime") or meta.get("ExposureTime")
        if shutter:
            formatted = format_exposure_time(shutter)
            if formatted:
                metadata["shutter_speed"] = formatted

        # Camera
        camera = meta.get("EXIF:Model") or meta.get("Model")
        if camera:
            metadata["camera"] = str(camera).replace(" ", "-")

        # Lens
        lens = meta.get("EXIF:LensModel") or meta.get("LensModel")
        if lens:
            metadata["lens"] = str(lens).replace(" ", "-")

        return metadata

    def _evict_cache_if_needed(self) -> None:
        """Evict oldest cache entries if cache exceeds max size.

        Must be called while holding ``_cache_lock``.
        """
        if len(self._cache) > self._cache_max_size:
            # Remove oldest 20% of entries
            evict_count = self._cache_max_size // 5
            keys_to_remove = list(self._cache.keys())[:evict_count]
            for key in keys_to_remove:
                del self._cache[key]
    
    def cleanup(self) -> None:
        """Clean up the ExifTool instance when done with batch processing.

        OPTIMIZATION: Only call this when app closes, not after each operation!
        """
        with self._exiftool_lock:
            if self._exiftool_instance is not None:
                try:
                    self._exiftool_instance.__exit__(None, None, None)
                    log.info("ExifTool instance cleaned up successfully")
                except Exception as e:
                    log.warning(f"Error during ExifTool cleanup: {e}")
                finally:
                    self._exiftool_instance = None
    
    def get_cached_exif_data(self, file_path, method=None, exiftool_path=None):
        """
        Get EXIF data with intelligent caching based on file modification time
        
        Args:
            file_path: Path to the image file
            method: 'exiftool' (only supported method, defaults to self.current_method)
            exiftool_path: Path to exiftool (defaults to self._exiftool_path)
        
        Returns:
            (date, camera, lens) tuple
        """
        return self._cached_basic(file_path, method, exiftool_path, self._extract_exif_fields_with_retry)
    
    def get_selective_cached_exif_data(self, file_path, method=None, exiftool_path=None,
                                      need_date=True, need_camera=False, need_lens=False):
        """
        Get EXIF data with intelligent caching.
        
        Always fetches all three fields (date, camera, lens) from ExifTool since
        the IPC cost is the same regardless. Shares the cache with
        :meth:`get_cached_exif_data`.
        
        Args:
            file_path: Path to the image file
            method: 'exiftool' (only supported method, defaults to self.current_method)
            exiftool_path: Path to exiftool executable (defaults to self._exiftool_path)
            need_date: Whether to extract date information
            need_camera: Whether to extract camera model
            need_lens: Whether to extract lens model
        
        Returns:
            (date, camera, lens) - only requested fields are populated, others are None
        """
        # The cache holds all three fields, whichever were asked for now
        date_val, camera_val, lens_val = self._cached_basic(
            file_path, method, exiftool_path,
            lambda path, method_, tool: self._extract_selective_exif_fields(
                path, method_, tool, need_date=True, need_camera=True, need_lens=True),
        )
        return (
            date_val if need_date else None,
            camera_val if need_camera else None,
            lens_val if need_lens else None,
        )

    @classmethod
    def _basic_fields(cls, meta: dict) -> tuple:
        """(date YYYYMMDD, camera, lens) parsed from one raw metadata dict."""
        return cls.parse_date_from_raw(meta), cls.parse_camera_from_raw(meta), cls.parse_lens_from_raw(meta)

    def _cached_basic(self, file_path, method, exiftool_path, extract) -> tuple:
        """(date, camera, lens) of a file, cached by (normalized path, mtime, method).

        *extract* reads the file and returns the tuple, or None if the file
        could not be read right now - that is not cached, so a transient
        failure does not stick as "no metadata" until the cache is cleared.
        """
        method = method or self.current_method
        exiftool_path = exiftool_path or self._exiftool_path
        try:
            normalized_path = os.path.normpath(file_path)
            if not os.path.exists(normalized_path):
                log.warning(f"File not found: {normalized_path}")
                return None, None, None

            cache_key = (normalized_path, os.path.getmtime(normalized_path), method)
            with self._cache_lock:
                if cache_key in self._cache:
                    self._cache.move_to_end(cache_key)  # LRU: mark as recently used
                    return self._cache[cache_key]

            result = extract(normalized_path, method, exiftool_path)
            if result is None:
                return None, None, None
            result = tuple(result)
            with self._cache_lock:
                self._evict_cache_if_needed()
                self._cache[cache_key] = result
            return result
        except Exception as e:
            log.debug(f"Cached EXIF extraction failed for {file_path}: {e}")
            return None, None, None
    
    def _get_exiftool_metadata_shared(self, image_path, exiftool_path=None):
        """
        PERFORMANCE OPTIMIZATION: Use a shared ExifTool instance to avoid
        the overhead of starting/stopping ExifTool for each file.
        """
        # CRITICAL FIX: Normalize path to prevent double backslashes
        normalized_path = os.path.normpath(image_path)
        
        # Verify file exists
        if not os.path.exists(normalized_path):
            log.warning(f"get_exiftool_metadata_shared: File not found: {normalized_path}")
            return {}
        
        # Use instance exiftool path if not provided
        exiftool_path = exiftool_path or self._exiftool_path
        
        try:
            with self._exiftool_lock:
                if self._ensure_exiftool_running(exiftool_path):
                    return usable_metadata(self._exiftool_instance.get_metadata(
                        [_read_argument(normalized_path)])[0])
        except Exception as e:
            # get_metadata raises for an unreadable file although the shared
            # process is fine; only a dead process is replaced (on next use).
            log.debug(f"Shared ExifTool read failed for {normalized_path}: {e}")

        # Not allowed to use/start the shared process here, or it failed:
        # use a temporary process for this one read.
        try:
            with new_exiftool_helper(exiftool_path) as et:
                return usable_metadata(et.get_metadata([_read_argument(normalized_path)])[0])
        except Exception as e2:
            log.warning(f"Could not read metadata of {normalized_path}: {e2}")
            return {}

    def _ensure_exiftool_running(self, exiftool_path: str | None = None) -> bool:
        """Make sure the shared ExifTool process is running.

        MUST be called while holding ``_exiftool_lock``.

        The process is only *started* from the main thread. On Linux,
        PyExifTool starts ExifTool with PR_SET_PDEATHSIG, which kills the
        child when the *thread* that started it ends - a process started in
        a worker thread dies with that thread, and a read in progress then
        hangs forever. Worker threads use the shared process if it is
        already running, otherwise a temporary one.

        Returns:
            True if the shared process can be used by the calling thread.
        """
        exiftool_path = exiftool_path or self._exiftool_path
        instance = self._exiftool_instance

        if instance is not None:
            same_path = os.path.normpath(self._exiftool_path or '') == os.path.normpath(exiftool_path or '')
            if same_path and getattr(instance, "running", True):
                return True  # Already running with correct path
            # Stale (other path) or died: close it
            self._kill_exiftool_instance()

        if threading.current_thread() is not threading.main_thread():
            return False

        # Create & start new instance
        self._exiftool_instance = new_exiftool_helper(exiftool_path)
        if exiftool_path and os.path.exists(exiftool_path):
            log.info(f"Created ExifTool instance with: {exiftool_path}")
        else:
            log.info("Created default ExifTool instance")

        self._exiftool_path = exiftool_path
        self._exiftool_instance.__enter__()
        return True

    def _kill_exiftool_instance(self) -> None:
        """Terminate the shared ExifTool process.

        MUST be called while holding ``_exiftool_lock``.
        Uses ``__exit__`` for proper cleanup (matching ``__enter__`` in
        ``_ensure_exiftool_running``), with ``terminate()`` as fallback.
        """
        if self._exiftool_instance is not None:
            try:
                self._exiftool_instance.__exit__(None, None, None)
            except Exception:
                try:
                    self._exiftool_instance.terminate()
                except Exception:
                    pass
            self._exiftool_instance = None
    
    def _read_basic_fields(self, image_path, method, exiftool_path=None):
        """(date, camera, lens) read from the file, or None if it could not be read."""
        if method != "exiftool":
            log.warning(f"Unsupported EXIF method: {method}")
            return None, None, None
        meta = self._get_exiftool_metadata_shared(image_path, exiftool_path)
        return self._basic_fields(meta) if meta else None

    def _extract_exif_fields_with_retry(self, image_path, method, exiftool_path=None, max_retries=3):
        """(date, camera, lens) of one file, uncached; None if it could not be read.

        *max_retries* is kept for callers: a failed read is not retried here
        (``_get_exiftool_metadata_shared`` already falls back to a temporary
        process) but also not cached, so the next call reads again.
        """
        return self._read_basic_fields(image_path, method, exiftool_path)
    
    def _extract_selective_exif_fields(self, image_path, method, exiftool_path=None,
                                      need_date=True, need_camera=False, need_lens=False):
        """
        Like :meth:`_extract_exif_fields_with_retry`, with unrequested fields None.
        
        Returns:
            (date, camera, lens) - only requested fields are populated, or None
            if the file could not be read
        """
        if not any([need_date, need_camera, need_lens]):
            return None, None, None
        result = self._read_basic_fields(image_path, method, exiftool_path)
        if result is None:
            return None
        date, camera, lens = result
        return (
            date if need_date else None,
            camera if need_camera else None,
            lens if need_lens else None,
        )
    
    def get_all_metadata(self, file_path, method=None, exiftool_path=None):
        """Extract all relevant metadata for filename generation.

        Delegates parsing to :meth:`parse_all_metadata_from_raw` to avoid
        duplicated extraction logic.

        Returns:
            dict with keys: aperture, iso, focal_length, shutter_speed, camera, lens.
        """
        method = method or self.current_method
        exiftool_path = exiftool_path or self._exiftool_path
        
        try:
            normalized_path = os.path.normpath(file_path)
            
            if not os.path.exists(normalized_path):
                return {}
            
            if method == "exiftool" and EXIFTOOL_AVAILABLE:
                meta = self._get_exiftool_metadata_shared(normalized_path, exiftool_path)
                return self.parse_all_metadata_from_raw(meta) if meta else {}
            
            return {}
        except Exception as e:
            log.error(f"Error extracting metadata from {file_path}: {e}")
            return {}
    
    def extract_raw_exif(self, file_path):
        """Extract raw EXIF data dictionary"""
        if self.current_method == "exiftool":
            return self._get_exiftool_metadata_shared(file_path, self._exiftool_path)
        return {}
    
    def is_exiftool_available(self):
        """Check if ExifTool is available"""
        return EXIFTOOL_AVAILABLE and self.current_method == "exiftool"
