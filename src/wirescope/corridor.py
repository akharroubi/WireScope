"""Corridor geometry: centerline loading, chainage coordinate system, HAG."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
from scipy.ndimage import median_filter
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge

log = logging.getLogger(__name__)


@dataclass
class CorridorSystem:
    """Chainage-based coordinate system built from a corridor centerline."""

    centerline_xy: np.ndarray   # (M, 2) densified vertices
    chainage: np.ndarray        # (M,) cumulative distance
    tangent_xy: np.ndarray      # (M, 2) unit tangent vectors
    normal_xy: np.ndarray       # (M, 2) perpendicular normals
    tree_2d: cKDTree            # spatial index on centerline vertices
    total_length: float


def load_centerline(
    gpkg_path: str | Path,
    densify_step: float = 0.5,
    preordered_segments: list | None = None,
) -> CorridorSystem:
    """Load corridor centerline from GeoPackage and build chainage system.

    Supports LineString, MultiLineString, and Polygon geometries.
    If preordered_segments is provided (from user dialog), uses those directly.
    Otherwise merges geometries from the file automatically.
    """
    if preordered_segments is not None and len(preordered_segments) > 0:
        # User already selected and ordered segments via the dialog
        all_coords = []
        for seg in preordered_segments:
            all_coords.extend(seg.coords)
        merged = LineString(all_coords)
        log.info(
            f"Using {len(preordered_segments)} user-ordered segments, "
            f"total {merged.length:.1f}m"
        )
    else:
        gdf = gpd.read_file(str(gpkg_path))
        log.info(f"Loaded {len(gdf)} geometries from {Path(gpkg_path).name}")

        lines = []
        for geom in gdf.geometry:
            if geom is None:
                continue
            if geom.geom_type == "LineString":
                lines.append(geom)
            elif geom.geom_type == "MultiLineString":
                lines.extend(geom.geoms)
            elif geom.geom_type == "Polygon":
                lines.append(LineString(geom.exterior.coords))

        if not lines:
            raise ValueError("No line geometries found in the GeoPackage.")

        merged = linemerge(MultiLineString(lines)) if len(lines) > 1 else lines[0]
        if merged.geom_type == "MultiLineString":
            # Concatenate in file order, flipping segments to match direction
            segments = list(merged.geoms)
            log.warning(
                f"Centerline has {len(segments)} disjoint segments. "
                f"Connecting in file order. Use the segment dialog for manual control."
            )
            ordered = [segments[0]]
            for seg in segments[1:]:
                last_end = np.array(ordered[-1].coords[-1][:2])
                d_start = np.linalg.norm(last_end - np.array(seg.coords[0][:2]))
                d_end = np.linalg.norm(last_end - np.array(seg.coords[-1][:2]))
                if d_end < d_start:
                    seg = LineString(seg.coords[::-1])
                ordered.append(seg)
            all_coords = []
            for seg in ordered:
                all_coords.extend(seg.coords)
            merged = LineString(all_coords)
        log.info(f"Centerline length: {merged.length:.1f} m")

    # Densify: add vertices at regular intervals
    distances = np.arange(0, merged.length, densify_step)
    distances = np.append(distances, merged.length)
    points = [merged.interpolate(d) for d in distances]
    xy = np.array([[p.x, p.y] for p in points])

    # Cumulative chainage
    diffs = np.linalg.norm(np.diff(xy, axis=0), axis=1)
    chainage = np.concatenate([[0.0], np.cumsum(diffs)])

    # Tangent and normal vectors (smoothed finite differences)
    tangent = np.zeros_like(xy)
    tangent[1:-1] = xy[2:] - xy[:-2]
    tangent[0] = xy[1] - xy[0]
    tangent[-1] = xy[-1] - xy[-2]
    norms = np.linalg.norm(tangent, axis=1, keepdims=True)
    norms = np.maximum(norms, 1e-10)
    tangent = tangent / norms

    # Normal: rotate tangent 90 degrees (right-hand rule)
    normal = np.column_stack([-tangent[:, 1], tangent[:, 0]])

    tree_2d = cKDTree(xy)

    return CorridorSystem(
        centerline_xy=xy,
        chainage=chainage,
        tangent_xy=tangent,
        normal_xy=normal,
        tree_2d=tree_2d,
        total_length=chainage[-1],
    )


def project_to_corridor(
    xyz: np.ndarray, corridor: CorridorSystem
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Project 3D points to corridor coordinates (chainage, cross_track, height).

    Parameters
    ----------
    xyz : (N, 3) point coordinates
    corridor : CorridorSystem from load_centerline

    Returns
    -------
    chainage_s : (N,) distance along corridor
    cross_d : (N,) signed perpendicular distance from centerline
    height_z : (N,) absolute Z height
    """
    xy = xyz[:, :2]
    _, nearest_idx = corridor.tree_2d.query(xy)

    # Offset from nearest centerline vertex
    offset = xy - corridor.centerline_xy[nearest_idx]

    # Along-track component (dot with tangent)
    along = np.sum(offset * corridor.tangent_xy[nearest_idx], axis=1)

    # Cross-track component (dot with normal)
    cross_d = np.sum(offset * corridor.normal_xy[nearest_idx], axis=1)

    # Chainage = base chainage + along-track offset, clipped to valid range
    chainage_s = corridor.chainage[nearest_idx] + along
    chainage_s = np.clip(chainage_s, 0, corridor.total_length)

    height_z = xyz[:, 2]
    return chainage_s, cross_d, height_z


def corridor_mask(
    xyz: np.ndarray, corridor: CorridorSystem, buffer_distance: float
) -> np.ndarray:
    """Return boolean mask of points within buffer_distance of centerline."""
    dists, _ = corridor.tree_2d.query(xyz[:, :2])
    return dists <= buffer_distance


def corridor_to_world(
    chainage_s: np.ndarray,
    cross_d: np.ndarray,
    height_z: np.ndarray,
    corridor: CorridorSystem,
) -> np.ndarray:
    """Convert corridor coordinates back to world XYZ.

    Inverse of project_to_corridor (approximate for curved corridors).
    """
    # Find nearest chainage vertex
    ch_idx = np.searchsorted(corridor.chainage, chainage_s).clip(
        0, len(corridor.chainage) - 1
    )

    base_xy = corridor.centerline_xy[ch_idx]
    tangent = corridor.tangent_xy[ch_idx]
    normal = corridor.normal_xy[ch_idx]

    # Along-track offset from base vertex
    along_offset = chainage_s - corridor.chainage[ch_idx]

    xy = base_xy + tangent * along_offset[:, None] + normal * cross_d[:, None]
    return np.column_stack([xy[:, 0], xy[:, 1], height_z])


def compute_hag(
    xyz: np.ndarray, classification: np.ndarray, grid_size: float = 1.0,
    ground_class: int = 1,
) -> np.ndarray:
    """Compute Height Above Ground from classified ground points.

    Uses a grid-based DTM built from ground-classified points.
    Returns HAG for every point (0 for ground points themselves).
    """
    ground_mask = classification == ground_class
    n_ground = ground_mask.sum()

    if n_ground < 10:
        log.warning(f"Only {n_ground} ground points found. Using z_min as ground.")
        return xyz[:, 2] - xyz[:, 2].min()

    ground_xyz = xyz[ground_mask]

    # Build grid DTM
    xmin, ymin = xyz[:, 0].min(), xyz[:, 1].min()
    xmax, ymax = xyz[:, 0].max(), xyz[:, 1].max()
    nx = max(1, int(np.ceil((xmax - xmin) / grid_size)))
    ny = max(1, int(np.ceil((ymax - ymin) / grid_size)))

    dtm = np.full((ny, nx), np.inf)
    gi = ((ground_xyz[:, 0] - xmin) / grid_size).astype(int).clip(0, nx - 1)
    gj = ((ground_xyz[:, 1] - ymin) / grid_size).astype(int).clip(0, ny - 1)

    # Vectorized minimum Z per cell
    flat_idx = gj * nx + gi
    np.minimum.at(dtm.ravel(), flat_idx, ground_xyz[:, 2])
    dtm[dtm == np.inf] = np.nan

    # Smooth and fill gaps
    valid = ~np.isnan(dtm)
    if valid.sum() > 0:
        # Median filter to remove pits
        dtm_filled = dtm.copy()
        dtm_filled[~valid] = np.nanmedian(dtm)
        dtm_smooth = median_filter(dtm_filled, size=3)
        dtm_smooth[valid] = np.minimum(dtm_smooth[valid], dtm[valid] + 0.5)

        # Fill remaining NaNs with nearest neighbor
        if np.isnan(dtm_smooth).any():
            valid_s = ~np.isnan(dtm_smooth)
            if valid_s.sum() > 0:
                yy, xx = np.mgrid[0:ny, 0:nx]
                tree = cKDTree(np.column_stack([xx[valid_s], yy[valid_s]]))
                _, nn_idx = tree.query(np.column_stack([xx[~valid_s], yy[~valid_s]]))
                dtm_smooth[~valid_s] = dtm_smooth[valid_s].ravel()[nn_idx]
        dtm = dtm_smooth

    # Lookup HAG for all points
    pi = ((xyz[:, 0] - xmin) / grid_size).astype(int).clip(0, nx - 1)
    pj = ((xyz[:, 1] - ymin) / grid_size).astype(int).clip(0, ny - 1)
    ground_z = dtm[pj, pi]
    hag = xyz[:, 2] - ground_z
    hag = np.maximum(hag, 0.0)
    return hag
