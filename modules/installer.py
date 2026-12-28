"""What the launcher cannot know about RenamePy: ExifTool for Windows, and what the old installers left behind.

Called by scripts/launcher.py, see [tool.launcher] in pyproject.toml:

    python -m modules.installer setup
    python -m modules.installer uninstall

With --yes (LAUNCHER_YES=1) every question gets its default answer. The end of the input means no.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import sys
import urllib.request
import zipfile
from http.client import HTTPException
from pathlib import Path

from .exif_processor import find_exiftool_path
from .logger_util import set_level

ROOT = Path(__file__).resolve().parent.parent
DOWNLOAD = ROOT / "temp_download"
CHECKSUMS = "https://exiftool.org/checksums.txt"
# exiftool.org links to SourceForge, which soon deletes old versions. So this always takes the newest one.
ARCHIVE = "https://sourceforge.net/projects/exiftool/files/{}.zip/download"

# Of the installers before the launcher (install.ps1, install.sh)
OLD_ENVIRONMENT = ROOT / "renamepy"
_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
OLD_MENU_ENTRY = _DATA_HOME / "applications/renamepy.desktop"
OLD_ICON = _DATA_HOME / "icons/renamepy.png"


def _say(text: str) -> None:
    print(f"  {text}", flush=True)


def _confirm(question: str) -> bool:
    prompt = f"  {question} [Y/n] "
    if os.environ.get("LAUNCHER_YES"):
        print(f"{prompt}y (--yes)", flush=True)
        return True
    while True:
        try:
            answer = input(prompt).strip().lower()
        except EOFError:
            print()
            return False
        if answer in ("", "y", "yes", "j", "ja"):
            return True
        if answer in ("n", "no", "nein"):
            return False
        _say("Please answer y or n.")


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def download_exiftool() -> None:
    """Put the newest ExifTool for Windows into the program folder, where find_exiftool_path() looks first.

    Raises:
        ValueError: If the download does not have the checksum that exiftool.org publishes.
        OSError, HTTPException: If something could not be downloaded or written.
    """
    published = re.search(r"SHA2-256\((exiftool-[\d.]+_64)\.zip\)= ([0-9a-f]{64})", _get(CHECKSUMS).decode())
    if not published:
        raise ValueError("exiftool.org shows no checksum for the Windows version.")
    name, checksum = published.groups()
    _say(f"Downloading {name} ...")
    archive = _get(ARCHIVE.format(name))
    if hashlib.sha256(archive).hexdigest() != checksum:
        raise ValueError("The download does not have the checksum from exiftool.org, so it is not used.")
    # First into another folder: if this is interrupted, no half of ExifTool must be found.
    shutil.rmtree(DOWNLOAD, ignore_errors=True)
    zipfile.ZipFile(io.BytesIO(archive)).extractall(DOWNLOAD)
    shutil.rmtree(ROOT / name, ignore_errors=True)
    (DOWNLOAD / name).rename(ROOT / name)
    shutil.rmtree(DOWNLOAD)


def setup() -> None:
    """Offer ExifTool on Windows and take over what the old installers left behind."""
    if _old_menu_entry_is_ours():
        # The launcher replaces the entry, but only under its own name
        OLD_MENU_ENTRY.replace(OLD_MENU_ENTRY.with_name("RenamePy.desktop"))

    exiftool = find_exiftool_path()
    if not exiftool and os.name == "nt":
        _say("ExifTool reads and writes the data in the photos, such as the date and the camera.")
        if _confirm("Download it from exiftool.org into this folder (about 11 MB)?"):
            download_exiftool()
            exiftool = find_exiftool_path()
    if exiftool:
        _say(f"[OK] ExifTool: {exiftool}")
    else:
        _say("[!] Without ExifTool, RenamePy knows only the dates of the files, but no dates and cameras of the")
        _say("    photos. How to install it: https://exiftool.org/install.html")

    if _is_environment(OLD_ENVIRONMENT) and _confirm(f"Delete {OLD_ENVIRONMENT}? Only the old installer needed it."):
        shutil.rmtree(OLD_ENVIRONMENT)


def _old_menu_entry_is_ours() -> bool:
    """Not so if it starts a copy of the program in another folder."""
    return OLD_MENU_ENTRY.is_file() and f"Path={ROOT}" in OLD_MENU_ENTRY.read_text(encoding="utf-8", errors="replace").splitlines()


def _is_environment(folder: Path) -> bool:
    return (folder / "pyvenv.cfg").is_file()


def uninstall() -> None:
    """Delete what setup() and the old installers have put into this folder and into the menu."""
    folders = [*ROOT.glob("exiftool-*_64"), *filter(_is_environment, [OLD_ENVIRONMENT])]
    # All questions come first, so that Ctrl+C at one of them leaves everything as it is
    for folder in [folder for folder in folders if _confirm(f"Delete {folder} as well?")]:
        shutil.rmtree(folder)
    if _old_menu_entry_is_ours():
        OLD_MENU_ENTRY.unlink()
    if not OLD_MENU_ENTRY.exists():  # otherwise it belongs to a copy in another folder
        OLD_ICON.unlink(missing_ok=True)


def main() -> int:
    """Run the command from the command line and return the exit code."""
    try:
        {"setup": setup, "uninstall": uninstall}[sys.argv[1]]()
    except (OSError, HTTPException, ValueError) as error:
        _say(f"[!] That did not work: {error}")
        return 1
    except KeyboardInterrupt:
        print()
        return 1
    return 0


if __name__ == "__main__":
    set_level("ERROR")  # setup() itself says if ExifTool is missing
    sys.exit(main())
