"""Shared paths, constants, and helpers for the voice-match finder.

Everything file-related routes through here so the reference folder stays the
single source of truth and nothing song-specific is ever hardcoded.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

# --- Paths -----------------------------------------------------------------
# Project root = parent of the `app` package directory.
ROOT = Path(__file__).resolve().parent.parent
REFERENCE_DIR = ROOT / "reference songs with the voice"
DATA_DIR = ROOT / "data"
STEMS_DIR = DATA_DIR / "stems"
CACHE_DIR = DATA_DIR / "cache"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Per-song mode choices (sha1 -> "vocals"|"full"); absent means DEFAULT_MODE.
SONG_MODES_PATH = DATA_DIR / "song_modes.json"

# Bump when feature-extraction code changes so stale caches are recomputed.
FEATURE_VERSION = 3

# Audio formats we accept in the reference folder. ffmpeg decodes all of these.
# .opus/.webm are what YouTube downloads land as (native, no transcode).
AUDIO_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".webm"}

# Analysis modes: isolate the vocal first, or analyze the whole mix as-is.
# Each mode caches independently so you can switch without re-running.
ANALYSIS_MODES = ("vocals", "full")
DEFAULT_MODE = "vocals"

# Analysis sample rate (mono) used for every feature computation.
SAMPLE_RATE = 22050


def ensure_dirs() -> None:
    """Create the data directories if they do not yet exist."""
    for d in (DATA_DIR, STEMS_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def file_sha1(path: Path) -> str:
    """Content hash of an audio file, used as its stable cache key.

    Renaming a file keeps the same key; re-adding an identical file is free.
    """
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def list_reference_files() -> list[Path]:
    """All supported audio files currently in the reference folder, sorted.

    Rescanned on demand — this is why new songs appear and removed songs
    disappear without any code change.
    """
    if not REFERENCE_DIR.is_dir():
        return []
    files = [
        p
        for p in REFERENCE_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
    ]
    return sorted(files, key=lambda p: p.name.lower())


def cache_path(sha1: str, mode: str = DEFAULT_MODE) -> Path:
    # Vocals mode keeps the original `<sha1>.json` name (backward compatible
    # with caches produced before modes existed); other modes are suffixed.
    if mode == DEFAULT_MODE:
        return CACHE_DIR / f"{sha1}.json"
    return CACHE_DIR / f"{sha1}.{mode}.json"


def stem_path(sha1: str, mode: str = DEFAULT_MODE) -> Path:
    """Path to the WAV that gets analyzed and played back for this mode.

    vocals -> the isolated vocal stem; full -> the decoded whole mix.
    """
    name = "vocals.wav" if mode == "vocals" else "full.wav"
    return STEMS_DIR / sha1 / name


# --- Per-song mode choices -------------------------------------------------
def load_song_modes() -> dict[str, str]:
    """Return the {sha1: mode} map, tolerating a missing or corrupt file."""
    try:
        with open(SONG_MODES_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if v in ANALYSIS_MODES}
    except Exception:
        pass
    return {}


def song_mode(sha1: str) -> str:
    """The chosen mode for one song (DEFAULT_MODE if none set)."""
    return load_song_modes().get(sha1, DEFAULT_MODE)


def set_song_mode(sha1: str, mode: str) -> str:
    """Persist a song's chosen mode; returns the stored mode."""
    if mode not in ANALYSIS_MODES:
        mode = DEFAULT_MODE
    ensure_dirs()
    modes = load_song_modes()
    if mode == DEFAULT_MODE:
        modes.pop(sha1, None)  # keep the file minimal; default is implicit
    else:
        modes[sha1] = mode
    with open(SONG_MODES_PATH, "w", encoding="utf-8") as f:
        json.dump(modes, f, ensure_ascii=False, indent=2)
    return mode
