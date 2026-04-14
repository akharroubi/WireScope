"""Vegetation encroachment: 3D distance from vegetation to validated catenaries."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from wirescope.catenary import catenary_func, point_to_catenary_distance_batch
from wirescope.project import CatenaryModel, EncroachmentStats

log = logging.getLogger(__name__)


@dataclass
class EncroachmentResult:
    """Per-point encroachment results for vegetation in one span."""

    veg_indices: np.ndarray     # indices into the original point array
    min_distance: np.ndarray    # (N_veg,) distance to nearest wire
    nearest_wire: np.ndarray    # (N_veg,) wire_id of nearest wire
    risk_level: np.ndarray      # (N_veg,) 0=safe, 1=warning, 2=critical
    veg_xyz: np.ndarray         # (N_veg, 3) vegetation point positions
    stats: EncroachmentStats


def compute_encroachment(
    xyz: np.ndarray,
    classification: np.ndarray,
    hag: np.ndarray,
    chainage_s: np.ndarray,
    cross_d: np.ndarray,
    height_z: np.ndarray,
    catenaries: list[CatenaryModel],
    span_id: str,
    wire_class: int = 5,
    pole_class: int = 7,
    ground_class: int = 1,
    critical_distance: float = 3.0,
    warning_distance: float = 5.0,
    min_veg_hag: float = 1.0,
    progress_callback=None,
) -> EncroachmentResult:
    """Compute vegetation encroachment for one span.

    Parameters
    ----------
    xyz : (N,) all points in the tile(s) covering this span
    classification : (N,) class labels
    hag : (N,) height above ground
    chainage_s, cross_d, height_z : (N,) corridor coordinates
    catenaries : validated catenary models for this span
    span_id : span identifier
    wire_class, pole_class, ground_class : class numbers to exclude
    critical_distance, warning_distance : risk thresholds (m)
    min_veg_hag : minimum HAG to consider as vegetation (m)
    progress_callback : optional (pct, msg) callback

    Returns
    -------
    EncroachmentResult with per-point distances, risk levels, and summary stats
    """
    if not catenaries:
        log.warning(f"Span {span_id}: no validated catenaries")
        empty = np.array([], dtype=np.float64)
        return EncroachmentResult(
            veg_indices=np.array([], dtype=np.int64),
            min_distance=empty,
            nearest_wire=np.array([], dtype=np.int32),
            risk_level=np.array([], dtype=np.int32),
            veg_xyz=np.empty((0, 3)),
            stats=EncroachmentStats(span_id=span_id),
        )

    # Determine span chainage bounds from catenaries
    ch_min = min(c.span_start for c in catenaries)
    ch_max = max(c.span_end for c in catenaries)
    margin = 5.0

    # Vegetation mask: not ground, not wire, not pole, HAG above threshold, within span
    veg_mask = (
        (classification != ground_class) &
        (classification != wire_class) &
        (classification != pole_class) &
        (hag >= min_veg_hag) &
        (chainage_s >= ch_min - margin) &
        (chainage_s <= ch_max + margin)
    )

    veg_idx = np.where(veg_mask)[0]
    n_veg = len(veg_idx)

    if n_veg == 0:
        log.info(f"Span {span_id}: no vegetation points in span bounds")
        return EncroachmentResult(
            veg_indices=np.array([], dtype=np.int64),
            min_distance=np.array([], dtype=np.float64),
            nearest_wire=np.array([], dtype=np.int32),
            risk_level=np.array([], dtype=np.int32),
            veg_xyz=np.empty((0, 3)),
            stats=EncroachmentStats(span_id=span_id),
        )

    log.info(f"Span {span_id}: computing encroachment for {n_veg:,} vegetation points")

    if progress_callback:
        progress_callback(30, f"Computing distances for {n_veg:,} points...")

    veg_s = chainage_s[veg_idx]
    veg_z = height_z[veg_idx]
    veg_d = cross_d[veg_idx]
    veg_xyz = xyz[veg_idx]

    # Compute distance to nearest catenary
    min_dist, nearest_wire = point_to_catenary_distance_batch(
        veg_s, veg_z, veg_d, catenaries
    )

    if progress_callback:
        progress_callback(70, "Classifying risk levels...")

    # Risk classification
    risk = np.zeros(n_veg, dtype=np.int32)  # 0 = safe
    risk[min_dist < warning_distance] = 1    # warning
    risk[min_dist < critical_distance] = 2   # critical

    n_critical = int((risk == 2).sum())
    n_warning = int((risk == 1).sum())
    n_safe = int((risk == 0).sum())

    # Find worst location
    if n_veg > 0:
        worst_idx = np.argmin(min_dist)
        min_clearance = float(min_dist[worst_idx])
        worst_chainage = float(veg_s[worst_idx])
    else:
        min_clearance = 999.0
        worst_chainage = 0.0

    log.info(
        f"Span {span_id}: {n_critical} critical, {n_warning} warning, {n_safe} safe. "
        f"Min clearance: {min_clearance:.2f}m"
    )

    if progress_callback:
        progress_callback(100, f"Done: {n_critical} critical, {n_warning} warning")

    return EncroachmentResult(
        veg_indices=veg_idx,
        min_distance=min_dist,
        nearest_wire=nearest_wire,
        risk_level=risk,
        veg_xyz=veg_xyz,
        stats=EncroachmentStats(
            span_id=span_id,
            n_critical=n_critical,
            n_warning=n_warning,
            n_safe=n_safe,
            min_clearance=min_clearance,
            worst_chainage=worst_chainage,
        ),
    )
