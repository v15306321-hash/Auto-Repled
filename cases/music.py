"""Use only local files explicitly supplied for case reviews."""
from datetime import date
import os
from pathlib import Path

FORMATS = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".opus", ".mp4", ".mov", ".webm"}


def local_file(source):
    path = Path(source)
    if path.suffix.lower() not in FORMATS or path.is_symlink() or not path.is_file():
        raise ValueError("Expected an attached audio or video file")
    return path.resolve(strict=True)


def select(day, slot):
    """Rotate in pairs, independent of failed candidates and retries."""
    directory = os.getenv("CASE_AUDIO_DIR")
    if not directory:
        return None
    folder = Path(directory)
    if not folder.is_dir():
        return None
    tracks = sorted(p for p in folder.iterdir() if p.suffix.lower() in FORMATS
                    and p.is_file() and not p.is_symlink() and p.stat().st_size)
    if slot >= len(tracks):
        return None
    return tracks[(date.fromisoformat(day).toordinal()*2 + slot) % len(tracks)]
