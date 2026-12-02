"""Turn the aggregate analysis into plain English + a search-vocabulary card.

No LLM calls — deterministic templates driven by the numbers. This is the
"what is the thing?" deliverable and the terms the user takes to Google/Reddit.
"""
from __future__ import annotations


def _note(hz: float) -> str:
    # librosa imported lazily so the web server boots fast (librosa/numba is a
    # multi-second import); it's only needed once a summary is actually built.
    try:
        import librosa

        return librosa.hz_to_note(hz, unicode=False)
    except Exception:
        return f"{hz:.0f}Hz"


def _fmt(feature: dict) -> str:
    """One human sentence describing a consistent scalar feature."""
    key = feature["key"]
    lo, hi = feature["min"], feature["max"]
    mean = feature["mean"]
    cov, n = feature["coverage"], feature["n"]

    if key in ("pitch_median_hz", "tessitura_center_hz", "sustained_pitch_center_hz"):
        return (
            f"{cov} of {n} songs share a {feature['label']} around "
            f"{_note(mean)} (range {_note(lo)}–{_note(hi)})."
        )
    if key == "tessitura_width_semitones":
        return (
            f"The singers stay within a narrow {mean:.1f}-semitone core range "
            f"({lo:.1f}–{hi:.1f} across songs) — not big belters, but focused."
        )
    if key == "sustained_max_duration_sec":
        return (
            f"Long held notes are consistent: the longest sustained note averages "
            f"{mean:.1f}s ({lo:.1f}–{hi:.1f}s across songs)."
        )
    if key == "hnr_db":
        tag = "breathy/airy" if mean < 12 else ("clear" if mean < 18 else "clean/belted")
        return (
            f"Breathiness is consistent and {tag}: HNR averages {mean:.1f} dB "
            f"({lo:.1f}–{hi:.1f} dB; typical pop sits near 15)."
        )
    if key == "vibrato_rate_hz":
        return f"Where vibrato appears it clusters around {mean:.1f} Hz — a uniform, gentle rate."
    if key == "vibrato_fraction":
        return f"Vibrato usage is consistent: about {mean*100:.0f}% of sustained notes carry it."
    if key == "spectral_centroid_hz":
        tag = "warm/dark" if mean < 1800 else ("balanced" if mean < 3000 else "bright/airy")
        return f"Timbre brightness is uniformly {tag} (spectral centroid ~{mean:.0f} Hz)."
    return f"{feature['label']} is consistent (mean {mean:.1f} {feature['unit']})."


def _search_terms(agg: dict) -> list[str]:
    """Map the findings to a few honest, human-searchable descriptors."""
    terms: list[str] = []
    by_key = {f["key"]: f for f in agg["features"]}

    hnr = by_key.get("hnr_db", {}).get("mean")
    centroid = by_key.get("spectral_centroid_hz", {}).get("mean")
    center = by_key.get("tessitura_center_hz", {}).get("mean")
    width = by_key.get("tessitura_width_semitones", {}).get("mean")
    vib_frac = by_key.get("vibrato_fraction", {}).get("mean")
    sustain = by_key.get("sustained_max_duration_sec", {}).get("mean")

    breathy = hnr is not None and hnr < 12
    airy = centroid is not None and centroid > 2800
    high = center is not None and center > 300     # ~ above D4
    low = center is not None and center < 220       # ~ below A3
    narrow = width is not None and width < 7
    light_vib = vib_frac is not None and 0.2 < vib_frac < 0.75
    long_sustains = sustain is not None and sustain > 1.5

    if breathy and (high or airy):
        terms += ["breathy vocals", "airy head voice", "whisper / bedroom pop vocals"]
    elif breathy:
        terms += ["breathy vocals", "soft intimate vocals"]
    if high and not breathy:
        terms += ["bright high tenor / soprano vocals"]
    if low:
        terms += ["warm low-register vocals", "husky vocals"]
    if narrow:
        terms.append("understated / conversational singing")
    if light_vib:
        terms.append("light vibrato")
    if long_sustains:
        terms.append("long sustained notes")
    if airy and "airy head voice" not in " ".join(terms):
        terms.append("airy tone")

    # de-dup, preserve order, cap at 6
    seen, out = set(), []
    for t in terms:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:6] or ["soft indie vocals"]


def summarize(agg: dict) -> dict:
    """Return {headline, bullets[], search_terms[], outlier_note}."""
    if agg.get("song_count", 0) == 0:
        return {
            "headline": "No analyzed songs yet.",
            "bullets": [],
            "search_terms": [],
            "outlier_note": None,
        }
    if agg["song_count"] == 1:
        return {
            "headline": "Only one song analyzed — add more to find what they share.",
            "bullets": [],
            "search_terms": _search_terms(agg),
            "outlier_note": None,
        }

    # Lead with the 2-3 most consistent, meaningful features.
    ranked = [f for f in agg["features"] if f["consistency"] >= 0.45]
    ranked = ranked[:3] if ranked else agg["features"][:2]
    bullets = [_fmt(f) for f in ranked]

    top = agg["features"][0] if agg["features"] else None
    headline = (
        f"Across {agg['song_count']} songs, the most consistent vocal trait is "
        f"{top['label']}."
        if top
        else f"Analyzed {agg['song_count']} songs."
    )

    outlier_note = None
    outliers = agg.get("timbre", {}).get("outliers", [])
    if outliers:
        names = ", ".join(o["filename"] for o in outliers[:2])
        outlier_note = (
            f"Timbre-wise, {names} stand{'s' if len(outliers)==1 else ''} apart from the "
            f"rest of the playlist — worth a listen to hear what's different."
        )

    return {
        "headline": headline,
        "bullets": bullets,
        "search_terms": _search_terms(agg),
        "outlier_note": outlier_note,
    }
