"""Vocal isolation: mixed track -> isolated vocal stem WAV.

First choice is Demucs (htdemucs). Idempotent: if the stem already exists for a
file's content hash, we reuse it. The stem is written at Demucs' native sample
rate (44.1 kHz) so it plays back cleanly in the browser; feature extraction
resamples to SAMPLE_RATE separately.
"""
from __future__ import annotations

from pathlib import Path

from ..config import file_sha1, stem_path, STEMS_DIR

_model = None  # lazily constructed; loading htdemucs weights is slow


def _get_model():
    global _model
    if _model is None:
        from demucs.pretrained import get_model

        m = get_model("htdemucs")
        m.cpu()          # AMD GPU, no CUDA on this machine
        m.eval()
        _model = m
    return _model


def separate(audio_path: Path, sha1: str | None = None) -> Path:
    """Return the path to the isolated vocal WAV for `audio_path`.

    Runs Demucs only if the stem is not already cached. Uses the official
    lower-level flow (get_model + apply_model) with the same input
    normalization demucs' own CLI applies.
    """
    import numpy as np
    import soundfile as sf
    import torch
    from demucs.apply import apply_model
    from demucs.audio import AudioFile

    audio_path = Path(audio_path)
    if sha1 is None:
        sha1 = file_sha1(audio_path)
    out = stem_path(sha1)
    if out.exists() and out.stat().st_size > 0:
        return out

    out.parent.mkdir(parents=True, exist_ok=True)
    model = _get_model()

    # Load at the model's native rate/channels (ffmpeg-backed, handles all our
    # formats and unicode filenames).
    wav = AudioFile(audio_path).read(
        streams=0, samplerate=model.samplerate, channels=model.audio_channels
    )
    ref = wav.mean(0)
    wav = (wav - ref.mean()) / (ref.std() + 1e-8)

    with torch.no_grad():
        sources = apply_model(
            model, wav[None], device="cpu", split=True, overlap=0.25, progress=False
        )[0]
    sources = sources * ref.std() + ref.mean()

    vocals = sources[model.sources.index("vocals")]  # (channels, samples)

    # Write with soundfile (torchaudio 2.11's save now needs torchcodec, which
    # we don't install). soundfile wants (samples, channels); clamp to avoid
    # clipping after denormalization.
    data = vocals.cpu().numpy().T
    peak = float(np.abs(data).max()) if data.size else 0.0
    if peak > 1.0:
        data = data / peak
    sf.write(str(out), data, samplerate=model.samplerate, subtype="PCM_16")
    return out


def decode_full(audio_path: Path, sha1: str | None = None) -> Path:
    """Return a WAV of the whole mix (no vocal isolation) for `audio_path`.

    Used by the "whole song" analysis mode. Decodes via the same ffmpeg-backed
    reader as separation so every input format / unicode filename works, but
    skips Demucs entirely (fast). Idempotent like `separate`.
    """
    import numpy as np
    import soundfile as sf
    from demucs.audio import AudioFile

    audio_path = Path(audio_path)
    if sha1 is None:
        sha1 = file_sha1(audio_path)
    out = stem_path(sha1, mode="full")
    if out.exists() and out.stat().st_size > 0:
        return out

    out.parent.mkdir(parents=True, exist_ok=True)
    # 44.1 kHz stereo, matching the vocal stem so playback/analysis are uniform.
    wav = AudioFile(audio_path).read(streams=0, samplerate=44100, channels=2)
    data = wav.cpu().numpy().T
    peak = float(np.abs(data).max()) if data.size else 0.0
    if peak > 1.0:
        data = data / peak
    sf.write(str(out), data, samplerate=44100, subtype="PCM_16")
    return out


__all__ = ["separate", "decode_full", "STEMS_DIR"]
