"""Rotate the bundled review library or an explicit local override."""
from datetime import date
import os
from pathlib import Path

FORMATS = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".opus", ".mp4", ".mov", ".webm"}


def local_file(source):
    path = Path(source)
    if path.suffix.lower() not in FORMATS or path.is_symlink() or not path.is_file():
        raise ValueError("Expected an attached audio or video file")
    return path.resolve(strict=True)


def owner_index(day, slot):
    position = (date.fromisoformat(day).toordinal()*2 + slot) % 25
    return position//5 if position%5 == 4 else None


def select(day, slot):
    """Rotate in pairs, independent of failed candidates and retries."""
    directory = os.getenv("CASE_AUDIO_DIR")
    if directory == "" or slot < 0:
        return None
    folder = Path(directory) if directory else Path(__file__).with_name("tracks")
    if not folder.is_dir():
        return None
    tracks = sorted(p for p in folder.iterdir() if p.suffix.lower() in FORMATS
                    and p.is_file() and not p.is_symlink() and p.stat().st_size)
    if slot >= len(tracks):
        return None
    n = date.fromisoformat(day).toordinal()*2 + slot
    if directory is None and len(tracks)==20:
        library = Path(__file__).resolve().parents[2]/"AvenueDemos"/"Cases"/"OwnerAudio"/"Rotation"
        if library.is_dir():
            owned = sorted(f for f in library.iterdir() if f.suffix.lower() in FORMATS
                           and f.is_file() and not f.is_symlink() and f.stat().st_size)
            if len(owned)==5:
                return ([f for i in range(5) for f in tracks[4*i:4*i+4]+[owned[i]]])[n%25]
    return tracks[n % len(tracks)]


def scheduled(day, slot, remote):
    if not remote or os.getenv("CASE_AUDIO_DIR") is not None:
        return select(day, slot)
    n = (date.fromisoformat(day).toordinal()*2 + slot) % 25
    if n%5 == 4:
        return None
    return sorted(Path(__file__).with_name("tracks").glob("*.mp3"))[n-n//5]
