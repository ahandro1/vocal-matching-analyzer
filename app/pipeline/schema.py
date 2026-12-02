"""The per-song feature JSON schema, in one place so every module agrees.

`features.py` produces dicts of this shape; `aggregate.py`, `summarize.py`,
the FastAPI layer, and the frontend all consume them. Kept as a documented
example plus small accessor helpers rather than a rigid validator — this is a
single-user local tool, not a public API.

Example document:

{
  "sha1": "ab12...",
  "filename": "Clairo - Love Songs (Official Audio).mp3",
  "feature_version": 1,
  "duration_sec": 182.4,
  "voiced_fraction": 0.41,

  "pitch": {
    "median_hz": 262.0,
    "median_note": "C4",
    "tessitura_low_hz": 220.0,   "tessitura_high_hz": 330.0,   # P10..P90
    "tessitura_low_note": "A3",  "tessitura_high_note": "E4",
    "min_hz": 180.0,             "max_hz": 520.0,
    "histogram": [ {"note": "A3", "count": 812}, ... ]          # by semitone
  },

  "pitch_track": {                  # downsampled f0 contour for the live timeline
    "hop_sec": 0.03,                # seconds between points
    "f0_hz": [ 220.1, 221.3, null, ... ]   # null where unvoiced; index*hop_sec = time
  },

  "sustained_notes": [
    {
      "note": "C5", "median_hz": 523.3,
      "duration_sec": 1.9, "start_sec": 47.2,
      "has_vibrato": true, "vibrato_rate_hz": 5.6, "vibrato_extent_cents": 44.0
    }, ...                                                       # top 10 by duration
  ],

  "vibrato": {
    "fraction_with_vibrato": 0.6,   # of the sustained notes
    "mean_rate_hz": 5.4,
    "mean_extent_cents": 41.0
  },

  "breathiness": {
    "mean_hnr_db": 9.2,             # parselmouth HNR, or null if fallback used
    "hnr_method": "parselmouth",    # or "spectral_flatness_noisiness"
    "noisiness": null,              # fallback metric (0..1), null if HNR used
    "mean_spectral_centroid_hz": 2100.0
  },

  "timbre": {
    "embedding": [ ... ],           # resemblyzer (256-d) or MFCC-stats (40-d)
    "method": "resemblyzer"         # or "mfcc_stats"
  }
}
"""
from __future__ import annotations

# Scalar features surfaced in the cross-song commonality analysis.
# Maps a short key -> ("human label", "unit"). aggregate.py pulls each value
# out of a song dict via the accessor below.
SCALAR_FEATURES = {
    "pitch_median_hz": ("median pitch", "Hz"),
    "tessitura_center_hz": ("vocal center (tessitura midpoint)", "Hz"),
    "tessitura_width_semitones": ("pitch range width", "semitones"),
    "sustained_pitch_center_hz": ("sustained-note pitch center", "Hz"),
    "sustained_max_duration_sec": ("longest sustained note", "s"),
    "hnr_db": ("breathiness (HNR)", "dB"),
    "vibrato_rate_hz": ("vibrato rate", "Hz"),
    "vibrato_fraction": ("share of notes with vibrato", ""),
    "spectral_centroid_hz": ("brightness (spectral centroid)", "Hz"),
}


def scalar_value(song: dict, key: str):
    """Extract one SCALAR_FEATURES value from a song dict; None if unavailable."""
    p = song.get("pitch", {})
    sn = song.get("sustained_notes", [])
    vb = song.get("vibrato", {})
    br = song.get("breathiness", {})

    if key == "pitch_median_hz":
        return p.get("median_hz")
    if key == "tessitura_center_hz":
        lo, hi = p.get("tessitura_low_hz"), p.get("tessitura_high_hz")
        return (lo + hi) / 2 if lo and hi else None
    if key == "tessitura_width_semitones":
        lo, hi = p.get("tessitura_low_hz"), p.get("tessitura_high_hz")
        if lo and hi and lo > 0:
            import math
            return 12 * math.log2(hi / lo)
        return None
    if key == "sustained_pitch_center_hz":
        hz = [n["median_hz"] for n in sn if n.get("median_hz")]
        return sum(hz) / len(hz) if hz else None
    if key == "sustained_max_duration_sec":
        return max((n["duration_sec"] for n in sn), default=None)
    if key == "sustained_count":
        return len(sn)
    if key == "hnr_db":
        return br.get("mean_hnr_db")
    if key == "vibrato_rate_hz":
        return vb.get("mean_rate_hz")
    if key == "vibrato_fraction":
        return vb.get("fraction_with_vibrato")
    if key == "spectral_centroid_hz":
        return br.get("mean_spectral_centroid_hz")
    return None
