"""Download YouTube audio into the reference folder via yt-dlp.

The reference folder is the app's source of truth (rescanned on every
`GET /api/songs`), so a completed download shows up as a new unanalyzed song
with no extra wiring. One download at a time; progress is reported through a
module-level dict polled by the frontend.

If downloads ever start failing, it's almost always YouTube churn — update the
library: `pip install -U yt-dlp`.
"""
from __future__ import annotations

import re
import threading

from .config import REFERENCE_DIR, ensure_dirs

# --- allowed knobs ----------------------------------------------------------
FORMATS = ("best", "mp3", "m4a", "wav")          # "best" = native, no transcode
QUALITIES = ("320", "256", "192", "128")          # kbps, only for mp3/m4a
DEFAULT_FORMAT = "best"

# Accept normal watch links, youtu.be short links, and Shorts.
_YT_RE = re.compile(
    r"^https?://(www\.|m\.|music\.)?(youtube\.com/(watch\?v=|shorts/)|youtu\.be/)",
    re.IGNORECASE,
)

_lock = threading.Lock()
PROGRESS: dict = {"running": False, "stage": None, "percent": 0, "title": None}


def is_youtube_url(url: str) -> bool:
    return bool(_YT_RE.match((url or "").strip()))


def _hook(d: dict) -> None:
    status = d.get("status")
    if status == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        got = d.get("downloaded_bytes") or 0
        pct = int(got * 100 / total) if total else 0
        PROGRESS.update(
            {"running": True, "stage": "downloading", "percent": pct,
             "title": d.get("info_dict", {}).get("title") or PROGRESS.get("title")}
        )
    elif status == "finished":
        # download done; ffmpeg post-processing (extract audio) is next
        PROGRESS.update({"running": True, "stage": "converting", "percent": 100})


def _ydl_opts(fmt: str, quality: str | None) -> dict:
    ensure_dirs()
    outtmpl = str(REFERENCE_DIR / "%(title)s.%(ext)s")
    pp = {"key": "FFmpegExtractAudio",
          "preferredcodec": "best" if fmt == "best" else fmt}
    if fmt in ("mp3", "m4a") and quality in QUALITIES:
        pp["preferredquality"] = quality
    return {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "noplaylist": True,          # single videos only
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_hook],
        "postprocessors": [pp],
    }


def _run(url: str, fmt: str, quality: str | None) -> None:
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL(_ydl_opts(fmt, quality)) as ydl:
            info = ydl.extract_info(url, download=True)
        title = (info or {}).get("title")
        PROGRESS.update(
            {"running": False, "stage": "done", "percent": 100,
             "title": title, "error": None}
        )
    except Exception as e:
        # Surface a readable reason (private/region-locked/deleted/etc.).
        msg = str(e).split("\n")[0]
        PROGRESS.update({"running": False, "stage": "error", "error": msg})


def start_download(url: str, fmt: str = DEFAULT_FORMAT, quality: str | None = None) -> dict:
    """Kick off a background download; returns an immediate status dict."""
    url = (url or "").strip()
    if not is_youtube_url(url):
        return {"started": False, "reason": "Not a valid YouTube video URL."}
    if fmt not in FORMATS:
        fmt = DEFAULT_FORMAT
    if quality not in QUALITIES:
        quality = None

    with _lock:
        if PROGRESS.get("running"):
            return {"started": False, "reason": "A download is already running."}
        PROGRESS.clear()
        PROGRESS.update(
            {"running": True, "stage": "starting", "percent": 0,
             "title": None, "error": None}
        )
        threading.Thread(target=_run, args=(url, fmt, quality), daemon=True).start()
    return {"started": True}
