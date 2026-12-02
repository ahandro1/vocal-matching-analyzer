# Voice-Match Finder — Phase 1

A local web tool that analyzes your reference songs' **vocals** and shows, in
plain English, what their singers have in common — so you can identify the
"thing" you're drawn to and search for more of it yourself.

## What it does

- Isolates the vocal from each song (Demucs).
- Extracts an explainable vocal fingerprint: pitch range / tessitura, **sustained
  notes** (held pitches), vibrato, breathiness (HNR), and a timbre embedding.
- Aggregates across your playlist and tells you which traits are most
  **consistent** — plus a "search vocabulary" card of terms to Google.
- Lets you **click any detected sustained note to hear that exact moment** in the
  isolated vocal (or the whole song — see modes below).
- Shows a **live pitch timeline** as the song plays, so you can watch which note
  you're hearing at any instant.
- Can **download songs straight from YouTube** into your reference folder.

## Analysis mode is per song

Each song is analyzed two ways — **Isolated vocals** and **Whole song** (no vocal
separation) — and you pick which one represents that song, right on its detail
page. That choice is what the song contributes to the cross-song "The Thing"
summary. Use whole-song for tracks where the quality you're chasing comes from
the vocal *and* the production together, not the voice alone. The Overview badges
which songs are set to whole-song so the blend is always visible. You can flip a
song's mode from either the **Per-Song Detail** tab or the **Analyze / Status**
tab — the two stay in sync. Choices are saved in `data/song_modes.json` and
persist across restarts.

## Live pitch timeline

On the Per-Song Detail tab, a timeline under the audio player shows the sung
pitch contour across the whole song, with your sustained notes highlighted. Press
play and a playhead tracks along while a large readout shows the exact note you're
hearing right now (e.g. "A4"). Click anywhere on the timeline to jump there.

## Downloading from YouTube

The **Download** tab pulls a song's audio straight into your reference folder.
Paste a YouTube link, pick a format, and click Download; it then shows up on the
Analyze tab ready to analyze. "Best (native)" keeps YouTube's original audio with
no re-encoding — the highest true quality. MP3/M4A let you choose a bitrate, and
WAV is lossless-from-the-source; note that YouTube audio is ~160 kbps lossy to
begin with, so higher settings avoid *extra* loss but can't add quality that
isn't there. Single videos only (not playlists).

If downloads ever stop working (YouTube changes their site every few months and
breaks all such tools), **double-click `update-ytdlp.bat`** — it updates the
downloader to the latest version, which fixes it. Then restart the app with
`stop.bat` + `start.bat`.

## Run it (easy way)

- **Double-click `start.bat`** — starts the app and opens it in your browser.
- **Double-click `stop.bat`** — shuts it down.

The server runs hidden in the background (no window to keep open), so `stop.bat`
is how you turn it off. The 11 reference songs are already analyzed, so it loads
right away.

### Or from a terminal

```
./.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000
```
then open <http://127.0.0.1:8000>.

## Adding more songs

Drop any audio file (`.mp3 .wav .flac .m4a .ogg`) into
`reference songs with the voice/`, open the **Analyze / Status** tab, and click
**Analyze all**. New songs are analyzed in **both** modes (whole-song analysis is
cheap since it skips vocal separation), so you can flip any song's mode instantly
afterward. New songs are picked up automatically and folded into the summary;
removing a file drops it back out. Nothing is hardcoded to a fixed song list.

## Layout

- `app/pipeline/` — separation, pitch, features, aggregation, summary.
- `app/analyze.py` — batch runner (`python -m app.analyze` = both modes; add
  `--full` or `--vocals` for one, `--force` to recompute) + cache access.
- `app/main.py` — FastAPI backend.
- `app/download.py` — YouTube audio download via yt-dlp.
- `app/static/` — the web UI (vanilla JS + Chart.js + a custom pitch-timeline canvas).
- `data/` — vocal stems + per-song feature JSON + `song_modes.json` (gitignored;
  regenerable except your per-song mode choices).

See `NOTES.md` for build/dependency details and Windows/CPU-specific gotchas.

## Not yet built (Phase 2)

Scanning candidate artists' preview clips and ranking them against your
playlist's fingerprint. The per-song feature JSON is already the comparable
unit, so this slots on without schema changes.
