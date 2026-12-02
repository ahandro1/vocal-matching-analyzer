"""FastAPI backend for the Voice-Match Finder.

Thin HTTP layer over `app.analyze` / `app.config`. The heavy lifting (audio
separation + feature extraction) lives in `analyze.analyze_all`, which this
module only ever runs on a background thread so requests stay snappy.
"""
from __future__ import annotations

import json
import threading

from fastapi import Body, FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import analyze, config, download


def _norm_mode(mode: str) -> str:
    """Clamp a mode value to a known mode (default if unknown/None)."""
    return mode if mode in config.ANALYSIS_MODES else config.DEFAULT_MODE

# Make sure data/stems/cache directories exist before we mount them.
config.ensure_dirs()

app = FastAPI()

# --- Background analysis state ---------------------------------------------
# Only one analysis batch may run at a time; PROGRESS is updated in place by
# the batch thread's progress_cb so /api/progress can report on it.
_analysis_lock = threading.Lock()
PROGRESS: dict = {"running": False, "current": None, "done": 0, "total": 0}


def _run_analysis(force: bool) -> None:
    try:
        analyze.analyze_all(progress_cb=lambda p: PROGRESS.update(p), force=force)
    except Exception as e:
        PROGRESS.update({"running": False, "error": repr(e)})
    finally:
        PROGRESS["running"] = False


# --- API routes --------------------------------------------------------------


@app.get("/api/songs")
def get_songs():
    """Per-song status: chosen mode + which caches/stems exist for each song."""
    return analyze.song_status()


@app.get("/api/songs/{sha1}")
def get_song(sha1: str, mode: str = config.DEFAULT_MODE):
    """Full cached feature JSON for one song, by content hash + mode.

    `mode` selects which cached analysis to view (the detail page A/B-flips a
    single song with it); it does NOT change the song's saved choice.
    """
    mode = _norm_mode(mode)
    path = config.cache_path(sha1, mode)
    if not path.exists():
        return JSONResponse(status_code=404, content={"detail": "not analyzed"})
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Backfill fields for caches written before analysis modes existed, so the
    # frontend always has an audio_url to play and a mode to show.
    data.setdefault("mode", mode)
    if not data.get("audio_url"):
        data["audio_url"] = f"/stems/{sha1}/{config.stem_path(sha1, mode).name}"
    return data


@app.put("/api/songs/{sha1}/mode")
def put_song_mode(sha1: str, mode: str = Body(..., embed=True)):
    """Persist a song's chosen analysis mode; returns its updated status row."""
    saved = config.set_song_mode(sha1, mode)
    # Return the fresh status entry for this song (or a minimal one if unknown).
    for row in analyze.song_status():
        if row["sha1"] == sha1:
            return row
    return {"sha1": sha1, "chosen_mode": saved}


@app.get("/api/summary")
def get_summary(mode: str = None):
    """Aggregate + summary. Default: each song's chosen mode (mixed). An
    explicit ?mode= forces a uniform single-mode view (for comparison)."""
    return analyze.build_summary(_norm_mode(mode) if mode is not None else None)


@app.post("/api/analyze")
def post_analyze(force: bool = False):
    """Analyze every song in BOTH modes in the background, if idle."""
    with _analysis_lock:
        if PROGRESS.get("running"):
            return {"started": False, "reason": "already running"}
        PROGRESS.update({"running": True, "current": None, "done": 0, "total": 0})
        PROGRESS.pop("error", None)
        thread = threading.Thread(target=_run_analysis, args=(force,), daemon=True)
        thread.start()
    return {"started": True}


@app.get("/api/progress")
def get_progress():
    """Current state of the background analysis batch, if any."""
    return PROGRESS


# --- YouTube download --------------------------------------------------------


@app.post("/api/download")
def post_download(payload: dict = Body(...)):
    """Download a YouTube video's audio into the reference folder (background)."""
    return download.start_download(
        payload.get("url", ""),
        payload.get("format", download.DEFAULT_FORMAT),
        payload.get("quality"),
    )


@app.get("/api/download/progress")
def get_download_progress():
    """Current state of the background download, if any."""
    return download.PROGRESS


# --- Static files + frontend --------------------------------------------------

app.mount("/stems", StaticFiles(directory=str(config.STEMS_DIR)), name="stems")
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.get("/")
def get_index():
    index_path = config.STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return HTMLResponse("<html><body><h1>Frontend not built yet</h1></body></html>")
