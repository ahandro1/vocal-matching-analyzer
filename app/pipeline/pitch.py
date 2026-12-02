"""Fundamental-frequency (f0) tracking + voiced-frame gating on the vocal stem.

First choice: torchcrepe (CREPE) at a 10 ms hop, which needs 16 kHz mono audio.
Returns per-frame time / f0 / confidence arrays plus a boolean voiced mask, all
downstream features consume these.
"""
from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

CREPE_SR = 16000        # torchcrepe requires 16 kHz
HOP_MS = 10
HOP = CREPE_SR * HOP_MS // 1000   # 160 samples
FMIN, FMAX = 65.0, 1100.0         # human singing range (C2..~C#6)
VOICED_THRESHOLD = 0.5            # periodicity/confidence gate


def _load_16k(stem_path: Path) -> np.ndarray:
    y, _ = librosa.load(str(stem_path), sr=CREPE_SR, mono=True)
    return y


def track_pitch(stem_path: Path) -> dict:
    """Return {times, f0_hz, confidence, voiced, sr, hop} over the whole stem."""
    y = _load_16k(stem_path)

    import torch
    import torchcrepe

    audio = torch.tensor(y, dtype=torch.float32).unsqueeze(0)  # (1, samples)
    # 'tiny' model keeps CPU cost low; adequate on isolated vocals.
    f0, periodicity = torchcrepe.predict(
        audio,
        CREPE_SR,
        HOP,
        FMIN,
        FMAX,
        model="tiny",
        return_periodicity=True,
        device="cpu",
        batch_size=512,
        pad=True,
    )
    f0 = f0.squeeze(0).cpu().numpy().astype(float)
    conf = periodicity.squeeze(0).cpu().numpy().astype(float)

    # Light denoise: torchcrepe recommends a small median/mean smoothing.
    try:
        import torchcrepe.filter as _filter  # noqa: F401
        f0_t = torch.tensor(f0).unsqueeze(0)
        conf_t = torch.tensor(conf).unsqueeze(0)
        conf_t = torchcrepe.filter.median(conf_t, 3)
        f0_t = torchcrepe.filter.mean(f0_t, 3)
        f0 = f0_t.squeeze(0).cpu().numpy().astype(float)
        conf = conf_t.squeeze(0).cpu().numpy().astype(float)
    except Exception:
        pass

    n = len(f0)
    times = (np.arange(n) * HOP / CREPE_SR).astype(float)
    voiced = (conf >= VOICED_THRESHOLD) & (f0 >= FMIN) & (f0 <= FMAX)

    return {
        "times": times,
        "f0_hz": f0,
        "confidence": conf,
        "voiced": voiced,
        "sr": CREPE_SR,
        "hop": HOP,
        "hop_sec": HOP / CREPE_SR,
    }


def hz_to_cents(f0: np.ndarray, ref_hz: float) -> np.ndarray:
    """Cents deviation of f0 from a reference frequency."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return 1200.0 * np.log2(f0 / ref_hz)
