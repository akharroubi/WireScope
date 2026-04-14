"""Export deliverables: classified LAZ, catenary GeoPackage, risk zones, reports."""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime
from pathlib import Path

import laspy
import numpy as np

from wirescope.project import WireProject, CatenaryModel

log = logging.getLogger(__name__)


def export_catenary_gpkg(
    project: WireProject,
    corridor,
    output_path: str | Path,
) -> None:
    """Export validated catenary curves as 3D LineStringZ in GeoPackage."""
    import geopandas as gpd
    from shapely.geometry import LineString
    from wirescope.corridor import corridor_to_world

    records = []
    for span_id, cats in project.catenaries.items():
        span = project.spans.get(span_id)
        for cat in cats:
            if cat.status != "accepted":
                continue
            # Sample catenary at 1m intervals
            s_vals = np.arange(cat.span_start, cat.span_end, 1.0)
            if len(s_vals) < 2:
                continue
            z_vals = cat.eval_z(s_vals)
            d_vals = np.full_like(s_vals, cat.d_offset)
            xyz = corridor_to_world(s_vals, d_vals, z_vals, corridor)

            geom = LineString(xyz.tolist())
            records.append({
                "geometry": geom,
                "wire_id": cat.wire_id,
                "span_id": cat.span_id,
                "sag_m": round(cat.sag, 3),
                "rmse_m": round(cat.rmse, 4),
                "span_length_m": round(cat.span_end - cat.span_start, 1),
                "n_inliers": cat.n_inliers,
                "catenary_a": round(cat.a, 2),
                "d_offset_m": round(cat.d_offset, 2),
            })

    if records:
        gdf = gpd.GeoDataFrame(records)
        gdf.to_file(str(output_path), driver="GPKG")
        log.info(f"Exported {len(records)} catenary curves to {output_path}")
    else:
        log.warning("No validated catenaries to export")


def export_summary_json(project: WireProject, output_path: str | Path) -> None:
    """Export a JSON summary report."""
    n_tiles = len(project.tiles)
    n_poles = len([p for p in project.poles.values() if p.status != "rejected"])
    n_spans = len(project.spans)

    n_wires = 0
    wire_details = []
    for span_id, cats in project.catenaries.items():
        for cat in cats:
            if cat.status == "accepted":
                n_wires += 1
                wire_details.append({
                    "wire_id": cat.wire_id,
                    "span_id": cat.span_id,
                    "rmse_m": round(cat.rmse, 4),
                    "sag_m": round(cat.sag, 3),
                    "span_length_m": round(cat.span_end - cat.span_start, 1),
                    "n_inliers": cat.n_inliers,
                })

    encroachment_summary = {}
    total_critical = 0
    total_warning = 0
    global_min_clearance = 999.0
    for sid, stats in project.encroachment.items():
        total_critical += stats.n_critical
        total_warning += stats.n_warning
        global_min_clearance = min(global_min_clearance, stats.min_clearance)
        encroachment_summary[sid] = {
            "n_critical": stats.n_critical,
            "n_warning": stats.n_warning,
            "n_safe": stats.n_safe,
            "min_clearance_m": round(stats.min_clearance, 3),
        }

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "project_dir": str(project.project_dir),
        "n_tiles": n_tiles,
        "n_poles": n_poles,
        "n_spans": n_spans,
        "n_wires_validated": n_wires,
        "encroachment": {
            "total_critical": total_critical,
            "total_warning": total_warning,
            "min_clearance_m": round(global_min_clearance, 3) if global_min_clearance < 999 else None,
        },
        "per_span_encroachment": encroachment_summary,
        "wires": wire_details,
    }

    with open(output_path, "w") as f:
        json.dump(report, f, indent=2)
    log.info(f"Summary exported to {output_path}")


def export_per_span_csv(project: WireProject, output_path: str | Path) -> None:
    """Export per-span statistics as CSV."""
    rows = []
    for sid, span in sorted(project.spans.items()):
        cats = project.span_catenaries(sid)
        stats = project.encroachment.get(sid)
        rows.append({
            "span_id": sid,
            "length_m": round(span.length, 1),
            "n_wires": len(cats),
            "mean_sag_m": round(np.mean([c.sag for c in cats]), 2) if cats else "",
            "mean_rmse_m": round(np.mean([c.rmse for c in cats]), 4) if cats else "",
            "n_critical": stats.n_critical if stats else "",
            "n_warning": stats.n_warning if stats else "",
            "min_clearance_m": round(stats.min_clearance, 3) if stats else "",
        })

    if rows:
        with open(output_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        log.info(f"Per-span CSV exported to {output_path}")


def export_classified_laz(
    project: WireProject,
    corridor,
    output_dir: str | Path,
) -> list[str]:
    """Export classified LAZ files with extra dimensions: wire_id, risk_level, clearance_m, hag.

    Re-reads each tile, computes corridor projection + encroachment distances,
    and writes enriched LAZ files to output_dir.
    """
    from wirescope.catenary import point_to_catenary_distance_batch
    from wirescope.corridor import project_to_corridor, compute_hag
    from wirescope.tile_manager import load_tile_points

    output_dir = Path(output_dir)
    output_dir.mkdir(exist_ok=True)
    exported = []
    n_tiles = len(project.tiles)

    for ti, (tile_id, tile) in enumerate(sorted(project.tiles.items())):
        log.info(f"Classified LAZ {ti+1}/{n_tiles}: {tile_id} ({tile.n_points:,} pts)...")
        data = load_tile_points(tile)
        xyz = data["xyz"]
        cls = data["classification"]

        # Corridor projection
        ch_s, cross_d, height_z = project_to_corridor(xyz, corridor)
        hag = compute_hag(xyz, cls, ground_class=project.config.encroachment.ground_class)

        # Find all accepted catenaries that overlap this tile's chainage range
        tile_cats = []
        for span_id, cats in project.catenaries.items():
            for cat in cats:
                if cat.status == "accepted" and \
                   cat.span_end >= tile.chainage_start - 10 and \
                   cat.span_start <= tile.chainage_end + 10:
                    tile_cats.append(cat)

        # Compute distances to wires
        n = len(xyz)
        wire_id = np.full(n, -1, dtype=np.int16)
        risk_level = np.zeros(n, dtype=np.uint8)
        clearance = np.full(n, 999.0, dtype=np.float32)

        if tile_cats:
            min_dist, nearest = point_to_catenary_distance_batch(ch_s, height_z, cross_d, tile_cats)
            wire_id[:] = nearest
            clearance[:] = np.clip(min_dist, 0, 999.0).astype(np.float32)

            # Risk classification for vegetation points
            veg_mask = (
                (cls != project.config.encroachment.ground_class) &
                (cls != project.config.pole.wire_class) &
                (cls != project.config.pole.pole_class) &
                (hag >= project.config.encroachment.min_veg_hag_m)
            )
            risk_level[veg_mask & (min_dist < project.config.encroachment.warning_distance_m)] = 1
            risk_level[veg_mask & (min_dist < project.config.encroachment.critical_distance_m)] = 2

        # Read original LAS and add extra dimensions
        las = laspy.read(tile.laz_path)

        # Strip COPC VLRs that laspy can't write back
        las.vlrs = [
            v for v in las.vlrs
            if not (hasattr(v, 'record_data_bytes') and 'copc' in type(v).__module__.lower())
        ]

        for dim_name, dtype, values in [
            ("wire_id", "int16", wire_id),
            ("risk_level", "uint8", risk_level),
            ("clearance_m", "float32", clearance),
            ("hag", "float32", hag.astype(np.float32)),
        ]:
            if dim_name not in las.point_format.dimension_names:
                las.add_extra_dim(laspy.ExtraBytesParams(name=dim_name, type=getattr(np, dtype)))
            setattr(las, dim_name, values)

        safe_id = tile_id.replace("/", "_").replace("\\", "_").replace("..", "_")
        out_path = output_dir / f"{safe_id}_classified.laz"
        las.write(str(out_path))
        exported.append(str(out_path))
        log.info(f"Exported classified LAZ: {out_path.name} ({n:,} points)")

    return exported


def export_risk_zones_gpkg(
    project: WireProject,
    corridor,
    output_dir: str | Path,
    cluster_radius_m: float = 5.0,
    buffer_m: float = 2.0,
    min_cluster_points: int = 5,
    precomputed_risk: dict | None = None,
) -> str | None:
    """Export threat polygons as a GeoPackage.

    If precomputed_risk is provided (from encroachment step), uses it directly
    instead of recomputing distances. This is much faster.

    precomputed_risk: dict of span_id -> (risk_xyz, risk_levels)
    """
    import geopandas as gpd
    from shapely.geometry import MultiPoint
    from sklearn.cluster import DBSCAN

    output_dir = Path(output_dir)
    records = []

    # If no precomputed data, compute from scratch (slow path)
    if not precomputed_risk:
        from wirescope.catenary import point_to_catenary_distance_batch
        from wirescope.corridor import project_to_corridor, compute_hag
        from wirescope.tile_manager import load_tile_points
        cfg = project.config.encroachment
        precomputed_risk = {}

        for span_id in sorted(project.spans.keys()):
            cats = project.span_catenaries(span_id)
            if not cats:
                continue
            span = project.spans[span_id]
            span_xyz, span_cls = [], []
            for tile in project.tiles.values():
                if tile.chainage_end < span.chainage_start - 10:
                    continue
                if tile.chainage_start > span.chainage_end + 10:
                    continue
                data = load_tile_points(tile)
                span_xyz.append(data["xyz"])
                span_cls.append(data["classification"])
            if not span_xyz:
                continue
            xyz = np.vstack(span_xyz)
            cls = np.concatenate(span_cls)
            ch_s, cross_d, height_z = project_to_corridor(xyz, corridor)
            hag = compute_hag(xyz, cls, ground_class=cfg.ground_class)
            veg_mask = (
                (cls != cfg.ground_class) &
                (cls != project.config.pole.wire_class) &
                (cls != project.config.pole.pole_class) &
                (hag >= cfg.min_veg_hag_m)
            )
            veg_idx = np.where(veg_mask)[0]
            if len(veg_idx) == 0:
                continue
            min_dist, nearest = point_to_catenary_distance_batch(
                ch_s[veg_idx], height_z[veg_idx], cross_d[veg_idx], cats
            )
            risk = np.zeros(len(veg_idx), dtype=np.int32)
            risk[min_dist < cfg.warning_distance_m] = 1
            risk[min_dist < cfg.critical_distance_m] = 2
            at_risk = risk > 0
            if at_risk.sum() > 0:
                precomputed_risk[span_id] = (xyz[veg_idx[at_risk]], risk[at_risk])
            log.info(f"  {span_id}: computed {at_risk.sum():,} risk points")

    # Now cluster the precomputed risk points (fast)
    for span_id, (risk_xyz_3d, risk_levels) in sorted(precomputed_risk.items()):
        if len(risk_levels) < min_cluster_points:
            continue

        risk_xy = risk_xyz_3d[:, :2]

        # Cap for DBSCAN memory
        max_pts = 50_000
        if len(risk_xy) > max_pts:
            step = len(risk_xy) // max_pts
            risk_xy = risk_xy[::step]
            risk_levels = risk_levels[::step]
            risk_xyz_3d = risk_xyz_3d[::step]

        labels = DBSCAN(eps=cluster_radius_m, min_samples=min_cluster_points).fit_predict(risk_xy)
        log.info(f"  {span_id}: {len(set(labels) - {-1})} threat zones from {len(risk_xy):,} points")

        for label in set(labels):
            if label == -1:
                continue
            cmask = labels == label
            n_pts = cmask.sum()

            cluster_xy = risk_xy[cmask]
            cluster_levels = risk_levels[cmask]

            points = MultiPoint(cluster_xy.tolist())
            if n_pts >= 3:
                hull = points.convex_hull.buffer(buffer_m)
            else:
                hull = points.buffer(buffer_m)
            hull = hull.simplify(0.5)

            max_risk = int(cluster_levels.max())
            records.append({
                "geometry": hull,
                "span_id": span_id,
                "risk_level": max_risk,
                "risk_label": "critical" if max_risk == 2 else "warning",
                "n_points": int(n_pts),
                "n_critical": int((cluster_levels == 2).sum()),
                "n_warning": int((cluster_levels == 1).sum()),
                "area_m2": round(hull.area, 1),
            })

    if records:
        gdf = gpd.GeoDataFrame(records)
        out_path = output_dir / "threat_zones.gpkg"
        gdf.to_file(str(out_path), driver="GPKG")
        log.info(
            f"Exported {len(records)} threat zones to {out_path} "
            f"({sum(r['risk_level'] == 2 for r in records)} critical, "
            f"{sum(r['risk_level'] == 1 for r in records)} warning)"
        )
        return str(out_path)

    log.warning("No threat zones to export")
    return None


def export_all(
    project: WireProject,
    corridor,
    output_dir: str | Path,
    do_catenary_gpkg: bool = True,
    do_summary_json: bool = True,
    do_per_span_csv: bool = True,
    do_classified_laz: bool = False,
    do_risk_zones_gpkg: bool = False,
    progress_callback=None,
    precomputed_risk: dict | None = None,
) -> tuple[list[str], list[str]]:
    """Export all selected deliverables. Returns (file_paths, log_messages)."""
    import time as _time
    t0 = _time.time()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    exported = []
    log_msgs = []

    step = 0
    total = sum([do_catenary_gpkg, do_summary_json, do_per_span_csv,
                 do_classified_laz, do_risk_zones_gpkg])
    total = max(total, 1)

    if do_catenary_gpkg:
        step += 1
        log_msgs.append("Exporting catenary vectors...")
        if progress_callback:
            progress_callback(step / total * 100, "Exporting catenary vectors...")
        path = output_dir / "catenary_wires.gpkg"
        export_catenary_gpkg(project, corridor, path)
        exported.append(str(path))
        log_msgs.append(f"  Done: {path.name}")

    if do_summary_json:
        step += 1
        log_msgs.append("Exporting summary report...")
        if progress_callback:
            progress_callback(step / total * 100, "Exporting summary...")
        path = output_dir / "summary.json"
        export_summary_json(project, path)
        exported.append(str(path))
        log_msgs.append(f"  Done: {path.name}")

    if do_per_span_csv:
        step += 1
        log_msgs.append("Exporting per-span CSV...")
        if progress_callback:
            progress_callback(step / total * 100, "Exporting per-span CSV...")
        path = output_dir / "per_span_stats.csv"
        export_per_span_csv(project, path)
        exported.append(str(path))
        log_msgs.append(f"  Done: {path.name}")

    if do_classified_laz:
        step += 1
        log_msgs.append(f"Exporting classified LAZ ({len(project.tiles)} tiles)...")
        if progress_callback:
            progress_callback(step / total * 100, "Exporting classified LAZ...")
        laz_dir = output_dir / "classified_laz"
        laz_dir.mkdir(exist_ok=True)
        laz_files = export_classified_laz(project, corridor, laz_dir)
        exported.extend(laz_files)
        log_msgs.append(f"  Done: {len(laz_files)} classified LAZ files")

    if do_risk_zones_gpkg:
        step += 1
        log_msgs.append("Exporting threat zones...")
        if progress_callback:
            progress_callback(step / total * 100, "Exporting risk zones...")
        result = export_risk_zones_gpkg(project, corridor, output_dir,
                                        precomputed_risk=precomputed_risk)
        if result:
            exported.append(result)
            log_msgs.append(f"  Done: threat_zones.gpkg")
        else:
            log_msgs.append("  No at-risk vegetation to export")

    elapsed = _time.time() - t0
    log_msgs.append(f"Export complete: {len(exported)} files in {elapsed:.1f}s")
    log.info(f"Exported {len(exported)} files to {output_dir} in {elapsed:.1f}s")
    return exported, log_msgs
