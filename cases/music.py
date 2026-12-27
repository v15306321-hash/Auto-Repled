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


APPROVED = ["04-Frost","07-Refraction","09-Orbit","12-Violet","17-Tide","21-Clutch","23-Rivet","24-Afterhours","29-Haze","32-Monsoon","39-Nightfall"]
PRIVATE = (2, 5, 8, 11, 14)


def position(day, slot, offset):
    return (date.fromisoformat(day).toordinal()*2 if offset is None else offset) + slot


def owner_index(day, slot, offset=None):
    n = position(day, slot, offset) % (len(APPROVED)+len(PRIVATE))
    return PRIVATE.index(n) if n in PRIVATE else None


def scheduled(day, slot, remote, offset=None):
    directory = os.getenv("CASE_AUDIO_DIR")
    if directory == "" or slot < 0:
        return None
    n = position(day, slot, offset)
    if directory is not None:
        folder = Path(directory)
        if not folder.is_dir():
            return None
        tracks = sorted(p for p in folder.iterdir() if p.suffix.lower() in FORMATS
                        and p.is_file() and not p.is_symlink() and p.stat().st_size)
        return tracks[n % len(tracks)] if slot < len(tracks) else None
    tracks = [Path(__file__).with_name("tracks")/(name+".mp3") for name in APPROVED]
    library = Path(__file__).resolve().parents[2]/"AvenueDemos"/"Cases"/"OwnerAudio"/"Rotation"
    owned = [] if remote else sorted(f for f in library.glob("*") if f.suffix.lower() in FORMATS
                                      and f.is_file() and not f.is_symlink() and f.stat().st_size)
    if remote or len(owned)==len(PRIVATE):
        for i, index in enumerate(PRIVATE):
            tracks.insert(index, None if remote else owned[i])
    return tracks[n % len(tracks)]


def select(day, slot):
    return scheduled(day, slot, False)
