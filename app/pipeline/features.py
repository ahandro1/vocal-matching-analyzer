"""Extract the vocal feature JSON (schema.py) from an isolated vocal stem.

Implements the five feature groups from the plan:
  1. pitch distribution   2. sustained notes   3. vibrato
  4. breathiness (HNR + centroid)   5. timbre embedding

Breathiness and timbre each try their preferred library and fall back cleanly,
recording which method was used.
"""
from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

from ..config import FEATURE_VERSION, SAMPLE_RATE
from . import pitch as pitch_mod


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _note(hz: float) -> str:
    try:
        return librosa.hz_to_note(float(hz), unicode=False)
    except Exception:
        return f"{hz:.0f}Hz"


def _cents(f0: np.ndarray, ref: float) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return 1200.0 * np.log2(f0 / ref)


# --------------------------------------------------------------------------
# 1. pitch distribution
# --------------------------------------------------------------------------
def _pitch_distribution(f0: np.ndarray, voiced: np.ndarray) -> dict:
    v = f0[voiced]
    if v.size == 0:
        return {}
    med = float(np.median(v))
    p10, p90 = float(np.percentile(v, 10)), float(np.percentile(v, 90))
    lo, hi = float(np.min(v)), float(np.max(v))

    # histogram bucketed by semitone (note name)
    notes = [librosa.hz_to_note(float(x), unicode=False) for x in v]
    counts: dict[str, int] = {}
    for nm in notes:
        counts[nm] = counts.get(nm, 0) + 1
    # sort by pitch height using midi number
    hist = sorted(
        ({"note": nm, "count": c} for nm, c in counts.items()),
        key=lambda d: librosa.note_to_midi(d["note"]),
    )
    return {
        "median_hz": med,
        "median_note": _note(med),
        "tessitura_low_hz": p10,
        "tessitura_high_hz": p90,
        "tessitura_low_note": _note(p10),
        "tessitura_high_note": _note(p90),
        "min_hz": lo,
        "max_hz": hi,
        "histogram": hist,
    }


# --------------------------------------------------------------------------
# 2 + 3. sustained notes and their vibrato
# --------------------------------------------------------------------------
def _analyze_vibrato(f0_span: np.ndarray, median_hz: float, hop_sec: float) -> dict | None:
    """Detect 4-8 Hz vibrato in a note's (gap-filled) f0 span.

    Per the plan: bandpass the cents-deviation signal to 4-8 Hz and measure the
    extent of *that bandpassed signal*, so slow pitch drift / scoops within a
    held note are NOT mistaken for vibrato.
    """
    from scipy.signal import detrend

    if f0_span.size < 8:
        return None
    cents = _cents(f0_span, median_hz)
    cents = cents[np.isfinite(cents)]
    if cents.size < 8:
        return None
    # Remove DC + linear drift (kills scoops/slides that aren't vibrato).
    cents = detrend(cents, type="linear")

    n = cents.size
    spec = np.fft.rfft(cents)
    freqs = np.fft.rfftfreq(n, hop_sec)
    band = (freqs >= 4.0) & (freqs <= 8.0)
    if not band.any() or np.abs(spec[band]).max() == 0:
        return None

    # Reconstruct only the 4-8 Hz content and measure its peak-to-peak swing.
    spec_band = np.zeros_like(spec)
    spec_band[band] = spec[band]
    bandpassed = np.fft.irfft(spec_band, n=n)
    extent = float(bandpassed.max() - bandpassed.min())
    if extent < 20.0:
        return None

    # Require the 4-8 Hz band to actually dominate the fluctuation, otherwise a
    # bit of broadband noise in the band shouldn't count as vibrato.
    band_energy = float(np.sum(np.abs(spec[band]) ** 2))
    total_energy = float(np.sum(np.abs(spec[1:]) ** 2)) + 1e-12
    if band_energy / total_energy < 0.35:
        return None

    rate = float(freqs[band][np.argmax(np.abs(spec[band]))])
    return {"rate_hz": round(rate, 2), "extent_cents": round(extent, 1)}


def _detect_sustained_notes(
    f0: np.ndarray,
    voiced: np.ndarray,
    hop_sec: float,
    min_dur: float = 0.8,
    tol_cents: float = 50.0,
    max_gap_sec: float = 0.06,
) -> list[dict]:
    """Greedy pitch-stable segmentation with short-gap tolerance."""
    n = len(f0)
    max_gap = max(1, int(round(max_gap_sec / hop_sec)))
    notes: list[dict] = []
    cur: list[int] = []      # voiced frame indices in the current note
    gap = 0

    def close(cur: list[int]) -> None:
        if not cur:
            return
        first, last = cur[0], cur[-1]
        dur = (last - first + 1) * hop_sec
        if dur < min_dur:
            return
        seg = f0[cur]
        med = float(np.median(seg))
        # gap-filled uniform span for vibrato analysis
        span = f0[first : last + 1].astype(float)
        span = np.where(np.isfinite(span) & (span > 0), span, med)
        vib = _analyze_vibrato(span, med, hop_sec)
        notes.append(
            {
                "note": _note(med),
                "median_hz": round(med, 2),
                "duration_sec": round(dur, 2),
                "start_sec": round(first * hop_sec, 2),
                "has_vibrato": vib is not None,
                "vibrato_rate_hz": vib["rate_hz"] if vib else None,
                "vibrato_extent_cents": vib["extent_cents"] if vib else None,
            }
        )

    for i in range(n):
        if voiced[i]:
            if not cur:
                cur = [i]
                gap = 0
                continue
            ref = float(np.median(f0[cur]))
            c = 1200.0 * np.log2(f0[i] / ref) if ref > 0 else 999
            if abs(c) <= tol_cents:
                cur.append(i)
                gap = 0
            else:
                close(cur)
                cur = [i]
                gap = 0
        else:
            if cur:
                gap += 1
                if gap > max_gap:
                    close(cur)
                    cur = []
                    gap = 0
    close(cur)

    notes.sort(key=lambda d: d["duration_sec"], reverse=True)
    return notes[:10]


def _vibrato_summary(notes: list[dict]) -> dict:
    if not notes:
        return {"fraction_with_vibrato": 0.0, "mean_rate_hz": None, "mean_extent_cents": None}
    with_vib = [n for n in notes if n["has_vibrato"]]
    frac = len(with_vib) / len(notes)
    if with_vib:
        rate = float(np.mean([n["vibrato_rate_hz"] for n in with_vib]))
        ext = float(np.mean([n["vibrato_extent_cents"] for n in with_vib]))
    else:
        rate = ext = None
    return {
        "fraction_with_vibrato": round(frac, 2),
        "mean_rate_hz": round(rate, 2) if rate else None,
        "mean_extent_cents": round(ext, 1) if ext else None,
    }


# --------------------------------------------------------------------------
# 4. breathiness: HNR (parselmouth) + spectral centroid, gated to voiced frames
# --------------------------------------------------------------------------
def _voiced_at_times(frame_times: np.ndarray, p: dict) -> np.ndarray:
    """Map the crepe voiced mask onto arbitrary frame times (nearest frame)."""
    ct = p["times"]
    voiced = p["voiced"]
    if ct.size == 0:
        return np.zeros(len(frame_times), dtype=bool)
    idx = np.clip(np.searchsorted(ct, frame_times), 0, len(ct) - 1)
    return voiced[idx]


def _breathiness(stem_path: Path, y22: np.ndarray, p: dict) -> dict:
    # spectral centroid over voiced frames (always available via librosa)
    hop = 512
    cent = librosa.feature.spectral_centroid(y=y22, sr=SAMPLE_RATE, hop_length=hop)[0]
    ftimes = librosa.frames_to_time(np.arange(len(cent)), sr=SAMPLE_RATE, hop_length=hop)
    vmask = _voiced_at_times(ftimes, p)
    centroid = float(np.mean(cent[vmask])) if vmask.any() else float(np.mean(cent))

    # HNR via parselmouth if available; else spectral-flatness "noisiness"
    mean_hnr = None
    noisiness = None
    method = None
    try:
        import parselmouth

        snd = parselmouth.Sound(str(stem_path))
        harm = snd.to_harmonicity_cc()
        vals = harm.values[harm.values != -200]
        if vals.size:
            mean_hnr = float(np.mean(vals))
            method = "parselmouth"
    except Exception:
        pass
    if method is None:
        flat = librosa.feature.spectral_flatness(y=y22, hop_length=hop)[0]
        vm = vmask[: len(flat)] if len(vmask) >= len(flat) else np.resize(vmask, len(flat))
        noisiness = float(np.mean(flat[vm])) if vm.any() else float(np.mean(flat))
        method = "spectral_flatness_noisiness"

    return {
        "mean_hnr_db": round(mean_hnr, 2) if mean_hnr is not None else None,
        "hnr_method": method,
        "noisiness": round(noisiness, 4) if noisiness is not None else None,
        "mean_spectral_centroid_hz": round(centroid, 1),
    }


# --------------------------------------------------------------------------
# 5. timbre embedding: resemblyzer if available, else MFCC-stats
# --------------------------------------------------------------------------
def _timbre(stem_path: Path, y22: np.ndarray) -> dict:
    try:
        from resemblyzer import VoiceEncoder, preprocess_wav

        wav = preprocess_wav(stem_path)
        enc = VoiceEncoder(device="cpu", verbose=False)
        emb = enc.embed_utterance(wav)
        return {"embedding": [float(x) for x in emb], "method": "resemblyzer"}
    except Exception:
        mfcc = librosa.feature.mfcc(y=y22, sr=SAMPLE_RATE, n_mfcc=20)
        emb = np.concatenate([mfcc.mean(axis=1), mfcc.std(axis=1)])
        return {"embedding": [float(x) for x in emb], "method": "mfcc_stats"}


# --------------------------------------------------------------------------
# pitch contour for the live timeline (downsampled)
# --------------------------------------------------------------------------
def _pitch_track(
    f0: np.ndarray, voiced: np.ndarray, hop_sec: float, step: int = 3
) -> dict:
    """Downsampled f0 contour for the UI timeline.

    Keeps every `step`-th frame (10 ms -> 30 ms), with `null` where the frame is
    unvoiced and Hz rounded to 0.1. ~30 points/sec keeps the JSON small while
    staying smooth enough for a live note readout.
    """
    out: list[float | None] = []
    n = len(f0)
    for i in range(0, n, step):
        out.append(round(float(f0[i]), 1) if voiced[i] else None)
    return {"hop_sec": round(hop_sec * step, 4), "f0_hz": out}


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------
def extract_features(stem_path: Path, sha1: str, filename: str) -> dict:
    stem_path = Path(stem_path)
    y22, _ = librosa.load(str(stem_path), sr=SAMPLE_RATE, mono=True)
    duration = float(len(y22) / SAMPLE_RATE)

    p = pitch_mod.track_pitch(stem_path)
    f0, voiced, hop_sec = p["f0_hz"], p["voiced"], p["hop_sec"]
    voiced_fraction = float(voiced.mean()) if voiced.size else 0.0

    sustained = _detect_sustained_notes(f0, voiced, hop_sec)

    return {
        "sha1": sha1,
        "filename": filename,
        "feature_version": FEATURE_VERSION,
        "duration_sec": round(duration, 1),
        "voiced_fraction": round(voiced_fraction, 3),
        "pitch": _pitch_distribution(f0, voiced),
        "pitch_track": _pitch_track(f0, voiced, hop_sec),
        "sustained_notes": sustained,
        "vibrato": _vibrato_summary(sustained),
        "breathiness": _breathiness(stem_path, y22, p),
        "timbre": _timbre(stem_path, y22),
    }
