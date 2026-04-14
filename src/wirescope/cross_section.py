"""Cross-section extraction: slice the corridor perpendicular to chainage."""

from __future__ import annotations

import numpy as np


def extract_cross_section(
    chainage_s: np.ndarray,
    cross_d: np.ndarray,
    height_z: np.ndarray,
    classification: np.ndarray,
    section_chainage: float,
    half_width: float = 2.0,
) -> dict:
    """Extract points within a thin perpendicular slice at a given chainage.

    Parameters
    ----------
    chainage_s : (N,) chainage along corridor
    cross_d : (N,) cross-track distance from centerline
    height_z : (N,) height (absolute Z)
    classification : (N,) class labels
    section_chainage : center of the slice along chainage
    half_width : half-thickness of the slice (default ±2m)

    Returns
    -------
    dict with keys: 'd', 'z', 'classification', 'indices'
    All arrays are for points within the slice only.
    """
    mask = (chainage_s >= section_chainage - half_width) & \
           (chainage_s <= section_chainage + half_width)

    return {
        "d": cross_d[mask],
        "z": height_z[mask],
        "classification": classification[mask],
        "indices": np.where(mask)[0],
        "n_points": int(mask.sum()),
    }
