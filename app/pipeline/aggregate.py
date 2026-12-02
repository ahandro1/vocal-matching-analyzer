"""Cross-song commonality analysis — the engine behind "what is the thing?".

Given every song that currently has a cached feature JSON, rank the scalar
vocal features by how *consistent* they are across the playlist. A feature that
barely varies is likely the shared quality the user is drawn to.

Also computes the timbre similarity matrix (cosine) so the UI can show which
songs cohere and which is the odd one out.

Pure numpy/stdlib — no audio libraries, no model, no network.
"""
from __future__ import annotations

import math
from statistics import median

import numpy as np

from .schema import SCALAR_FEATURES, scalar_value


def _consistency(values: list[float]) -> float:
    """0..1 score: 1 = identical across songs, 0 = wildly spread.

    Uses robust relative spread (IQR / |median|) mapped through a soft curve so
    the score is comparable across features with different units.
    """
    vals = [v for v in values if v is not None and not math.isnan(v)]
    if len(vals) < 2:
        return 0.0
    med = median(vals)
    if med == 0:
        med = 1e-9
    q1, q3 = np.percentile(vals, [25, 75])
    rel_spread = (q3 - q1) / abs(med)
    # rel_spread 0 -> 1.0 ; ~0.25 -> ~0.5 ; large -> 0
    return float(1.0 / (1.0 + 4.0 * rel_spread))


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def aggregate(songs: list[dict]) -> dict:
    """Build the aggregate summary object from a list of per-song feature dicts.

    Always computed live over whatever is passed in, so the result tracks the
    current playlist as songs are added or removed.
    """
    songs = [s for s in songs if s]
    result: dict = {
        "song_count": len(songs),
        "features": [],
        "timbre": {"labels": [], "matrix": [], "outliers": []},
    }
    if not songs:
        return result

    # --- Scalar feature consistency ranking -------------------------------
    for key, (label, unit) in SCALAR_FEATURES.items():
        raw = [scalar_value(s, key) for s in songs]
        vals = [v for v in raw if v is not None and not (isinstance(v, float) and math.isnan(v))]
        if len(vals) < 2:
            continue
        result["features"].append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "consistency": _consistency(vals),
                "mean": float(np.mean(vals)),
                "median": float(median(vals)),
                "min": float(np.min(vals)),
                "max": float(np.max(vals)),
                "coverage": len(vals),           # how many songs had the value
                "n": len(songs),
                "per_song": [
                    {"filename": s.get("filename"), "value": v}
                    for s, v in zip(songs, raw)
                ],
            }
        )
    result["features"].sort(key=lambda f: f["consistency"], reverse=True)

    # --- Timbre similarity matrix -----------------------------------------
    embs, labels = [], []
    for s in songs:
        emb = s.get("timbre", {}).get("embedding")
        if emb:
            embs.append(np.asarray(emb, dtype=float))
            labels.append(s.get("filename"))
    if len(embs) >= 2:
        n = len(embs)
        matrix = [[_cosine(embs[i], embs[j]) for j in range(n)] for i in range(n)]
        result["timbre"]["labels"] = labels
        result["timbre"]["matrix"] = matrix
        # Outlier = lowest mean similarity to the others.
        mean_sim = []
        for i in range(n):
            others = [matrix[i][j] for j in range(n) if j != i]
            mean_sim.append(sum(others) / len(others))
        order = sorted(range(n), key=lambda i: mean_sim[i])
        # Flag as outlier only if noticeably below the pack.
        pack_mean = float(np.mean(mean_sim))
        result["timbre"]["outliers"] = [
            {"filename": labels[i], "mean_similarity": round(mean_sim[i], 3)}
            for i in order
            if mean_sim[i] < pack_mean - 0.12
        ]
    return result
