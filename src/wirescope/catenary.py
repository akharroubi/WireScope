"""Catenary/parabola fitting: seed-based RANSAC + least-squares refinement.

The catenary equation: z(s) = a * cosh((s - s0) / a) + z0 - a
The parabolic approximation (used for fitting): z(s) = alpha*s^2 + beta*s + gamma
For sag/span < 1/20, the parabola error vs catenary is < 1mm.
"""

from __future__ import annotations

import logging
import warnings

import numpy as np
from scipy.interpolate import interp1d

from wirescope.project import CatenaryModel

log = logging.getLogger(__name__)


def catenary_func(s: np.ndarray, a: float, s0: float, z0: float) -> np.ndarray:
    """Evaluate catenary curve at chainage positions s.

    z(s) = a * cosh((s - s0) / a) + z0 - a

    Parameters
    ----------
    s : chainage positions
    a : catenary parameter (horizontal_tension / unit_weight)
    s0 : chainage of the lowest point (vertex)
    z0 : height of the lowest point
    """
    return a * np.cosh((s - s0) / a) + z0 - a


def estimate_from_seeds(
    seed_s: np.ndarray, seed_z: np.ndarray
) -> tuple[float, float, float]:
    """Estimate initial catenary parameters from 2-3 user-picked seed points.

    Robust to degenerate cases (seeds close together, same chainage, etc.).
    Returns (a_init, s0_init, z0_init).
    """
    s_min, s_max = seed_s.min(), seed_s.max()
    s_range = max(s_max - s_min, 0.1)

    alpha = None

    # Try parabola fit if we have 3+ seeds with sufficient spread
    if len(seed_s) >= 3 and s_range > 1.0:
        try:
            # Normalize chainage to avoid numerical issues with large coordinates
            s_norm = (seed_s - seed_s.mean()) / max(s_range, 1.0)
            z_norm = seed_z - seed_z.mean()
            coeffs = np.polyfit(s_norm, z_norm, 2)
            alpha = coeffs[0]
        except (np.linalg.LinAlgError, ValueError):
            alpha = None

    if alpha is None or abs(alpha) < 1e-10:
        # Fallback: estimate from height difference
        z_mean = seed_z.mean()
        z_min = seed_z.min()
        sag_est = max(z_mean - z_min, 0.5)
        if s_range > 1.0:
            alpha = 4 * sag_est / (s_range ** 2)
        else:
            alpha = 0.001  # very flat, will be refined by RANSAC

    # Catenary parameter from parabola: a ≈ 1 / (2 * |alpha|)
    alpha = max(abs(alpha), 1e-8)
    a_init = 1.0 / (2.0 * alpha)
    a_init = float(np.clip(a_init, 50.0, 1e6))

    # Vertex: midpoint of seeds as initial guess
    s0_init = float(seed_s.mean())
    z0_init = float(seed_z.min())

    return a_init, s0_init, z0_init


def fit_catenary_seeded(
    wire_s: np.ndarray,
    wire_z: np.ndarray,
    wire_d: np.ndarray,
    seed_s: np.ndarray,
    seed_z: np.ndarray,
    seed_d: np.ndarray | None = None,
    wire_id: int = 0,
    span_id: str = "",
    ransac_iterations: int = 500,
    inlier_threshold: float = 0.3,
    attract_radius: float = 0.5,
    min_inliers: int = 10,
    max_sag: float = 30.0,
    min_sag: float = 0.1,
    max_rmse: float = 1.0,
    min_span_coverage: float = 0.5,
    seed_fidelity_factor: float = 5.0,
    seed_fidelity_min_m: float = 1.5,
) -> CatenaryModel | None:
    """Fit a catenary to wire points using seed-based RANSAC.

    Parameters
    ----------
    wire_s : (N,) chainage of all wire-class points in this span
    wire_z : (N,) height of wire points
    wire_d : (N,) cross-track offset of wire points
    seed_s : (2-3,) chainage of user-picked seed points
    seed_z : (2-3,) height of seed points
    wire_id : identifier for this wire
    span_id : identifier for the span
    ransac_iterations : RANSAC iterations
    inlier_threshold : max distance from curve to be an inlier (m)
    attract_radius : radius to attract nearby points to the fitted wire (m)
    min_inliers : minimum inlier count for a valid fit
    max_sag, min_sag : sag bounds (m)
    max_rmse : maximum RMSE for acceptance (m)
    min_span_coverage : minimum fraction of span covered by inliers

    Returns
    -------
    CatenaryModel or None if fitting fails
    """
    # Pre-filter: safety guard to exclude points far from centerline.
    # Callers already filter to corridor bounds, but this catches any stragglers.
    corridor_width = 30.0
    corridor_mask = np.abs(wire_d) < corridor_width
    wire_s = wire_s[corridor_mask]
    wire_z = wire_z[corridor_mask]
    wire_d = wire_d[corridor_mask]
    log.info(f"Wire {wire_id}: {corridor_mask.sum()} points within corridor (of {len(corridor_mask)})")

    if len(wire_s) < min_inliers:
        log.warning(f"Wire {wire_id}: only {len(wire_s)} points in corridor, need {min_inliers}")
        return None

    # Determine this wire's lateral position (may vary along chainage)
    if seed_d is not None and len(seed_d) > 0:
        d_offset = float(np.median(seed_d))
    else:
        seed_d_values = []
        for ss, sz in zip(seed_s, seed_z):
            dists = np.sqrt((wire_s - ss) ** 2 + (wire_z - sz) ** 2)
            nearest = np.argmin(dists)
            seed_d_values.append(wire_d[nearest])
        seed_d = np.array(seed_d_values)
        d_offset = float(np.median(seed_d))

    # Compute position-dependent lateral offset by interpolating seed d values.
    # This handles wires that drift laterally (e.g. horizontal to triangle transition).
    seed_sort_s = np.argsort(seed_s)
    if len(seed_s) >= 2 and abs(seed_d[seed_sort_s[-1]] - seed_d[seed_sort_s[0]]) > 0.5:
        # Wire has significant lateral drift: use interpolated d
        d_expected = np.interp(wire_s, seed_s[seed_sort_s], seed_d[seed_sort_s])
        d_band = 2.0
        lateral_mask = np.abs(wire_d - d_expected) < d_band
        d_start = float(np.interp(wire_s.min(), seed_s[seed_sort_s], seed_d[seed_sort_s]))
        d_end = float(np.interp(wire_s.max(), seed_s[seed_sort_s], seed_d[seed_sort_s]))
        log.info(f"Wire {wire_id}: lateral drift d={d_start:.1f}m to {d_end:.1f}m")
    else:
        # Wire has stable lateral position: use constant d_offset
        d_band = 2.0
        lateral_mask = np.abs(wire_d - d_offset) < d_band
        d_start = d_offset
        d_end = d_offset

    log.info(f"Wire {wire_id}: d_offset={d_offset:.2f}m")

    ws = wire_s[lateral_mask]
    wz = wire_z[lateral_mask]

    if len(ws) < min_inliers:
        log.warning(f"Wire {wire_id}: only {len(ws)} points in d-band")
        return None

    log.info(f"Wire {wire_id}: {len(ws)} points in d-band (before height filter)")

    # Initial estimate from seeds
    a_init, s0_init, z0_init = estimate_from_seeds(seed_s, seed_z)

    # HEIGHT FILTER: Use linear interpolation through seed points to isolate the
    # target wire layer. Start tight (±1m) to avoid capturing adjacent wires that
    # are typically 2-3m apart, then widen if not enough points.
    seed_sort = np.argsort(seed_s)
    z_interp_fn = interp1d(
        seed_s[seed_sort], seed_z[seed_sort],
        kind="linear", fill_value="extrapolate", bounds_error=False,
    )
    z_expected = z_interp_fn(ws)

    # Try progressively wider bands: 1m → 2m → 4m
    height_band = 1.0
    for band in [1.0, 2.0, 4.0]:
        height_band = band
        height_mask = np.abs(wz - z_expected) < height_band
        if height_mask.sum() >= min_inliers:
            ws = ws[height_mask]
            wz = wz[height_mask]
            break
    else:
        # Even 4m didn't yield enough — use whatever we got
        height_mask = np.abs(wz - z_expected) < 4.0
        ws = ws[height_mask]
        wz = wz[height_mask]

    if len(ws) < min_inliers:
        log.warning(f"Wire {wire_id}: only {len(ws)} points near seed height band")
        return None

    log.info(f"Wire {wire_id}: {len(ws)} points after height filter (±{height_band}m from seed line)")

    # ---- RANSAC ----
    best_inliers = None
    best_score = -1.0
    best_count = 0
    span_length = ws.max() - ws.min()
    n_pts = len(ws)
    min_sample_span = span_length * 0.2
    early_stop_ratio = 0.95

    # Pre-compute sampling weights using 2D distance (chainage + height).
    # This is critical: chainage-only weights lose bias when seeds are spread
    # across the span, letting RANSAC converge to the densest (wrong) wire.
    dists_to_seeds_2d = np.min(
        [np.sqrt((ws - ss) ** 2 + (wz - sz) ** 2) for ss, sz in zip(seed_s, seed_z)],
        axis=0,
    )
    weights = 1.0 / (dists_to_seeds_2d + 0.5)
    weights /= weights.sum()
    sample_size = min(3, n_pts)

    for iteration in range(ransac_iterations):
        idx = np.random.choice(n_pts, size=sample_size, replace=False, p=weights)
        sample_s, sample_z = ws[idx], wz[idx]

        if sample_s.max() - sample_s.min() < min_sample_span:
            continue  # samples too close together

        # Fit parabola to sample
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                coeffs = np.polyfit(sample_s, sample_z, 2)
        except (np.linalg.LinAlgError, ValueError):
            continue

        # Evaluate parabola at all points
        z_pred = np.polyval(coeffs, ws)
        residuals = np.abs(wz - z_pred)
        inlier_mask = residuals < inlier_threshold
        count = inlier_mask.sum()

        # Score = inlier count penalized by deviation from seed points.
        # A fit to the wrong wire will have high inliers but large seed error.
        seed_z_pred = np.polyval(coeffs, seed_s)
        seed_error = np.mean(np.abs(seed_z - seed_z_pred))
        if seed_error > inlier_threshold * 3:
            continue  # model doesn't pass near seeds — reject outright

        # Combined score: inlier count weighted by seed fidelity
        seed_fidelity = 1.0 / (1.0 + seed_error / inlier_threshold)
        score = count * seed_fidelity

        if score > best_score:
            best_score = score
            best_count = count
            best_inliers = inlier_mask

            if count >= n_pts * early_stop_ratio and seed_error < inlier_threshold:
                log.info(f"Wire {wire_id}: RANSAC early stop at iteration {iteration + 1} "
                         f"({count}/{n_pts} inliers, seed_err={seed_error:.3f}m)")
                break

    if best_inliers is None or best_count < min_inliers:
        log.warning(f"Wire {wire_id}: RANSAC failed, best inlier count = {best_count}")
        return None

    # ---- Least-squares refinement on inliers using PARABOLA ----
    # Parabola z = alpha*s^2 + beta*s + gamma is numerically stable
    # and identical to catenary within <1mm for real power lines.
    inlier_s = ws[best_inliers]
    inlier_z = wz[best_inliers]

    # Normalize chainage for numerical stability
    s_mean = inlier_s.mean()
    s_scale = max(inlier_s.max() - inlier_s.min(), 1.0)
    s_norm = (inlier_s - s_mean) / s_scale

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            coeffs = np.polyfit(s_norm, inlier_z, 2)
    except (np.linalg.LinAlgError, ValueError):
        log.warning(f"Wire {wire_id}: least-squares refinement failed")
        return None

    # Convert parabola coefficients to catenary parameters
    # z = alpha*s_norm^2 + beta*s_norm + gamma
    # In original coordinates: alpha_real = coeffs[0] / s_scale^2
    alpha_real = coeffs[0] / (s_scale ** 2)

    if abs(alpha_real) > 1e-10:
        a_fit = 1.0 / (2.0 * abs(alpha_real))
        s0_fit = s_mean - coeffs[1] * s_scale / (2.0 * coeffs[0])
    else:
        # Nearly flat wire — use a very large a
        a_fit = 1e6
        s0_fit = s_mean
    a_fit = float(np.clip(a_fit, 50.0, 1e6))
    z0_fit = float(np.polyval(coeffs, (s0_fit - s_mean) / s_scale))

    # Use parabola directly for evaluation (more stable than cosh for large a)
    def _eval_parabola(s):
        return np.polyval(coeffs, (s - s_mean) / s_scale)

    # Compute fit quality using parabola
    z_fitted = _eval_parabola(inlier_s)
    residuals = inlier_z - z_fitted
    rmse = float(np.sqrt(np.mean(residuals ** 2)))

    # Sag
    span_start = float(inlier_s.min())
    span_end = float(inlier_s.max())
    z_ends = _eval_parabola(np.array([span_start, span_end]))
    z_vertex = _eval_parabola(np.array([s0_fit]))
    sag = float(z_ends.mean() - z_vertex[0])

    log.info(f"Wire {wire_id}: parabola RMSE={rmse:.3f}m, sag={sag:.2f}m, inliers={best_count}")

    # ---- Seed fidelity check ----
    # Verify the refined fit still passes near the user's seed points.
    # This catches the case where LS refinement drifts to an adjacent wire.
    seed_z_fitted = _eval_parabola(seed_s)
    seed_residuals = np.abs(seed_z - seed_z_fitted)
    max_seed_err = float(seed_residuals.max())
    mean_seed_err = float(seed_residuals.mean())
    log.info(f"Wire {wire_id}: seed fidelity max={max_seed_err:.3f}m, mean={mean_seed_err:.3f}m")

    fidelity_limit = max(inlier_threshold * seed_fidelity_factor, seed_fidelity_min_m)
    if max_seed_err > fidelity_limit:
        log.warning(
            f"Wire {wire_id}: fit deviates from seed points "
            f"(max {max_seed_err:.2f}m > {fidelity_limit:.1f}m). "
            f"The fit likely converged to an adjacent wire."
        )
        return None

    # ---- Validation ----
    coverage = (span_end - span_start) / max(span_length, 1.0)

    if rmse > max_rmse:
        log.warning(f"Wire {wire_id}: RMSE {rmse:.3f}m > {max_rmse}m")
        return None
    if sag < min_sag or sag > max_sag:
        log.warning(f"Wire {wire_id}: sag {sag:.2f}m outside [{min_sag}, {max_sag}]")
        return None
    if coverage < min_span_coverage:
        log.warning(f"Wire {wire_id}: coverage {coverage:.1%} < {min_span_coverage:.0%}")
        return None

    log.info(
        f"Wire {wire_id}: RMSE={rmse:.3f}m, sag={sag:.2f}m, "
        f"inliers={best_count}, coverage={coverage:.0%}"
    )

    return CatenaryModel(
        wire_id=wire_id,
        span_id=span_id,
        a=float(a_fit),
        s0=float(s0_fit),
        z0=float(z0_fit),
        d_offset=d_offset,
        rmse=rmse,
        sag=abs(sag),
        span_start=span_start,
        span_end=span_end,
        n_inliers=int(best_count),
        poly_coeffs=[float(c) for c in coeffs],
        poly_s_mean=float(s_mean),
        poly_s_scale=float(s_scale),
        seed_points=[[float(s), float(z)] for s, z in zip(seed_s, seed_z)],
        d_start=float(d_start),
        d_end=float(d_end),
        status="accepted",
    )


def point_to_catenary_distance_batch(
    query_s: np.ndarray,
    query_z: np.ndarray,
    query_d: np.ndarray,
    catenaries: list[CatenaryModel],
) -> tuple[np.ndarray, np.ndarray]:
    """Compute minimum 3D distance from query points to nearest catenary.

    Returns
    -------
    min_dist : (N,) minimum distance to any catenary
    nearest_wire : (N,) wire_id of nearest catenary
    """
    n = len(query_s)
    min_dist = np.full(n, np.inf)
    nearest_wire = np.full(n, -1, dtype=np.int32)

    for cat in catenaries:
        # Clamp chainage to span
        s_clamped = np.clip(query_s, cat.span_start, cat.span_end)
        # Use parabola (stable) if available, else catenary
        if cat.poly_coeffs and any(c != 0 for c in cat.poly_coeffs):
            z_cat = cat.eval_z(s_clamped)
        else:
            z_cat = catenary_func(s_clamped, cat.a, cat.s0, cat.z0)

        # Wire lateral position (may vary along span for drifting wires)
        d_cat = cat.eval_d(s_clamped)

        # Distance computation with fall-in risk awareness:
        # - Vegetation BELOW the wire (grow-in): full Euclidean distance
        # - Vegetation ABOVE the wire (fall-in): horizontal distance only,
        #   because gravity means vertical separation offers no protection
        dz = query_z - z_cat
        dd = query_d - d_cat
        above_wire = dz > 0
        dist = np.sqrt(dd ** 2 + dz ** 2)
        dist[above_wire] = np.abs(dd[above_wire])

        # Only consider points within span chainage range (with small margin)
        margin = 5.0
        in_span = (query_s >= cat.span_start - margin) & (query_s <= cat.span_end + margin)
        dist[~in_span] = np.inf

        closer = dist < min_dist
        min_dist[closer] = dist[closer]
        nearest_wire[closer] = cat.wire_id

    return min_dist, nearest_wire
