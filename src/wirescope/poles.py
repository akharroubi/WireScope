"""Pole detection: connected components on pole-classified points + validation filters.

Strategy:
  1. Extract points classified as poles (configurable class, default 7) with sufficient HAG
  2. Connected components in XY (like CloudCompare) to group into individual structures
  3. Per-component validation: height, spread, verticality
  4. Wire proximity check: real poles have wires (configurable class, default 5) nearby; tree trunks don't
  5. Spacing regularity check along corridor chainage
"""

from __future__ import annotations

import logging
from typing import Callable

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import lil_matrix
from scipy.sparse.csgraph import connected_components

from wirescope.config import PoleConfig
from wirescope.project import PoleCandidate

log = logging.getLogger(__name__)


def detect_poles(
    xyz: np.ndarray,
    classification: np.ndarray,
    hag: np.ndarray,
    chainage_fn: Callable[[np.ndarray], np.ndarray],
    config: PoleConfig,
    progress_callback: Callable[[float, str], None] | None = None,
) -> list[PoleCandidate]:
    """Detect pole/tower structures from classified point cloud.

    Parameters
    ----------
    xyz : (N, 3) all points
    classification : (N,) per-point class labels
    hag : (N,) height above ground
    chainage_fn : callable(xyz_n3) -> chainage for each point
    config : PoleConfig with detection parameters
    progress_callback : optional (pct, msg) callback

    Returns
    -------
    List of PoleCandidate sorted by chainage
    """

    def _progress(pct, msg):
        if progress_callback:
            progress_callback(pct, msg)

    # ----- Step 1: Extract pole-classified points --------------------------
    _progress(5, "Extracting pole-classified points...")
    pole_mask = (classification == config.pole_class) & (hag >= 3.0)
    pole_idx = np.where(pole_mask)[0]
    pole_xyz = xyz[pole_idx]
    pole_hag = hag[pole_idx]

    if len(pole_xyz) < config.min_points:
        log.warning(f"Only {len(pole_xyz)} pole points found (need {config.min_points})")
        return []

    log.info(f"Pole points (class {config.pole_class}): {len(pole_xyz):,}")

    # ----- Step 2: Connected components in XY ------------------------------
    _progress(20, "Building connectivity graph...")
    pole_xy = pole_xyz[:, :2]
    tree = cKDTree(pole_xy)

    # Build adjacency: two points are connected if within connectivity_radius in XY
    pairs = tree.query_pairs(r=config.connectivity_radius_m, output_type="ndarray")
    n = len(pole_xy)

    if len(pairs) == 0:
        log.warning("No connected pairs found among pole points")
        return []

    adj = lil_matrix((n, n), dtype=bool)
    adj[pairs[:, 0], pairs[:, 1]] = True
    adj[pairs[:, 1], pairs[:, 0]] = True

    n_components, labels = connected_components(adj, directed=False)
    log.info(f"Connected components: {n_components}")
    _progress(40, f"Analyzing {n_components} components...")

    # ----- Step 3: Per-component validation --------------------------------
    # Pre-compute wire point positions for proximity check
    wire_mask = classification == config.wire_class
    wire_xy = xyz[wire_mask, :2] if wire_mask.any() else np.empty((0, 2))
    wire_tree = cKDTree(wire_xy) if len(wire_xy) > 0 else None

    candidates = []
    for comp_id in range(n_components):
        comp_mask = labels == comp_id
        n_pts = comp_mask.sum()

        if n_pts < config.min_points:
            continue

        comp_xyz = pole_xyz[comp_mask]
        comp_hag = pole_hag[comp_mask]
        comp_xy = comp_xyz[:, :2]

        # Centroid
        cx, cy = comp_xy.mean(axis=0)
        z_base = comp_xyz[:, 2].min()
        z_top = comp_xyz[:, 2].max()
        # Height = max HAG (true height above ground), not z_top - z_base
        # which underestimates because pole points are pre-filtered to HAG >= 3m
        height = float(comp_hag.max())

        # Height filter
        if height < config.min_height_m or height > config.max_height_m:
            continue

        # XY spread (standard deviation)
        xy_spread = comp_xy.std(axis=0).max()
        if xy_spread > config.max_xy_spread_m:
            continue

        # ----- Step 4: Wire proximity check --------------------------------
        has_nearby_wires = False
        if wire_tree is not None:
            # Check if any wire points are within proximity radius of the pole centroid
            nearby_count = wire_tree.query_ball_point([cx, cy], r=config.wire_proximity_radius_m)
            has_nearby_wires = len(nearby_count) > 0

        # Compute chainage
        centroid_3d = np.array([[cx, cy, (z_base + z_top) / 2]])
        chainage_val = float(chainage_fn(centroid_3d)[0])

        # Confidence: higher if tall, narrow, and has wires
        conf = 0.0
        conf += 0.3 * min(height / 20.0, 1.0)  # taller = better, capped at 20m
        conf += 0.3 * max(0, 1.0 - xy_spread / config.max_xy_spread_m)  # narrower = better
        conf += 0.3 * (1.0 if has_nearby_wires else 0.0)
        conf += 0.1 * min(n_pts / 100.0, 1.0)  # more points = better

        # Auto-status: confirm if high confidence + has wires, otherwise auto for review
        if has_nearby_wires and conf >= 0.6:
            status = "confirmed"
        elif not has_nearby_wires:
            status = "auto"  # needs user review (likely tree trunk)
        else:
            status = "auto"

        candidates.append(PoleCandidate(
            pole_id=len(candidates),
            x=float(cx),
            y=float(cy),
            z_base=float(z_base),
            z_top=float(z_top),
            height=float(height),
            n_points=int(n_pts),
            has_nearby_wires=has_nearby_wires,
            status=status,
            chainage=chainage_val,
        ))

    log.info(f"Valid pole candidates: {len(candidates)}")
    _progress(70, "Checking spacing regularity...")

    # ----- Step 5: Sort by chainage and check spacing ----------------------
    candidates.sort(key=lambda p: p.chainage)

    # Re-number IDs after sorting
    for i, c in enumerate(candidates):
        c.pole_id = i

    # Flag anomalous spacing
    if len(candidates) >= 3:
        spacings = []
        for i in range(len(candidates) - 1):
            spacings.append(candidates[i + 1].chainage - candidates[i].chainage)
        spacings = np.array(spacings)

        if len(spacings) > 0:
            median_spacing = np.median(spacings)
            log.info(f"Median pole spacing: {median_spacing:.0f} m")

            # Flag poles that create anomalously short or long spans
            for i, sp in enumerate(spacings):
                if sp < median_spacing * 0.3 or sp > median_spacing * 2.5:
                    # The pole at the boundary of the anomalous span needs review
                    if candidates[i + 1].status == "confirmed":
                        candidates[i + 1].status = "auto"
                        log.info(
                            f"Pole {candidates[i+1].pole_id} flagged: "
                            f"spacing {sp:.0f}m vs median {median_spacing:.0f}m"
                        )

    n_confirmed = sum(1 for c in candidates if c.status == "confirmed")
    n_review = sum(1 for c in candidates if c.status == "auto")
    log.info(f"Auto-confirmed: {n_confirmed}, needs review: {n_review}")
    _progress(100, f"Done: {len(candidates)} poles ({n_confirmed} confirmed, {n_review} to review)")

    return candidates
