#!/usr/bin/env python3
"""
Constants and utility functions for the RenameFiles application.
"""
from __future__ import annotations

import os
import re
from .logger_util import get_logger
log = get_logger()

def natural_sort_key(filename: str) -> list:
    """Generate a sort key for natural sorting (handles numbers correctly).

    Example:
        DSC00001 comes before DSC00009.
    """
    def convert(text: str) -> int | str:
        return int(text) if text.isdigit() else text.lower()
    
    return [convert(c) for c in re.split(r'(\d+)', filename)]

class FileConstants:
    """Constants for file processing"""
    
    # File extension constants
    RAW_EXTENSIONS = [
        '.cr2', '.cr3', '.nef', '.arw', '.orf', '.rw2', '.dng', '.raw', '.sr2', '.pef', '.raf',
        '.3fr', '.erf', '.kdc', '.mos', '.nrw', '.srw', '.x3f'
    ]

    IMAGE_EXTENSIONS = [
        '.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif', '.gif',
        '.heic', '.heif', '.avif', '.webp',
        *RAW_EXTENSIONS,
    ]

    VIDEO_EXTENSIONS = [
        '.mp4', '.mov', '.avi', '.mkv', '.m4v', '.3gp', '.wmv', '.flv', '.webm', 
        '.mpg', '.mpeg', '.m2v', '.mts', '.m2ts', '.ts', '.vob', '.asf', '.rm', 
        '.rmvb', '.f4v', '.ogv'
    ]

    # Combined list for media files (images + videos)
    MEDIA_EXTENSIONS = IMAGE_EXTENSIONS + VIDEO_EXTENSIONS

# Legacy constants for backward compatibility
IMAGE_EXTENSIONS = FileConstants.IMAGE_EXTENSIONS
VIDEO_EXTENSIONS = FileConstants.VIDEO_EXTENSIONS
MEDIA_EXTENSIONS = FileConstants.MEDIA_EXTENSIONS

def is_image_file(filename: str) -> bool:
    """Returns True if the file is an image or RAW file based on its extension."""
    return os.path.splitext(filename)[1].lower() in IMAGE_EXTENSIONS

def is_video_file(filename: str) -> bool:
    """Returns True if the file is a video file based on its extension."""
    return os.path.splitext(filename)[1].lower() in VIDEO_EXTENSIONS

def is_media_file(filename: str) -> bool:
    """Returns True if the file is a media file (image, RAW, or video) based on its extension."""
    return os.path.splitext(filename)[1].lower() in MEDIA_EXTENSIONS

# Directories created by NAS systems / OSes that contain thumbnails or
# metadata copies of the user's photos - renaming files inside them corrupts
# the owning application's index.
_SYSTEM_DIR_NAMES = {'@eadir', '#recycle', '.@__thumb', '$recycle.bin', 'system volume information'}


def is_system_artifact(filename: str) -> bool:
    """True for macOS AppleDouble files (``._DSC0001.ARW``) that carry a
    media extension but are really resource-fork metadata of another file."""
    return os.path.basename(filename).startswith('._')


# Sidecar files written by raw converters / cameras next to a photo. They are
# renamed along with it, otherwise edits (Lightroom/darktable .xmp,
# RawTherapee .pp3, DxO .dop, Apple .aae) or video thumbnails (.thm) end up
# orphaned. Both naming styles exist: "IMG_0001.xmp" and "IMG_0001.CR2.xmp".
SIDECAR_EXTENSIONS = ('.xmp', '.pp3', '.dop', '.aae', '.thm')


def find_sidecars(photo_path: str, names: dict[str, str] | None = None) -> list[tuple[str, str, str]]:
    """Sidecar files next to *photo_path*.

    Args:
        photo_path: The photo.
        names: Optional ``{lower-case name: actual name}`` listing of the
            photo's folder (avoids listing the folder once per photo).

    Returns:
        ``(sidecar_path, kind, suffix)`` tuples: *kind* is ``"name"`` for
        ``IMG_0001.CR2.xmp`` and ``"stem"`` for ``IMG_0001.xmp``; *suffix*
        is the part after the photo's name/stem (e.g. ``".xmp"``).
    """
    directory = os.path.dirname(photo_path)
    if names is None:
        try:
            names = {name.lower(): name for name in os.listdir(directory or '.')}
        except OSError:
            return []
    base = os.path.basename(photo_path)
    stem = os.path.splitext(base)[0]
    found = []
    for kind, prefix in (("name", base), ("stem", stem)):
        for ext in SIDECAR_EXTENSIONS:
            actual = names.get((prefix + ext).lower())
            if actual:
                found.append((os.path.join(directory, actual), kind, actual[len(prefix):]))
    return found


def sidecar_target(photo_target: str, kind: str, suffix: str) -> str:
    """Name a sidecar gets when its photo is renamed to *photo_target*."""
    base = os.path.basename(photo_target)
    prefix = base if kind == "name" else os.path.splitext(base)[0]
    return os.path.join(os.path.dirname(photo_target), prefix + suffix)


def media_file_dialog_filter() -> str:
    """Build a QFileDialog name filter covering every supported extension.

    Lists upper-case variants too because native file dialogs on Linux
    (GTK / xdg portal) match patterns case-sensitively, and cameras write
    upper-case extensions (``DSC0001.JPG``, ``.ARW``).
    """
    patterns = []
    for ext in MEDIA_EXTENSIONS:
        patterns.append(f"*{ext}")
        patterns.append(f"*{ext.upper()}")
    return f"Media Files ({' '.join(patterns)});;All Files (*)"


def scan_directory_recursive(directory):
    """
    Recursively scan directory for media files (images and videos) in all subdirectories.
    Uses followlinks=False to prevent symlink loops and duplicate counting.
    Handles per-directory permission errors gracefully so that inaccessible
    subdirectories do not abort the entire scan. Hidden directories, NAS
    thumbnail folders (e.g. Synology ``@eaDir``) and AppleDouble ``._*``
    files are skipped.

    Returns a sorted list of all media file paths found.
    """
    media_files = []
    try:
        for root, dirs, files in os.walk(directory, followlinks=False, onerror=lambda e: log.warning(f"Cannot access directory: {e}")):
            dirs[:] = [
                d for d in dirs
                if not d.startswith('.') and d.lower() not in _SYSTEM_DIR_NAMES
            ]
            for file in files:
                if is_media_file(file) and not is_system_artifact(file):
                    full_path = os.path.join(root, file)
                    media_files.append(full_path)
    except Exception as e:
        log.warning(f"Error scanning directory {directory}: {e}")
    
    return sorted(media_files, key=lambda x: (os.path.dirname(x), natural_sort_key(os.path.basename(x))))

def sanitize_filename(filename: str) -> str:
    """Sanitize filename by removing/replacing invalid characters.

    Ensures compatibility across Windows, macOS, and Linux filesystems.

    Args:
        filename: The raw filename to sanitize.

    Returns:
        A sanitized filename string (may be empty if nothing remains).
    """
    # First check if filename is only whitespace - return empty string instead of 'unnamed_file'
    if not filename or filename.isspace():
        return ""
    
    # Remove/replace invalid characters for Windows/Unix
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, '_')
    
    # Remove control characters (ASCII 0-31) and replace with underscore
    filename = ''.join(char if ord(char) >= 32 else '_' for char in filename)
    
    # Remove trailing and leading dots and spaces (Windows issue)
    filename = filename.strip('. ')
    
    # Remove multiple consecutive underscores and spaces
    filename = re.sub(r'_+', '_', filename)
    filename = re.sub(r'\s+', ' ', filename)  # Collapse multiple spaces
    filename = filename.strip()  # Remove leading/trailing spaces again
    
    # Only use 'unnamed_file' for actual file names, not for components
    # Return empty string if sanitization resulted in empty content
    if not filename or filename == '_':
        return ""
    
    # Limit length to prevent filesystem issues (keep extension)
    while (excess := excess_name_length(filename)) > 0:
        base, ext = os.path.splitext(filename)
        if not base:
            break
        filename = base[:-_chars_to_cut(excess)] + ext
    
    return filename


# Longest new name. A file system allows 255 units (see _name_units); the rest
# is room for "(1)" on a conflict and for ExifTool's "_exiftool_tmp".
MAX_NAME_CHARS = 200
MAX_NAME_UNITS = 230


def _name_units(text: str) -> int:
    """Length of *text* as file systems count it: UTF-16 units on Windows,
    UTF-8 bytes elsewhere (an umlaut is 2 there, an emoji 4)."""
    if os.name == "nt":
        return len(text.encode("utf-16-le", "surrogatepass")) // 2
    return len(text.encode("utf-8", "surrogatepass"))


def excess_name_length(filename: str) -> int:
    """By how much *filename* exceeds the length limit for new names (<= 0: fits)."""
    return max(len(filename) - MAX_NAME_CHARS, _name_units(filename) - MAX_NAME_UNITS)


def _chars_to_cut(excess: int) -> int:
    """Characters to remove at once without cutting too much (1 character
    is up to 4 units); repeat until the name fits."""
    return max(1, excess // 4)


def fit_name_parts(parts, separator: str, extension: str) -> list:
    """Shorten the longest of a new name's *parts* until the name fits.

    Cutting off the end of the whole name instead would lose the sequence
    number, so that all photos of a batch end up with the same name.
    """
    parts = list(parts)
    extension = extension.ljust(5)  # RAW + .jpeg: the same cut for both
    while (excess := excess_name_length(separator.join(parts) + extension)) > 0:
        i = max(range(len(parts)), key=lambda k: len(parts[k]), default=None)
        if i is None or len(parts[i]) <= 10:
            break  # nothing but short parts: sanitize_filename cuts the end
        text = parts[i][:-min(_chars_to_cut(excess), len(parts[i]) - 10)]
        parts[i] = text.rstrip("_-. ") or text
    return parts


def sanitize_final_filename(filename):
    """
    Sanitize a complete filename, ensuring it's not empty for file operations.
    This is different from sanitize_filename which is used for components.
    """
    # First use the regular sanitization
    sanitized = sanitize_filename(filename)
    
    # If the result is empty, use a fallback name
    if not sanitized:
        return "unnamed_file"
    
    return sanitized

def validate_path_length(file_path: str) -> bool:
    """Validate that the file path is within filesystem limits.

    Checks **both** the total path length and the filename component length
    against the limits of the current operating system:

    - **Windows**: 260 chars total (classic) or 32,767 with long-path support;
      filename component max 255.
    - **macOS / Linux**: 4096 bytes total path; 255 bytes filename component.

    On Windows, long-path support is detected via the registry key
    ``HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem\\LongPathsEnabled``.

    Args:
        file_path: The full file path to validate.

    Returns:
        True if both the total path and filename lengths are within limits.
    """
    filename = os.path.basename(file_path)

    # Filename component limit is 255 on all major filesystems
    max_filename = 255

    if os.name == "nt":
        max_path = _get_windows_max_path()
    else:
        # POSIX (Linux, macOS) — PATH_MAX is typically 4096
        max_path = 4096

    return _name_units(file_path) <= max_path and _name_units(filename) <= max_filename


def _get_windows_max_path() -> int:
    """Return the effective maximum path length on Windows.

    Checks the ``LongPathsEnabled`` registry value.  If enabled, returns
    32767 (the ``\\\\?\\`` limit).  Otherwise returns 260 (MAX_PATH) minus
    a small safety buffer → **255**.

    Returns:
        Maximum total path length allowed on this system.
    """
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\FileSystem",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "LongPathsEnabled")
            if value == 1:
                return 32_767
    except (OSError, FileNotFoundError, ImportError):
        pass
    # Classic Windows MAX_PATH (260) minus a small safety buffer
    return 255

def path_key(path: str) -> str:
    """Comparable identity of a path (absolute, case-folded where the OS is)."""
    return os.path.normcase(os.path.abspath(path))


def get_safe_target_path(original_path, new_name, vacating=frozenset()):
    """
    Generate a safe target path, avoiding conflicts with existing files.
    Ignores the source file itself to allow same-name "renames".
    
    Args:
        original_path: The current file path
        new_name: The desired new filename (basename only)
        vacating: ``path_key`` values of files that are renamed away in the
            same batch (before this file): their names count as free.
        
    Returns:
        A safe target path within the same directory
        
    Raises:
        ValueError: If the new name would escape the source directory
    """
    directory = os.path.dirname(original_path)
    
    # SEC: Strip path separators and traversal components from the filename
    # Only the basename should be used — reject embedded path components
    basename_only = os.path.basename(new_name)
    if basename_only != new_name or '..' in new_name:
        log.warning(f"Path traversal attempt blocked in filename: {new_name!r}")
        new_name = basename_only
    
    new_path = os.path.join(directory, new_name)
    
    # SEC: Verify the resolved path is a direct child of the source directory.
    # Compare parents instead of a "dir + sep" prefix: for a root directory
    # (C:\, /, \\server\share\) realpath already ends with the separator.
    resolved_dir = os.path.normcase(os.path.realpath(directory))
    resolved_target = os.path.normcase(os.path.realpath(new_path))
    if os.path.dirname(resolved_target) != resolved_dir or resolved_target == resolved_dir:
        raise ValueError(
            f"Target path escapes source directory: {new_path!r}"
        )
    
    # If target is the same as source (case-insensitive on Windows), it's safe
    if os.path.normcase(original_path) == os.path.normcase(new_path):
        return new_path

    # Case-only rename on a case-insensitive filesystem (macOS APFS/HFS+,
    # where normcase() is a no-op): the "existing" target is the source
    # file itself, so this is not a conflict.
    if is_case_variant(original_path, new_path):
        return new_path

    original_key = path_key(original_path)

    def occupied(path):
        # The file's own name is free for itself (e.g. "x(1).jpg" stays)
        key = path_key(path)
        return os.path.exists(path) and key not in vacating and key != original_key

    # Check if target already exists
    if not occupied(new_path):
        return new_path
    
    # Generate alternative name if conflict exists
    base, ext = os.path.splitext(new_name)
    attempt = 1
    
    while occupied(new_path) and attempt <= 999:
        new_name_attempt = f"{base}({attempt}){ext}"
        new_path = os.path.join(directory, new_name_attempt)
        attempt += 1
    
    if attempt > 999:
        raise RuntimeError(f"Cannot generate unique filename for {new_name}")

    return new_path


def rename_order(pairs) -> list:
    """Indices of ``(source, target)`` renames in an order that can be executed.

    A rename whose target is another rename's source has to wait until that
    file has moved away, so it comes after it. The order is otherwise
    stable. Renames in a cycle (A->B, B->A) cannot all succeed in any order;
    they keep their relative order (``safe_rename`` then refuses one).
    """
    source_index = {}
    for i, (source, _target) in enumerate(pairs):
        source_index.setdefault(path_key(source), i)
    # Each rename waits for at most one other: the one moving its target away
    waits_for = {}
    for i, (_source, target) in enumerate(pairs):
        j = source_index.get(path_key(target))
        if j is not None and j != i:
            waits_for[i] = j

    order, state = [], {}
    for i in range(len(pairs)):
        chain = []
        k = i
        while k is not None and k not in state:
            state[k] = "visiting"
            chain.append(k)
            k = waits_for.get(k)
        for k in reversed(chain):
            state[k] = "done"
            order.append(k)
    return order


def order_renames(pairs):
    """``(source, target)`` renames in executable order (see :func:`rename_order`)."""
    pairs = list(pairs)
    return [pairs[i] for i in rename_order(pairs)]


def rename_cycles(pairs) -> list:
    """Cycles among ``(source, target)`` renames, as lists of indices.

    A cycle (A->B, B->A, or longer) cannot be executed without a temporary
    name. Renames whose target equals their own source are ignored.
    """
    source_index = {}
    for i, (source, _target) in enumerate(pairs):
        source_index.setdefault(path_key(source), i)
    next_of = {}
    for i, (source, target) in enumerate(pairs):
        j = source_index.get(path_key(target))
        if j is not None and j != i:
            next_of[i] = j

    cycles, state = [], {}
    for start in range(len(pairs)):
        chain = []
        k = start
        while k is not None and k not in state:
            state[k] = "visiting"
            chain.append(k)
            k = next_of.get(k)
        if k is not None and state.get(k) == "visiting":
            cycles.append(chain[chain.index(k):])
        for k in chain:
            state[k] = "done"
    return cycles


def is_case_variant(source: str, target: str) -> bool:
    """True if *target* differs from *source* only in letter case and both
    names resolve to the same file (i.e. a case-insensitive filesystem)."""
    if os.path.dirname(source) != os.path.dirname(target):
        return False
    if os.path.basename(source).lower() != os.path.basename(target).lower():
        return False
    try:
        return os.path.exists(target) and os.path.samefile(source, target)
    except OSError:
        return False


def is_case_sensitive(path: str) -> bool:
    """True if the folder of the existing file *path* can hold both
    ``IMG.jpg`` and ``img.jpg`` (depends on the file system, not the OS)."""
    base, ext = os.path.splitext(path)
    variant = base + ext.swapcase()
    if not os.path.exists(variant):
        return os.path.exists(path)
    try:
        return not os.path.samefile(path, variant)
    except OSError:
        return False


def safe_rename(source: str, target: str) -> None:
    """Rename *source* to *target* without ever overwriting an existing file.

    ``os.rename``/``shutil.move`` silently replace an existing target on
    POSIX (and ``shutil.move`` falls back to copy-and-overwrite on Windows),
    so a file that appears between planning and executing a rename would be
    destroyed. This function refuses instead.

    Raises:
        FileExistsError: If *target* already exists (and is not merely a
            case variant of *source*).
        OSError: For any other rename failure.
    """
    if os.path.normcase(os.path.abspath(source)) == os.path.normcase(os.path.abspath(target)):
        if source != target:
            os.rename(source, target)  # case-only rename on Windows
        return

    if is_case_variant(source, target):
        os.rename(source, target)
        return

    if os.path.lexists(target):
        raise FileExistsError(f"Target already exists: {target}")

    if os.name == 'nt' or os.path.islink(source):
        # os.rename on Windows never replaces an existing file. Symlinks
        # are renamed as-is (a hard link would resolve them).
        os.rename(source, target)
        return

    # POSIX: link() fails atomically with EEXIST if the target appeared in
    # the meantime, closing the check-then-rename race. Not every
    # filesystem supports hard links (FAT/exFAT SD cards, some network
    # shares), so fall back to a plain rename after the existence check.
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(target):
            raise FileExistsError(f"Target already exists: {target}")
        os.rename(source, target)
        return
    try:
        os.unlink(source)
    except OSError:
        # Leave things as they were rather than ending up with two names.
        os.unlink(target)
        raise


_WINDOWS_FORBIDDEN_CHARS = set('<>:"/\\|?*')


def is_safe_restore_name(original_name, current_path: str, recorded: bool = False) -> bool:
    """Validate a filename that an undo operation wants to restore.

    Original names can come from file metadata (XMP/EXIF), which is
    attacker-controlled for any file downloaded from elsewhere. Only accept
    a plain basename in the same directory that keeps the file's extension,
    so a crafted value like ``..\\..\\Startup\\x.bat`` or ``/etc/x`` can never
    move or re-type a file.

    Args:
        recorded: The application noted the name itself before renaming the
            file (undo journal). The file did have it, so outside Windows it
            may also contain a backslash, control characters or spaces at
            the ends. It still has to stay in the folder and keep its type.
    """
    if not isinstance(original_name, str) or not original_name:
        return False
    if original_name in ('.', '..') or '\0' in original_name:
        return False
    if len(original_name) > 255:
        return False
    if os.name == "nt":
        forbidden = _WINDOWS_FORBIDDEN_CHARS
    else:
        forbidden = {'/'} if recorded else {'/', '\\'}
    if any(c in forbidden for c in original_name):
        return False
    if (os.name == "nt" or not recorded) and (
        original_name != original_name.strip() or any(ord(c) < 32 for c in original_name)
    ):
        return False
    if os.path.isabs(original_name) or os.path.basename(original_name) != original_name:
        return False
    current_ext = os.path.splitext(current_path)[1].lower()
    return os.path.splitext(original_name)[1].lower() == current_ext
