"""Tile management: retile corridor LAZ files into chainage-aligned tiles."""

from __future__ import annotations

import logging
from pathlib import Path

import laspy
import numpy as np

from wirescope.project import Tile

log = logging.getLogger(__name__)


def retile_corridor(
    laz_paths: list[str | Path],
    chainage_fn,
    corridor_bounds_fn,
    tile_length: float,
    overlap: float,
    output_dir: str | Path,
    chunk_size: int = 2_000_000,
    progress_callback=None,
    corridor=None,
    buffer_distance: float = 30.0,
) -> dict[str, Tile]:
    """Stream LAZ/COPC files and split into chainage-aligned tiles.

    Reads in chunks to handle arbitrarily large files. Applies a fast
    bounding-box pre-filter before the expensive KDTree corridor query.

    Parameters
    ----------
    corridor : CorridorSystem, optional
        If provided, used directly for a single-pass KDTree query
        (faster than calling chainage_fn + corridor_bounds_fn separately).
    buffer_distance : corridor half-width in metres.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    def _progress(pct, msg):
        if progress_callback:
            progress_callback(pct, msg)

    # Pre-compute corridor bounding box for fast rectangular pre-filter
    bbox = None
    if corridor is not None:
        cx = corridor.centerline_xy
        bbox_xmin = cx[:, 0].min() - buffer_distance - 10
        bbox_xmax = cx[:, 0].max() + buffer_distance + 10
        bbox_ymin = cx[:, 1].min() - buffer_distance - 10
        bbox_ymax = cx[:, 1].max() + buffer_distance + 10
        bbox = (bbox_xmin, bbox_xmax, bbox_ymin, bbox_ymax)
        log.info(f"Corridor bbox: X[{bbox_xmin:.0f}, {bbox_xmax:.0f}] "
                 f"Y[{bbox_ymin:.0f}, {bbox_ymax:.0f}]")

    tile_writers: dict[str, dict] = {}
    header = None
    n_total_read = 0
    n_total_corridor = 0
    n_bbox_skipped = 0

    for file_idx, laz_path in enumerate(laz_paths):
        laz_path = Path(laz_path)
        _progress(2, f"Opening {laz_path.name}...")
        log.info(f"Reading {laz_path.name}")

        with laspy.open(str(laz_path)) as reader:
            if header is None:
                header = reader.header

            total_in_file = reader.header.point_count
            n_file_read = 0

            for chunk in reader.chunk_iterator(chunk_size):
                n_pts = len(chunk)
                n_total_read += n_pts
                n_file_read += n_pts

                x = np.asarray(chunk.x)
                y = np.asarray(chunk.y)
                z = np.asarray(chunk.z)

                # FAST: bounding box pre-filter (no KDTree, just comparisons)
                if bbox is not None:
                    bb_mask = (
                        (x >= bbox[0]) & (x <= bbox[1]) &
                        (y >= bbox[2]) & (y <= bbox[3])
                    )
                    n_in_bb = bb_mask.sum()
                    if n_in_bb == 0:
                        n_bbox_skipped += n_pts
                        file_pct = n_file_read / max(total_in_file, 1)
                        if n_file_read % (chunk_size * 5) < chunk_size:
                            _progress(
                                5 + 55 * file_pct,
                                f"{n_total_read:,} read, {n_total_corridor:,} corridor, "
                                f"{n_bbox_skipped:,} skipped (outside bbox)"
                            )
                        continue
                    # Subset to bbox candidates only
                    chunk_sub = chunk[bb_mask]
                    x = x[bb_mask]
                    y = y[bb_mask]
                    z = z[bb_mask]
                else:
                    chunk_sub = chunk

                xyz = np.column_stack([x, y, z])

                # Corridor clip (KDTree query, but only on bbox-filtered points)
                if corridor is not None:
                    # Single KDTree query: get distances AND nearest indices
                    dists, nearest_idx = corridor.tree_2d.query(xyz[:, :2])
                    mask = dists <= buffer_distance
                else:
                    mask = corridor_bounds_fn(xyz)

                n_in = mask.sum()
                if n_in == 0:
                    file_pct = n_file_read / max(total_in_file, 1)
                    if n_file_read % (chunk_size * 5) < chunk_size:
                        _progress(5 + 55 * file_pct,
                                  f"{n_total_read:,} read, {n_total_corridor:,} corridor")
                    continue

                n_total_corridor += n_in
                corridor_chunk = chunk_sub[mask]
                xyz_in = xyz[mask]

                # Compute chainage (reuse KDTree result if available)
                if corridor is not None:
                    # Reuse nearest_idx from the same query (no second KDTree lookup)
                    idx_in = nearest_idx[mask]
                    offset = xyz_in[:, :2] - corridor.centerline_xy[idx_in]
                    along = np.sum(offset * corridor.tangent_xy[idx_in], axis=1)
                    chainage = corridor.chainage[idx_in] + along
                    chainage = np.clip(chainage, 0, corridor.total_length)
                else:
                    chainage = chainage_fn(xyz_in)

                # Bin into tiles
                tile_indices = np.floor(chainage / tile_length).astype(np.int64)
                unique_tiles = np.unique(tile_indices)

                for ti in unique_tiles:
                    ch_start = ti * tile_length - overlap
                    ch_end = (ti + 1) * tile_length + overlap
                    tile_id = f"T_{ti:05d}"

                    pt_mask = (chainage >= ch_start) & (chainage < ch_end)
                    if pt_mask.sum() == 0:
                        continue

                    if tile_id not in tile_writers:
                        tile_writers[tile_id] = {"points": [], "ti": ti}
                    tile_writers[tile_id]["points"].append(corridor_chunk[pt_mask])

                file_pct = n_file_read / max(total_in_file, 1)
                _progress(
                    5 + 55 * file_pct,
                    f"{n_total_read:,} read, {n_total_corridor:,} in corridor"
                )

        log.info(f"  {laz_path.name}: {n_file_read:,} read, "
                 f"{n_total_corridor:,} corridor, {n_bbox_skipped:,} bbox-skipped")

    if not tile_writers or header is None:
        log.warning("No LAZ files produced any corridor points")
        return {}

    # Build a clean LAS header (strips COPC VLRs that laspy can't write)
    write_header = laspy.LasHeader(
        version=header.version,
        point_format=header.point_format,
    )
    write_header.offsets = header.offsets
    write_header.scales = header.scales
    write_header.vlrs = [
        v for v in header.vlrs
        if not (hasattr(v, 'record_data_bytes') and 'copc' in type(v).__module__.lower())
    ]

    # Write tiles
    _progress(62, f"Writing {len(tile_writers)} tiles...")
    tiles = {}

    for i, (tile_id, data) in enumerate(sorted(tile_writers.items())):
        chunk_list = data["points"]
        all_x = np.concatenate([np.asarray(c.x) for c in chunk_list])
        all_y = np.concatenate([np.asarray(c.y) for c in chunk_list])
        n_pts = len(all_x)
        if n_pts == 0:
            continue

        xs_min, xs_max = float(all_x.min()), float(all_x.max())
        ys_min, ys_max = float(all_y.min()), float(all_y.max())

        from laspy import PackedPointRecord
        all_bytes = np.concatenate([c.array for c in chunk_list])
        all_points = PackedPointRecord.from_buffer(all_bytes, header.point_format)

        tile_las = laspy.LasData(write_header)
        tile_las.points = all_points

        out_path = output_dir / f"{tile_id}.laz"
        tile_las.write(str(out_path))

        ti = data["ti"]
        ch_start = ti * tile_length
        ch_end = (ti + 1) * tile_length

        tiles[tile_id] = Tile(
            tile_id=tile_id,
            chainage_start=ch_start,
            chainage_end=ch_end,
            xmin=xs_min,
            ymin=ys_min,
            xmax=xs_max,
            ymax=ys_max,
            laz_path=str(out_path),
            n_points=int(n_pts),
            state="raw",
        )

        data["points"].clear()
        pct = 62 + 38 * (i + 1) / len(tile_writers)
        _progress(pct, f"Wrote {tile_id}: {n_pts:,} points")

    del tile_writers
    log.info(f"Created {len(tiles)} tiles in {output_dir}")
    _progress(100, f"Done: {len(tiles)} tiles")
    return tiles


def load_tile_points(tile: Tile) -> dict:
    """Load all points from a tile LAZ file.

    Returns dict with keys: xyz, classification, intensity, return_number, etc.
    Raises FileNotFoundError or laspy.LaspyException on read failure.
    """
    tile_path = Path(tile.laz_path)
    if not tile_path.exists():
        raise FileNotFoundError(f"Tile file not found: {tile.laz_path}")
    # Security: reject paths outside expected locations
    if ".." in tile_path.parts:
        raise ValueError(f"Invalid tile path (traversal): {tile.laz_path}")
    las = laspy.read(str(tile_path))
    result = {
        "xyz": np.column_stack([las.x, las.y, las.z]),
        "classification": np.array(las.classification),
    }
    if hasattr(las, "intensity"):
        result["intensity"] = np.array(las.intensity)
    if hasattr(las, "return_number"):
        result["return_number"] = np.array(las.return_number)
    if hasattr(las, "number_of_returns"):
        result["number_of_returns"] = np.array(las.number_of_returns)
    return result
