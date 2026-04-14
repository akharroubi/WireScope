"""Automatic wire fitting: cross-section DBSCAN clustering + virtual seed generation.

Pipeline per span:
  1. Load wire points (class 5) covering the span
  2. Sample N cross-sections at evenly-spaced chainages (avoid pole zones)
  3. DBSCAN cluster each section in (d, z) space → find wire positions
  4. Track clusters across sections by (d, z) proximity → build wire traces
  5. For each traced wire: generate 3 virtual seeds at 25/50/75% of span
  6. Call existing fit_catenary_seeded() with virtual seeds
  7. Store accepted CatenaryModels (user can reject/re-fit manually later)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from scipy.optimize import linear_sum_assignment
from sklearn.cluster import DBSCAN

from wirescope.catenary import fit_catenary_seeded
from wirescope.config import AutoFitConfig, CatenaryConfig
from wirescope.corridor import CorridorSystem, project_to_corridor
from wirescope.cross_section import extract_cross_section
from wirescope.project import (
    CatenaryModel, PoleCandidate, Span, Tile, WireProject,
)
from wirescope.tile_manager import load_tile_points

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class WireTrace:
    """A single wire tracked across multiple cross-sections."""

    trace_id: int
    d_positions: list[float] = field(default_factory=list)
    z_positions: list[float] = field(default_factory=list)
    chainages: list[float] = field(default_factory=list)
    point_counts: list[int] = field(default_factory=list)
    d_median: float = 0.0
    z_median: float = 0.0
    continuity: float = 0.0


@dataclass
class AutoFitResult:
    """Result from auto-fitting one span."""

    span_id: str
    n_wires_found: int = 0
    n_wires_fitted: int = 0
    catenaries: list[CatenaryModel] = field(default_factory=list)
    traces: list[WireTrace] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Cross-section clustering
# ---------------------------------------------------------------------------

def cluster_cross_section(
    d: np.ndarray,
    z: np.ndarray,
    eps: float = 0.6,
    min_samples: int = 3,
) -> list[tuple[float, float, int]]:
    """DBSCAN cluster wire points in (d, z) space within one cross-section.

    Returns list of (d_center, z_center, point_count) per cluster,
    sorted by d_center (left to right).
    """
    if len(d) < min_samples:
        return []

    X = np.column_stack([d, z])
    labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(X)

    clusters = []
    for label in set(labels):
        if label == -1:
            continue  # noise
        mask = labels == label
        clusters.append((
            float(d[mask].mean()),
            float(z[mask].mean()),
            int(mask.sum()),
        ))

    clusters.sort(key=lambda c: c[0])
    return clusters


def sample_section_chainages(
    chainage_start: float,
    chainage_end: float,
    step_m: float = 20.0,
    margin_frac: float = 0.10,
    min_sections: int = 4,
) -> np.ndarray:
    """Generate evenly-spaced chainage positions using a fixed distance step.

    Skips the first/last margin_frac of the span where wires converge at poles.
    Uses a fixed step (default 20m) so density is consistent regardless of span length.
    For short spans, guarantees at least min_sections evenly spaced sections.
    """
    span_length = chainage_end - chainage_start
    inner_start = chainage_start + span_length * margin_frac
    inner_end = chainage_end - span_length * margin_frac
    inner_length = inner_end - inner_start

    if inner_length < 1.0:
        return np.array([(chainage_start + chainage_end) / 2])

    # Use fixed step, but ensure at least min_sections
    n_from_step = max(1, int(inner_length / step_m) + 1)
    n_sections = max(n_from_step, min_sections)

    return np.linspace(inner_start, inner_end, n_sections)


# ---------------------------------------------------------------------------
# Wire tracking across sections
# ---------------------------------------------------------------------------

def track_clusters_across_sections(
    section_clusters: list[list[tuple[float, float, int]]],
    section_chainages: np.ndarray,
    max_match_distance: float = 2.0,
    min_continuity: float = 0.4,
) -> list[WireTrace]:
    """Match clusters across sequential cross-sections to build wire traces.

    Uses optimal assignment (Hungarian algorithm) at each step to match
    clusters from section N to section N+1 by (d, z) distance.
    """
    n_sections = len(section_clusters)
    if n_sections == 0:
        return []

    # Initialize traces from first non-empty section
    traces: list[WireTrace] = []
    first_idx = -1
    for i, clusters in enumerate(section_clusters):
        if clusters:
            first_idx = i
            for j, (d, z, cnt) in enumerate(clusters):
                traces.append(WireTrace(
                    trace_id=j,
                    d_positions=[d],
                    z_positions=[z],
                    chainages=[float(section_chainages[i])],
                    point_counts=[cnt],
                ))
            break

    if first_idx < 0:
        return []

    # Track through remaining sections
    for i in range(first_idx + 1, n_sections):
        clusters = section_clusters[i]
        if not clusters:
            continue  # no wire points in this section — skip

        chainage = float(section_chainages[i])

        # Build cost matrix: traces × clusters
        n_traces = len(traces)
        n_clusters = len(clusters)
        cost = np.full((n_traces, n_clusters), np.inf)

        for t_idx, trace in enumerate(traces):
            last_d = trace.d_positions[-1]
            last_z = trace.z_positions[-1]
            for c_idx, (cd, cz, _) in enumerate(clusters):
                cost[t_idx, c_idx] = np.sqrt((last_d - cd) ** 2 + (last_z - cz) ** 2)

        # Optimal assignment (Hungarian)
        matched_traces: set[int] = set()
        matched_clusters: set[int] = set()

        if n_traces > 0 and n_clusters > 0:
            row_ind, col_ind = linear_sum_assignment(cost)
            for r, c in zip(row_ind, col_ind):
                if cost[r, c] <= max_match_distance:
                    cd, cz, cnt = clusters[c]
                    traces[r].d_positions.append(cd)
                    traces[r].z_positions.append(cz)
                    traces[r].chainages.append(chainage)
                    traces[r].point_counts.append(cnt)
                    matched_traces.add(r)
                    matched_clusters.add(c)

        # Unmatched clusters → new traces
        for c_idx, (cd, cz, cnt) in enumerate(clusters):
            if c_idx not in matched_clusters:
                traces.append(WireTrace(
                    trace_id=len(traces),
                    d_positions=[cd],
                    z_positions=[cz],
                    chainages=[chainage],
                    point_counts=[cnt],
                ))

    # Compute statistics and filter
    result = []
    for trace in traces:
        trace.continuity = len(trace.chainages) / max(n_sections, 1)
        trace.d_median = float(np.median(trace.d_positions))
        trace.z_median = float(np.median(trace.z_positions))

        total_pts = sum(trace.point_counts)
        if trace.continuity >= min_continuity and total_pts >= 5:
            result.append(trace)

    # Sort by lateral position (left to right)
    result.sort(key=lambda t: t.d_median)

    # Re-number trace IDs
    for i, trace in enumerate(result):
        trace.trace_id = i

    return result


# ---------------------------------------------------------------------------
# Virtual seed generation
# ---------------------------------------------------------------------------

def generate_virtual_seeds(
    trace: WireTrace,
    chainage_start: float,
    chainage_end: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert a WireTrace into 3 virtual seed points (s, z, d).

    Uses the trace's actual observed positions when possible.
    Falls back to interpolated 25/50/75% positions for long spans.
    Guarantees seeds have distinct chainage values (critical for fitting).
    """
    trace_s = np.array(trace.chainages)
    trace_z = np.array(trace.z_positions)
    sort_idx = np.argsort(trace_s)
    trace_s_sorted = trace_s[sort_idx]
    trace_z_sorted = trace_z[sort_idx]

    n_obs = len(trace_s_sorted)

    if n_obs >= 3:
        # Pick 3 well-spread observations: first, middle, last
        indices = [0, n_obs // 2, n_obs - 1]
        # Ensure distinct chainages
        if trace_s_sorted[indices[2]] - trace_s_sorted[indices[0]] < 1.0:
            # All observations at nearly the same chainage (very short span).
            # Spread seeds across the actual span instead.
            span_length = chainage_end - chainage_start
            if span_length > 3.0:
                seed_s = np.array([
                    chainage_start + 0.2 * span_length,
                    chainage_start + 0.5 * span_length,
                    chainage_start + 0.8 * span_length,
                ])
                seed_z = np.full(3, trace_z_sorted.mean())
            else:
                # Span too short for meaningful seeds
                seed_s = np.array([chainage_start, (chainage_start + chainage_end) / 2, chainage_end])
                seed_z = np.full(3, trace_z_sorted.mean())
        else:
            seed_s = trace_s_sorted[indices]
            seed_z = trace_z_sorted[indices]
    elif n_obs == 2:
        seed_s = np.array([trace_s_sorted[0], (trace_s_sorted[0] + trace_s_sorted[1]) / 2, trace_s_sorted[1]])
        seed_z = np.interp(seed_s, trace_s_sorted, trace_z_sorted)
    else:
        # Single observation: spread seeds across span at observed height
        span_length = chainage_end - chainage_start
        seed_s = np.array([
            chainage_start + 0.2 * span_length,
            chainage_start + 0.5 * span_length,
            chainage_start + 0.8 * span_length,
        ])
        seed_z = np.full(3, trace_z_sorted[0] if n_obs > 0 else 0.0)

    seed_d = np.full(3, trace.d_median)
    return seed_s, seed_z, seed_d


# ---------------------------------------------------------------------------
# Per-span auto-fitting
# ---------------------------------------------------------------------------

def auto_fit_span(
    span: Span,
    pole_start: PoleCandidate | None,
    pole_end: PoleCandidate | None,
    tiles: dict[str, Tile],
    corridor: CorridorSystem,
    catenary_config: CatenaryConfig,
    auto_config: AutoFitConfig,
    wire_class: int = 5,
    progress_callback: Callable[[float, str], None] | None = None,
    tile_cache: dict[str, dict] | None = None,
) -> AutoFitResult:
    """Automatically fit all wires in a single span.

    1. Load wire points covering the span
    2. Cluster cross-sections to discover individual wires
    3. Generate virtual seeds per wire
    4. Call fit_catenary_seeded() for each wire
    """
    result = AutoFitResult(span_id=span.span_id)

    def _progress(pct, msg):
        if progress_callback:
            progress_callback(pct, msg)

    # ---- Step 1: Load wire points ----
    _progress(5, f"{span.span_id}: loading wire points...")
    all_xyz, all_cls = [], []
    for tile in tiles.values():
        if tile.chainage_end < span.chainage_start - 10:
            continue
        if tile.chainage_start > span.chainage_end + 10:
            continue
        if tile_cache and tile.tile_id in tile_cache:
            data = tile_cache[tile.tile_id]
        else:
            data = load_tile_points(tile)
        all_xyz.append(data["xyz"])
        all_cls.append(data["classification"])

    if not all_xyz:
        log.warning(f"{span.span_id}: no tile data")
        return result

    xyz = np.vstack(all_xyz)
    cls = np.concatenate(all_cls)
    ch_s, cross_d, height_z = project_to_corridor(xyz, corridor)

    # Filter to wire class within span bounds
    wire_mask = (
        (cls == wire_class) &
        (ch_s >= span.chainage_start - 5) &
        (ch_s <= span.chainage_end + 5)
    )
    n_wire = wire_mask.sum()
    if n_wire < auto_config.min_wire_points:
        log.warning(f"{span.span_id}: only {n_wire} wire points")
        return result

    wire_s = ch_s[wire_mask]
    wire_z = height_z[wire_mask]
    wire_d = cross_d[wire_mask]
    log.info(f"{span.span_id}: {n_wire:,} wire points")

    # ---- Step 2: Sample cross-sections and cluster ----
    _progress(20, f"{span.span_id}: clustering cross-sections...")
    section_chainages = sample_section_chainages(
        span.chainage_start, span.chainage_end,
        step_m=auto_config.section_step_m,
        margin_frac=auto_config.margin_frac,
    )

    section_clusters = []
    for s_ch in section_chainages:
        section = extract_cross_section(
            ch_s[wire_mask], cross_d[wire_mask], height_z[wire_mask],
            cls[wire_mask], s_ch,
            half_width=auto_config.section_half_width_m,
        )
        if section["n_points"] < auto_config.dbscan_min_samples:
            section_clusters.append([])
            continue

        clusters = cluster_cross_section(
            section["d"], section["z"],
            eps=auto_config.dbscan_eps_m,
            min_samples=auto_config.dbscan_min_samples,
        )
        section_clusters.append(clusters)

    # ---- Step 3: Track wires across sections ----
    _progress(35, f"{span.span_id}: tracking wires...")
    traces = track_clusters_across_sections(
        section_clusters, section_chainages,
        max_match_distance=auto_config.max_match_distance_m,
        min_continuity=auto_config.min_continuity,
    )

    # Guard against noise
    if len(traces) > auto_config.max_wires_per_span:
        traces.sort(key=lambda t: t.continuity, reverse=True)
        traces = traces[:auto_config.max_wires_per_span]
        log.warning(f"{span.span_id}: capped to {auto_config.max_wires_per_span} wires")

    result.n_wires_found = len(traces)
    result.traces = traces
    log.info(f"{span.span_id}: {len(traces)} wire(s) discovered")

    if not traces:
        result.failures.append("No wire traces found in cross-sections")
        return result

    # ---- Step 4: Fit each wire ----
    for wire_idx, trace in enumerate(traces):
        pct = 40 + 55 * (wire_idx / max(len(traces), 1))
        _progress(pct, f"{span.span_id}: fitting wire {wire_idx + 1}/{len(traces)}...")

        seed_s, seed_z, seed_d = generate_virtual_seeds(
            trace, span.chainage_start, span.chainage_end,
        )

        log.info(
            f"{span.span_id} wire {wire_idx}: d={trace.d_median:.1f}m, "
            f"z={trace.z_median:.1f}m, continuity={trace.continuity:.0%}, "
            f"seeds at ch=[{seed_s[0]:.0f}, {seed_s[1]:.0f}, {seed_s[2]:.0f}]"
        )

        cat = fit_catenary_seeded(
            wire_s, wire_z, wire_d,
            seed_s, seed_z,
            seed_d=seed_d,
            wire_id=wire_idx,
            span_id=span.span_id,
            ransac_iterations=catenary_config.ransac_iterations,
            inlier_threshold=catenary_config.inlier_threshold_m,
            attract_radius=catenary_config.attract_radius_m,
            min_inliers=catenary_config.min_inliers,
            max_sag=catenary_config.max_sag_m,
            min_sag=catenary_config.min_sag_m,
            max_rmse=catenary_config.max_rmse_m,
            min_span_coverage=catenary_config.min_span_coverage,
            seed_fidelity_factor=catenary_config.seed_fidelity_factor,
            seed_fidelity_min_m=catenary_config.seed_fidelity_min_m,
        )

        if cat is not None:
            result.catenaries.append(cat)
            result.n_wires_fitted += 1
            log.info(
                f"{span.span_id} wire {wire_idx}: fitted OK "
                f"(RMSE={cat.rmse:.3f}m, sag={cat.sag:.2f}m)"
            )
        else:
            reason = f"Wire {wire_idx} (d={trace.d_median:.1f}m): fitting failed"
            result.failures.append(reason)
            log.warning(f"{span.span_id}: {reason}")

    _progress(100, f"{span.span_id}: {result.n_wires_fitted}/{result.n_wires_found} wires fitted")
    return result


# ---------------------------------------------------------------------------
# Batch auto-fitting
# ---------------------------------------------------------------------------

def auto_fit_all_spans(
    project: WireProject,
    corridor: CorridorSystem,
    progress_callback: Callable[[float, str], None] | None = None,
) -> dict[str, AutoFitResult]:
    """Auto-fit catenaries for all spans that lack validated wires.

    Returns dict of span_id → AutoFitResult.
    """
    unfitted = [
        sid for sid in sorted(project.spans.keys())
        if not project.span_catenaries(sid)
    ]

    if not unfitted:
        log.info("All spans already have fitted wires")
        return {}

    log.info(f"Auto-fitting {len(unfitted)} span(s)...")
    cat_config = project.config.catenary
    auto_config = project.config.auto_fit
    wire_class = project.config.pole.wire_class
    results: dict[str, AutoFitResult] = {}

    # Pre-load tiles once to avoid re-reading for every span
    tile_cache: dict[str, dict] = {}

    for i, sid in enumerate(unfitted):
        span = project.spans[sid]
        pole_start = project.poles.get(span.pole_start_id)
        pole_end = project.poles.get(span.pole_end_id)

        overall_pct = (i / len(unfitted)) * 100
        if progress_callback:
            progress_callback(overall_pct, f"Span {i + 1}/{len(unfitted)}: {sid}")

        # Cache tiles needed for this span
        for tile in project.tiles.values():
            if tile.tile_id not in tile_cache:
                if tile.chainage_end >= span.chainage_start - 10 and \
                   tile.chainage_start <= span.chainage_end + 10:
                    tile_cache[tile.tile_id] = load_tile_points(tile)

        result = auto_fit_span(
            span, pole_start, pole_end,
            project.tiles, corridor,
            cat_config, auto_config,
            wire_class=wire_class,
            tile_cache=tile_cache,
        )

        # Collect results (don't write to project from worker thread)
        results[sid] = result

    total_fitted = sum(r.n_wires_fitted for r in results.values())
    total_found = sum(r.n_wires_found for r in results.values())
    log.info(f"Auto-fit complete: {total_fitted}/{total_found} wires across {len(unfitted)} spans")

    if progress_callback:
        progress_callback(100, f"Done: {total_fitted} wires fitted")

    return results
