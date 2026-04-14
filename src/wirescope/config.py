"""Configuration models for WireScope pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class TileConfig(BaseModel):
    """Tiling parameters for corridor segmentation."""

    tile_length_m: float = 500.0
    tile_overlap_m: float = 10.0
    voxel_size: float = 0.10
    display_max_points: int = 3_000_000


class CorridorConfig(BaseModel):
    """Corridor geometry parameters."""

    buffer_distance_m: float = 30.0
    densify_step_m: float = 0.5
    ground_grid_size_m: float = 1.0


class PoleConfig(BaseModel):
    """Pole detection parameters."""

    pole_class: int = 7
    wire_class: int = 5
    connectivity_radius_m: float = 2.0
    min_height_m: float = 5.0
    max_height_m: float = 50.0
    max_xy_spread_m: float = 4.0
    wire_proximity_radius_m: float = 10.0
    min_points: int = 10


class CatenaryConfig(BaseModel):
    """Catenary fitting parameters."""

    ransac_iterations: int = 500
    inlier_threshold_m: float = 0.3
    attract_radius_m: float = 0.5
    min_inliers: int = 10
    max_sag_m: float = 30.0
    min_sag_m: float = 0.1
    max_rmse_m: float = 1.0
    min_span_coverage: float = 0.5
    seed_fidelity_factor: float = 5.0
    seed_fidelity_min_m: float = 1.5


class EncroachmentConfig(BaseModel):
    """Vegetation encroachment parameters."""

    critical_distance_m: float = 3.0
    warning_distance_m: float = 5.0
    min_veg_hag_m: float = 1.0
    ground_class: int = 1


class AutoFitConfig(BaseModel):
    """Auto-fitting parameters for wire segmentation and batch processing."""

    model_config = {"extra": "ignore"}

    section_step_m: float = 20.0
    section_half_width_m: float = 3.0
    margin_frac: float = 0.10
    dbscan_eps_m: float = 0.6
    dbscan_min_samples: int = 3
    max_match_distance_m: float = 2.0
    min_continuity: float = 0.4
    max_wires_per_span: int = 12
    min_wire_points: int = 5


class ProjectConfig(BaseModel):
    """Master configuration for a WireScope project."""

    tile: TileConfig = Field(default_factory=TileConfig)
    corridor: CorridorConfig = Field(default_factory=CorridorConfig)
    pole: PoleConfig = Field(default_factory=PoleConfig)
    catenary: CatenaryConfig = Field(default_factory=CatenaryConfig)
    encroachment: EncroachmentConfig = Field(default_factory=EncroachmentConfig)
    auto_fit: AutoFitConfig = Field(default_factory=AutoFitConfig)
    n_jobs: int = -1


def load_config(path: str | Path) -> ProjectConfig:
    """Load configuration from a YAML file."""
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    return ProjectConfig(**data)


def save_config(config: ProjectConfig, path: str | Path) -> None:
    """Save configuration to a YAML file."""
    with open(path, "w") as f:
        yaml.dump(config.model_dump(), f, default_flow_style=False, sort_keys=False)
