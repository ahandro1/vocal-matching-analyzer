# Build notes — fallback decisions & gotchas

Environment: Windows 10, Python 3.13.9, AMD RX 6800S (no CUDA → everything CPU),
ffmpeg 4.4 on PATH.

## Dependency path taken

| Component | Planned first choice | What we actually used | Why |
|---|---|---|---|
| Vocal separation | demucs (htdemucs) | **demucs 4.0.1, htdemucs** — but via `demucs.pretrained.get_model` + `demucs.apply.apply_model`, NOT `demucs.api.Separator` | `demucs.api` does not exist in 4.0.1; used the official lower-level flow with the same input normalization as the demucs CLI. Still the first-choice model. |
| Pitch tracking | torchcrepe | **torchcrepe 0.0.24**, model="tiny", 10 ms hop, 16 kHz | Installed and imported cleanly. No fallback needed. |
| Breathiness (HNR) | praat-parselmouth | **praat-parselmouth 0.4.7** | Installed cleanly (has wheels). `_breathiness` falls back to a spectral-flatness "noisiness" metric only if parselmouth raises at runtime. |
| Timbre embedding | resemblyzer (256-d) | **resemblyzer 0.1.4** (256-d) | Worked, but required a trick — see below. `_timbre` falls back to 40-d MFCC-stats only if resemblyzer errors at runtime. |

## The resemblyzer / webrtcvad snag (and fix)

resemblyzer hard-depends on the `webrtcvad` **distribution**, whose sdist needs
Microsoft C++ Build Tools (MSVC 14+) to compile a C extension — not installed on
this machine, so the wheel build fails.

Fix used:
1. `pip install webrtcvad-wheels` — prebuilt wheel that provides the same
   importable `webrtcvad` module.
2. `pip install --no-deps resemblyzer Unidecode` — skips pip's attempt to pull
   the unbuildable `webrtcvad` distribution; the module is already importable
   from step 1.

If this ever breaks on a rebuild, the MFCC-stats fallback in
`app/pipeline/features.py::_timbre` produces a usable (lower-fidelity) embedding
with no extra dependencies — the app keeps working.

## numpy 2.x

numpy 2.4.6 is installed and numba 0.66.0 / librosa 0.11.0 are compatible with
it, so no downgrade was needed.

## Analysis modes (per song)

Each song can be analyzed as isolated vocals (`vocals`, Demucs) or the whole mix
(`full`, decode only — no separation). Both are cached independently:
`data/cache/<sha1>.json` (vocals) and `<sha1>.full.json` (full); audio at
`data/stems/<sha1>/vocals.wav` and `full.wav`.

The choice is **per song**, persisted in `data/song_modes.json` (`{sha1: mode}`,
default `vocals` when absent). `build_summary()`/`load_all_cached()` with no mode
arg use each song's chosen mode (falling back to the other cache if the chosen
one is missing, so a song is never dropped) — this is the mixed aggregate behind
"The Thing". Passing an explicit mode forces a uniform single-mode view.
`GET /api/summary` defaults to per-song; `?mode=` forces uniform. Set a choice
with `PUT /api/songs/{sha1}/mode`.

Comparing a vocal stem against a whole mix in the same aggregate is intentional,
not a bug: for songs the user flips, the production is part of the quality being
matched. Embeddings are NOT normalized across modes.

## pitch_track (feature_version 3)

Each cache JSON carries a `pitch_track` = `{hop_sec: 0.03, f0_hz: [...]}` — the
CREPE f0 contour downsampled to every 3rd frame (30 ms), `null` where unvoiced,
Hz rounded to 0.1. It drives the live pitch timeline on the detail page. Adds
~35 KB/song; total JSON stays well under 150 KB. Bumping `FEATURE_VERSION`
(now 3) invalidates old caches; re-run `python -m app.analyze` (stems cached, so
no Demucs — minutes, not the full batch).

## YouTube download (yt-dlp)

`app/download.py` uses **yt-dlp** (NOT the dead youtube-dl). Default format is
`best` = the native stream (usually Opus in .opus, sometimes .m4a) with NO
transcode — highest true quality. `.opus`/`.webm` were added to
`AUDIO_EXTENSIONS`; ffmpeg 4.4 decodes them and the whole pipeline (Demucs +
librosa + parselmouth + resemblyzer) works on them unchanged (verified with a
real download end-to-end).

**If downloads start failing** (YouTube changes their internals every few months):
run `update-ytdlp.bat` (or `pip install -U yt-dlp`) — then optionally re-pin the
new version in requirements.txt. This is expected maintenance, not a bug in this
app. If a specific codec ever fails to decode, switch the default in
`download.py` to `preferredcodec: "m4a"`.

## Windows / path gotchas

- Project path has spaces — always quote.
- Two reference filenames contain Japanese characters; all file handling uses
  pathlib + UTF-8 JSON (`ensure_ascii=False`). Never shell-glob those names.
