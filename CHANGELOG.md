# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Installers
- **Miniconda/Anaconda-only Windows users got "Python not found"**: the search listed the conda folder's subfolders and missed its own `python.exe`; conda itself was only looked for on PATH. Both are now found in their default folders.
- **Project folders with `[ ]` broke the Windows install** (PowerShell read them as wildcards): every file call uses `-LiteralPath`, the ExifTool download goes through the temp folder and is unpacked with .NET (`-OutFile`/`Expand-Archive` have no literal form in PowerShell 5.1), and the app's ExifTool search escapes the path.
- **Paths with umlauts**: `activate_env.bat` is written as UTF-8 with `chcp 65001`, and Python/conda output is read as UTF-8, so the existing-environment check no longer misses an environment and lets `conda create -y` replace it.
- **conda environments come from conda-forge with Python 3.12** (Windows and Linux alike): Anaconda's `defaults` channel needs a paid licence in organisations of more than 200 people, and recent conda refuses it until its terms are accepted.
- **Unattended mode**: `install.bat -Yes` / `./install.sh --yes`, automatic without a terminal. `install.sh` no longer aborts silently without `TERM` or stdin, runs `apt-get update` only after you agreed, and uses `sudo -n` without a terminal instead of waiting for a password.
- **`install.sh` aborted when `conda` was a symlink or wrapper** (e.g. `/usr/bin/conda` on GitHub's Ubuntu runners): the conda base was guessed as two folders above the executable. It is now asked from conda (`conda info --base`), and without a usable `conda.sh` the installer falls back to a venv. New option `--venv` (like `-ForceVenv` on Windows).
- A broken environment (no working Python/pip) is offered for recreation with Yes as the default; unknown options are rejected; `install.bat` passes options through and returns the real exit code; the "start manually" hint works in PowerShell; the newest of several ExifTool versions is used.
- CI runs both installers from folders with spaces and brackets, and weekly.

### Security
- **Undo restore validates original names from file metadata**: a crafted `OriginalName`/`PreservedFileName` (e.g. `..\..\Startup\x.bat`) could move a file anywhere when clicking Restore. Only plain file names in the same folder with the same extension are accepted now; ambiguous claims (several files, one name) are skipped, and the full list is shown before restoring.
- Camera, lens and other metadata are displayed as plain text: a crafted value could make the metadata dialog load an image file.
- Removed the unused PowerShell timestamp helper, whose file-name argument was injectable (`powershell -Command` appends arguments to the script text).
- EXIF restore only writes allow-listed date tags from the on-disk journal.

### Fixed
- **Undo could write one photo's dates into another photo** that had taken over its name (moved or deleted files, restarted camera numbering). Backups now carry identifying tags of their photo; a contradicting file is left alone, and renaming to a free name drops a leftover backup stored under it.
- **Undoing a time shift left XMP dates shifted** (e.g. files edited in Lightroom): they are now backed up and restored. Files whose only dates are XMP can be shifted too. The shift changes exactly the dates it has backed up; date copies elsewhere (PNG text, video user data) are left alone.
- **Two open windows could erase each other's undo backups** when both worked at the same time. Each now writes only its own entries, and writes are locked between processes.
- **A file name that is not valid UTF-8** (Linux, e.g. from an old archive) made the app report a failed rename although all files were renamed, and its capture date was not read. The date is now read, and only that file's original name is reported as not saved to its metadata.
- **Burst shots were numbered in the wrong order when the camera's file number restarted** (DSC09999, DSC00001): fractions of a second are now used for sorting.
- **Some original names could not be restored on Linux and macOS**: names with characters only Windows forbids (`IMG 12:30:05.jpg`) and names that differ only in case (`IMG.jpg`, `img.jpg`).
- **Long names lost their sequence number**: the longest component is shortened now instead of the end of the name. Lengths are counted in bytes on Linux/macOS, so long names with umlauts no longer fail while renaming.
- **Impossible dates from file names** (`1620123456789.jpg` became `2012-34-56`): only real dates that do not start inside a longer number are used, otherwise the file date.
- **A timestamp sync left backups for files it did not change** (no capture date, or cancelled before their turn); a later undo reset their modification time.
- **Writing metadata cut the file's modification time to full seconds**, and undo could not bring the fraction back.
- A run that only synchronizes timestamps no longer reports "All files renamed successfully! 0 files processed".
- **An unreadable undo journal was replaced by an empty one**: while it cannot be read, nothing is written to it and operations that need a backup are refused.
- **Linux: shared ExifTool process could die and hang the app.** PyExifTool starts ExifTool with `PR_SET_PDEATHSIG`, which kills it when the *thread* that started it ends. A worker (rename, time shift) that restarted the shared process - e.g. after a chunk containing one unreadable file - left a process that died with the worker; a read in progress then looped forever. Only the main thread starts the shared process now, workers use it or a temporary process, a dead process is replaced, and an unreadable file no longer restarts it. Found with real camera images.
- **Restoring names from file metadata left sidecars behind** (they carry no original name of their own); sidecars matching a photo's current name now follow it on every undo.
- **Crash on any rename error**: errors are `(path, message)` tuples; the result dialog called `str.startswith` on them, and PyQt6 aborted the app (losing the in-memory undo data). A global exception hook now reports unexpected errors instead of aborting.
- **"Save original filename to metadata" wrote the same name into every file of a batch**: ExifTool applies all tag assignments of one command to all its files. Each file now gets its own `-execute` block; the name is stored in `XMP-xmpMM:PreservedFileName` (created only if absent, user comments are no longer overwritten; the old `EXIF:UserComment` format is still read).
- **Camera/lens of the first file were used for every file** once the checkbox was ticked; they are now read per file. Metadata-dialog checkboxes only offer fields that are resolved per file.
- **Undo data loss**: a second timestamp sync or EXIF time shift replaced the backup of the original values; undo discarded backups even when restoring failed; the EXIF time shift modified files it could not back up.
- **Renames are journaled before files are moved** and recovered on the next start, so a crash or kill mid-rename can be undone. Timestamp/EXIF backups follow renamed files.
- Renames never overwrite a file that appeared after planning; case-only renames work on macOS.
- Loading the same folder twice no longer duplicates files (which made the rename fail); drag & drop appends like the buttons; the list placeholder no longer stays after a drop; the preview refreshes after loading.
- Closing the window during a rename, time shift or benchmark no longer aborts the process mid-operation; the time shift can be cancelled.
- Exposure time rounding (1/60 s was shown and named as `1/59`), video capture dates (QuickTime tags were never read), sub-second/time-zone EXIF dates, sort keys that could raise `TypeError`, continuous counter ordered by capture time instead of mtime, timestamp-sync errors being dropped, Windows creation-time API errors going undetected.
- Non-ASCII file names on Windows (UTF-8 for ExifTool file names and the PyExifTool pipe; single-file commands pass names via argument files).
- Python 3.9 crashed on import (`str | None` annotation); a clear message is shown for Python < 3.10.
- The metadata dialog (double-click) raised an error for information-only rows after the per-file checkbox change.
- **Critical Bug**: Fixed `get_safe_target_path` parameter error that caused files to be renamed to wrong locations
  - Issue: Directory path passed instead of file path
  - Impact: Files moved to Desktop instead of original location
  - Fix: Corrected parameter in line 397 of rename_engine.py

### Installation
- **Windows**: `install.ps1` installed the packages into the system Python instead of the venv (the app then failed to start); validation now imports the packages; "recreate" deletes the Conda env; the ExifTool download URL (exiftool.org now links to SourceForge, the old URL returns 404) is fixed; `start.bat` handles user names with spaces, calls `conda activate` correctly and starts the app without a console window; batch files are CRLF-only via `.gitattributes`.
- **Linux/macOS**: pressing Enter at "Recreate? [y/N]" deleted the environment; `python3-venv` added for Debian/Ubuntu; Fedora (dnf) and openSUSE (zypper) supported; Python ≥ 3.10 is located automatically; ExifTool via Homebrew on macOS; menu entry in `~/.local/share/applications` with a PNG icon.
- **CI**: the workflow file was invalid YAML; it now runs the test suite on Linux (Python 3.10–3.13), Windows and macOS with a real ExifTool, plus ShellCheck and PowerShell parsing.

### Changed
- **Progress while reading metadata**: before the review, the progress dialog shows "Reading metadata: 450 of 2906 files" with a progress bar and the estimated time left, instead of an indeterminate bar for the whole read. Cancel now takes effect within one ExifTool batch (50 files) instead of after all files were read.
- The **continuous counter** option is always visible (below the date options) instead of hidden under "Advanced options".
- **Review before renaming**: renaming now works in two stages - the complete plan (every old → new name, sidecars, name conflicts, problems) is shown in a table, and only after confirmation are files renamed, with a progress dialog that can be cancelled between files. This replaces the time-estimate dialog.
- **Preview = result**: the planning logic moved into `RenamePlanner` (no Qt dependency); the interactive preview uses the same code, so sanitizing, fallbacks (`Unknown-Camera`) and per-file shooting settings always match. Preview components are identified by id, so identical texts (e.g. prefix = additional) no longer break reordering.
- **Themes**: Light/Dark also set a matching palette (alternating table rows, collapsible header and info boxes were unreadable in Dark); "System" follows the platform's dark mode, also when it changes at runtime; status colours are chosen per theme. The options column scrolls instead of squeezing the advanced options on top of each other.
- **Performance**: timestamp-sync backups are journaled in chunks (3000 files: 0.2 s instead of 21 s); the EXIF time shift reads, shifts and verifies 50 files per ExifTool call instead of one process per file.
- Dependencies are bounded (`PyQt6>=6.5,<7`, `PyExifTool>=0.5.5,<0.6`); `requirements-dev.txt` for tests; CI also runs the tests with the lowest supported versions.
- **Code Refactoring Phase 2**: Split large functions into focused helper functions for better maintainability
  - `on_rename_finished`: 198→40 lines (3 helpers)
  - `undo_rename_action`: 270→120 lines (4 helpers)
  - `optimized_rename_files`: 318→65 lines (5 helpers)
- **Code Quality**: Eliminated ~550 lines of complex nested code, replaced with clean, documented helpers
- **Documentation Cleanup**: Removed obsolete test outputs and debug scripts

### Removed
- Background performance benchmark and time estimate (it copied up to 20 original files to the temp folder whenever files were loaded).
- Dead code: unused dialogs, legacy helpers (`rename_files`, `get_safe_filename`, `scan_directory`, `check_file_access`, `validate_path`, `SimpleFilenameGenerator`, …), the duplicate preview formatters and the text-based preview order mapping.

### Added
- **Sidecar files** (`.xmp`, `.pp3`, `.dop`, `.aae`, `.thm`, both `IMG_0001.xmp` and `IMG_0001.CR2.xmp` naming) are renamed together with their photo and restored by undo (option in Advanced; a sidecar whose name is taken is left alone instead of getting a suffix).
- Real screenshots in the README (`docs/screenshots/`).
- Tests with real camera images from `Tests/Testbilder` (or `$RENAMEPY_TEST_IMAGES`, read-only; the folder is git-ignored).
- **Tools → Forget Undo Data…** to discard pending undo information.
- CR3, HEIC/HEIF, AVIF and WebP support; folder scans skip hidden/NAS thumbnail folders and `._*` files.
- Regression tests (`Tests/test_data_integrity.py`) and tests against a real ExifTool (`Tests/test_exiftool_integration.py`); tests no longer touch the user's undo journal.
- **Type Hints**: Comprehensive type hints added to all core functions for better IDE support and code safety
- **Improved Docstrings**: Enhanced documentation with detailed parameter and return value descriptions

---

## [1.1.0] - 2026-01-04

### Fixed
- **Interactive Preview Order Bug**: Fixed critical bug where preview showed different component order than actual renamed files. Preview now matches final filename exactly (WYSIWYG principle).
- **Component Ordering**: Removed automatic component insertion that broke user's drag & drop order
- Component activation/deactivation now maintains proper order in preview

### Changed
- Simplified preview generation logic for better maintainability
- Component management now handled before rendering for cleaner code flow
- Improved "What You See Is What You Get" experience in interactive preview

### Technical
- Refactored `on_preview_order_changed()` to respect exact preview order without manipulation
- Simplified `_build_display_components()` to follow custom_order without modifications
- Enhanced `update_preview()` with intelligent component management for activation/deactivation

---

## [1.0.1] - 2025-10-11

### Performance
- **EXIF Processing**: Achieved 13.1x performance improvement using persistent ExifTool instance
  - Before: 153.11s for 596 files (3.9 files/sec)
  - After: 11.67s for 596 files (51.1 files/sec)
  - Per-file average: 250ms → 19.5ms (12.8x faster)
- **Directory Scanning**: 17.7% throughput improvement
  - Before: 78,003 files/sec
  - After: 91,801 files/sec
  - Duration: 132ms → 112ms (15% faster)

### Fixed
- **Dark Theme**: Complete dark theme coverage for all UI elements including scrollbars, combo boxes, and checkboxes
- **System Theme**: Fixed interactive preview maintaining yellow highlight when switching to system theme
- **Click Handlers**: Fixed single/double click functionality after rename by properly setting UserRole data on list items
- **Undo Functionality**: Completely reworked original filename tracking
  - Original filenames now preserved correctly across multiple renames
  - Undo operation properly restores initial filenames instead of previous rename state
- **Camera/Lens Display**: Fixed inconsistency between preview fallback values and actual rename operation
  - Added fallback logic to rename engine matching preview behavior
  - Ensured consistency between preview and actual filenames
- **ExifTool Warning**: Improved ExifTool availability warning implementation

### Technical
- Implemented shared ExifTool process for metadata extraction
- Enhanced theme manager with extended dark theme styles
- Improved file list item creation with proper metadata attachment
- Selective optimization approach focusing on critical bottlenecks

---

## [1.0.0] - 2025-07-29

### Added
- Initial release of RenameFiles application
- PyQt6-based GUI with drag & drop functionality
- EXIF data extraction using ExifTool
- Interactive preview with drag & drop component reordering
- Support for multiple date formats
- Custom camera prefix and additional information fields
- Automatic camera and lens model detection
- Sequential file numbering with collision detection
- Subdirectory scanning support
- Dark and Light theme support
- Undo functionality to restore original filenames
- Comprehensive error handling and user feedback
- Support for RAW files (CR2, NEF, ARW, DNG, etc.)
- File access validation and safety checks
- Batch processing with background threading
- Detailed tooltips and help system

### Features
- **Custom Filename Ordering**: Drag and drop components to create custom filename patterns
  - Date → Camera Prefix → Additional → Camera Model → Lens → Sequential Number (default)
  - Full flexibility with visual preview
  - Sequential number always maintained at end for proper sorting
- **Chronological Sorting**: Files automatically sorted by EXIF capture time
  - Ensures correct chronological order even with mixed equipment
  - Continuous or date-based counter modes
  - Supports multi-day shoots and vacation mode
- **Video Support**: Full support for video file formats
  - MP4, MOV, AVI, MKV, and more
  - EXIF extraction from video files
  - Consistent naming across photo and video files
- **EXIF Time Shifting**: Adjust EXIF timestamps for timezone corrections
  - Forward and backward time shifts
  - Undo capability for time shift operations
  - Preserves original EXIF data integrity
- **Advanced Metadata Selection**: Include additional EXIF data in filenames
  - ISO, aperture, shutter speed, focal length
  - Resolution and exposure compensation
  - Flexible positioning within filename
- **File Formats**: Support for JPEG, RAW (CR2, NEF, ARW, DNG, RAF, etc.), TIFF, PNG, BMP
- **EXIF Methods**: ExifTool (required)
- **Naming Options**: Date, camera prefix, additional info, camera model, lens model, metadata
- **Date Formats**: YYYY-MM-DD, YYYYMMDD, DD-MM-YYYY, DD_MM_YYYY, MM-DD-YYYY, MM_DD_YYYY
- **Separators**: Dash (-), underscore (_), or none
- **UI Themes**: Dark, Light, and System theme modes
- **Safety**: Undo functionality, file validation, error reporting

### Technical
- Built with PyQt6 for cross-platform compatibility (Windows, macOS, Linux)
- Threaded file processing to prevent UI freezing
- EXIF caching for improved performance
- Recursive directory scanning with followlinks control
- Path length validation for Windows compatibility
- Modular architecture with separated concerns:
  - UI components in dedicated modules
  - Separated file processing logic
  - Centralized state management
  - Theme management system
- Unified filename component builder for consistency
- Comprehensive logging system for debugging

---

## [Unreleased] - Future Plans

### Planned Features
- Standalone executable builds (.exe for Windows, .app for macOS)
- Custom naming templates with saved presets
- Batch configuration profiles
- Image thumbnail preview in file list
- Extended metadata editing capabilities
- Plugin system for custom extensions
- Multi-language support
- Cloud storage integration
- Automated backup before rename operations
