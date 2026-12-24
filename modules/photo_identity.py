#!/usr/bin/env python3
"""
Photo identity - tells whether an undo backup belongs to the file at its path.

Backups are keyed by path. If a photo is moved or deleted outside the
application and another one takes its name (cameras restart their numbering),
the old backup would be written into the new photo. Each backup therefore
carries a few tags of its photo that this application never changes.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# Key of the identity inside a backup entry (next to the times / date tags)
IDENTITY_KEY = "_photo"

_IDENTITY_TAGS = (
    "EXIF:Model",
    "EXIF:SerialNumber",
    "EXIF:ImageUniqueID",
    "EXIF:SubSecTimeOriginal",
    "EXIF:ExposureTime",
    "EXIF:FNumber",
    "EXIF:ISO",
    "EXIF:FocalLength",
    "MakerNotes:ShutterCount",
    "QuickTime:MediaDataSize",
)


def photo_identity(meta: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Identifying tags of raw ExifTool metadata ({} if there are none)."""
    from .exif_service_new import ExifService

    if not meta:
        return {}
    identity = {tag: str(meta[tag]) for tag in _IDENTITY_TAGS if meta.get(tag) not in (None, "")}
    taken = ExifService.parse_datetime_from_raw(meta)
    if taken is not None:
        # The time shift moves dates by whole minutes: the seconds stay
        identity["seconds"] = str(taken.second)
    return identity


def _contradicts(a, b) -> bool:
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return any(a[tag] != b[tag] for tag in a.keys() & b.keys())


def is_other_photo(entry, meta: Optional[Dict[str, Any]]) -> bool:
    """True if backup *entry* was made for another photo than *meta* describes.

    Only a contradiction counts. Missing tags (a backup of an older version,
    a file without metadata, tags stripped by an editor) prove nothing.
    """
    return _contradicts((entry or {}).get(IDENTITY_KEY), photo_identity(meta))


def merge_backups(current: Dict[str, Any], new: Dict[str, Any]) -> None:
    """Add *new* backups to *current* in place.

    The first backup of a photo holds its original values and is kept,
    unless the new one was made for another photo at the same path.
    """
    for path, entry in new.items():
        old = current.get(path)
        if old is None or _contradicts(old.get(IDENTITY_KEY), entry.get(IDENTITY_KEY)):
            current[path] = entry
