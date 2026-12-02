"""Batch analysis runner + cache access.

Used two ways:
  * `python -m app.analyze [--force]` — CLI batch over the reference folder.
  * imported by the FastAPI layer, which calls `analyze_all(progress_cb=...)`.

The reference folder is rescanned each call, so new/removed songs are picked up
automatically. Per-song results are cached by content hash and reused unless the
FEATURE_VERSION changed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

from .config import (
    ANALYSIS_MODES,
    DEFAULT_MODE,
    FEATURE_VERSION,
    cache_path,
    ensure_dirs,
    file_sha1,
    list_reference_files,
    song_mode,
    stem_path,
)
from .pipeline import aggregate as agg_mod
from .pipeline import summarize as sum_mod


ProgressCb = Callable[[dict], None]

# Human labels for progress display.
MODE_LABELS = {"vocals": "vocals", "full": "whole song"}


def _other_mode(mode: str) -> str:
    return "full" if mode == "vocals" else "vocals"


def _read_cache(path: Path) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("feature_version") == FEATURE_VERSION:
            return data
    except Exception:
        return None
    return None


def analyze_one(audio_path: Path, mode: str = DEFAULT_MODE, force: bool = False) -> dict:
    """Prepare audio + extract features for one file, writing the cache JSON.

    mode="vocals" isolates the vocal with Demucs first; mode="full" analyzes the
    whole mix (no separation). Each mode caches independently.
    """
    # Imported lazily so the CLI/back-end can start without torch/demucs loaded.
    from .pipeline.separate import decode_full, separate
    from .pipeline.features import extract_features

    ensure_dirs()
    audio_path = Path(audio_path)
    sha1 = file_sha1(audio_path)
    cpath = cache_path(sha1, mode)

    if not force:
        cached = _read_cache(cpath)
        if cached is not None:
            return cached

    wav = separate(audio_path, sha1=sha1) if mode == "vocals" else decode_full(
        audio_path, sha1=sha1
    )
    feats = extract_features(wav, sha1=sha1, filename=audio_path.name)
    feats["mode"] = mode
    feats["audio_url"] = f"/stems/{sha1}/{stem_path(sha1, mode).name}"
    with open(cpath, "w", encoding="utf-8") as f:
        json.dump(feats, f, ensure_ascii=False, indent=2)
    return feats


def analyze_all(
    progress_cb: ProgressCb | None = None,
    force: bool = False,
    modes: tuple[str, ...] = ANALYSIS_MODES,
) -> dict:
    """Analyze every reference file in each of `modes` (default: both).

    Whole-song mode is cheap (decode only), so caching both modes for every song
    means flipping a song's mode later is instant and the aggregate never has
    holes. Vocals is done first per song so partial runs favor the default.
    """
    files = list_reference_files()
    total = len(files) * len(modes)
    done = 0
    for path in files:
        for mode in modes:
            if progress_cb:
                progress_cb(
                    {
                        "running": True,
                        "current": f"{path.name} ({MODE_LABELS.get(mode, mode)})",
                        "done": done,
                        "total": total,
                    }
                )
            analyze_one(path, mode=mode, force=force)
            done += 1
    if progress_cb:
        progress_cb({"running": False, "current": None, "done": total, "total": total})
    return build_summary()


def load_all_cached(mode: str | None = None) -> list[dict]:
    """Per-song cached features for the aggregate.

    mode=None (default): use each song's chosen mode, falling back to the other
    mode's cache if the chosen one is missing (so a song is never dropped).
    An explicit mode forces a uniform view of that one mode.
    """
    out = []
    for path in list_reference_files():
        sha1 = file_sha1(path)
        want = mode if mode is not None else song_mode(sha1)
        cached = _read_cache(cache_path(sha1, want))
        if cached is None:
            cached = _read_cache(cache_path(sha1, _other_mode(want)))
        if cached is not None:
            out.append(cached)
    return out


def build_summary(mode: str | None = None) -> dict:
    songs = load_all_cached(mode)
    agg = agg_mod.aggregate(songs)
    summary = sum_mod.summarize(agg)
    return {"aggregate": agg, "summary": summary, "mode": mode or "per-song"}


def song_status() -> list[dict]:
    """Per-song status for the UI: chosen mode + which caches/stems exist."""
    out = []
    for path in list_reference_files():
        sha1 = file_sha1(path)
        chosen = song_mode(sha1)
        analyzed_vocals = _read_cache(cache_path(sha1, "vocals")) is not None
        analyzed_full = _read_cache(cache_path(sha1, "full")) is not None
        analyzed_chosen = analyzed_vocals if chosen == "vocals" else analyzed_full
        analyzed_other = analyzed_full if chosen == "vocals" else analyzed_vocals
        out.append(
            {
                "sha1": sha1,
                "filename": path.name,
                "chosen_mode": chosen,
                "analyzed_vocals": analyzed_vocals,
                "analyzed_full": analyzed_full,
                "has_stem_vocals": stem_path(sha1, "vocals").exists(),
                "has_stem_full": stem_path(sha1, "full").exists(),
                # True when the aggregate had to use the other mode's cache
                # because the chosen mode isn't analyzed yet.
                "fallback": (not analyzed_chosen) and analyzed_other,
            }
        )
    return out


def _main(argv: list[str]) -> int:
    # Windows consoles default to cp1252, which can't encode the Japanese
    # filenames in our reference folder. Force UTF-8 so progress printing
    # never crashes the batch. (Cache writes are already UTF-8/ensure_ascii=False.)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    force = "--force" in argv
    if "--full" in argv:
        modes = ("full",)
    elif "--vocals" in argv:
        modes = ("vocals",)
    else:
        modes = ANALYSIS_MODES  # both, per the per-song design
    files = list_reference_files()
    n = len(files) * len(modes)
    print(f"Found {len(files)} reference file(s). modes={modes} force={force}")
    i = 0
    for path in files:
        for mode in modes:
            i += 1
            print(f"[{i}/{n}] {path.name} ({MODE_LABELS.get(mode, mode)}) ...", flush=True)
            try:
                feats = analyze_one(path, mode=mode, force=force)
                vf = feats.get("voiced_fraction")
                nsust = len(feats.get("sustained_notes", []))
                med = feats.get("pitch", {}).get("median_note")
                print(f"    ok  voiced={vf}  sustained={nsust}  median={med}", flush=True)
            except Exception as e:  # keep going; report at the end
                print(f"    FAILED: {e!r}", flush=True)
    print("Building summary (per-song modes) ...")
    summary = build_summary()
    print(json.dumps(summary["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
