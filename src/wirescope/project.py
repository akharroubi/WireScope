"""Project state: persistence, tiles, poles, catenaries, encroachment."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from wirescope.config import ProjectConfig, load_config, save_config


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class Tile:
    tile_id: str
    chainage_start: float
    chainage_end: float
    xmin: float
    ymin: float
    xmax: float
    ymax: float
    laz_path: str
    n_points: int
    state: str = "raw"  # raw | poles_done | catenaries_done | encroachment_done


@dataclass
class PoleCandidate:
    pole_id: int
    x: float
    y: float
    z_base: float
    z_top: float
    height: float
    n_points: int
    has_nearby_wires: bool
    status: str = "auto"  # auto | confirmed | rejected | user_added
    chainage: float = 0.0


@dataclass
class Span:
    span_id: str
    pole_start_id: int
    pole_end_id: int
    chainage_start: float
    chainage_end: float
    length: float


@dataclass
class CatenaryModel:
    wire_id: int
    span_id: str
    a: float
    s0: float
    z0: float
    d_offset: float
    rmse: float
    sag: float
    span_start: float
    span_end: float
    n_inliers: int
    # Parabola coefficients (numerically stable, handles slope)
    # z = poly_coeffs[0]*s_norm^2 + poly_coeffs[1]*s_norm + poly_coeffs[2]
    # where s_norm = (s - poly_s_mean) / poly_s_scale
    poly_coeffs: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    poly_s_mean: float = 0.0
    poly_s_scale: float = 1.0
    seed_points: list[list[float]] = field(default_factory=list)
    # Lateral position at span start and end (supports wires that drift laterally)
    d_start: float = 0.0
    d_end: float = 0.0
    status: str = "accepted"
    validated_at: str = ""

    def eval_z(self, s: np.ndarray) -> np.ndarray:
        """Evaluate the fitted wire height at chainage positions s."""
        s_norm = (s - self.poly_s_mean) / self.poly_s_scale
        return np.polyval(self.poly_coeffs, s_norm)

    def eval_d(self, s: np.ndarray) -> np.ndarray:
        """Evaluate the wire's lateral position at chainage positions s.

        Linearly interpolates between d_start and d_end across the span.
        Falls back to constant d_offset if d_start == d_end == 0 (old models).
        """
        if self.d_start == 0.0 and self.d_end == 0.0:
            return np.full_like(s, self.d_offset, dtype=np.float64)
        span = max(self.span_end - self.span_start, 1.0)
        t = (np.asarray(s, dtype=np.float64) - self.span_start) / span
        t = np.clip(t, 0.0, 1.0)
        return self.d_start + t * (self.d_end - self.d_start)


@dataclass
class EncroachmentStats:
    span_id: str
    n_critical: int = 0
    n_warning: int = 0
    n_safe: int = 0
    min_clearance: float = 999.0
    worst_chainage: float = 0.0


# ---------------------------------------------------------------------------
# Corridor data (one per centerline)
# ---------------------------------------------------------------------------

@dataclass
class CorridorData:
    """All data for a single corridor (centerline + processing results)."""

    corridor_id: str
    name: str = ""
    centerline_path: str = ""
    # Pre-ordered segment coordinates (persisted so segment order survives restart)
    segment_coords: list = field(default_factory=list)  # list of [[x,y], ...] per segment
    tiles: dict = field(default_factory=dict)
    poles: dict = field(default_factory=dict)
    spans: dict = field(default_factory=dict)
    catenaries: dict = field(default_factory=dict)
    encroachment: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "corridor_id": self.corridor_id,
            "name": self.name,
            "centerline_path": self.centerline_path,
            "segment_coords": self.segment_coords,
            "tiles": {k: asdict(v) for k, v in self.tiles.items()},
            "poles": {str(k): asdict(v) for k, v in self.poles.items()},
            "spans": {k: asdict(v) for k, v in self.spans.items()},
            "catenaries": {
                k: [asdict(c) for c in cats]
                for k, cats in self.catenaries.items()
            },
            "encroachment": {k: asdict(v) for k, v in self.encroachment.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> CorridorData:
        c = cls(
            corridor_id=data.get("corridor_id", "C_0"),
            name=data.get("name", ""),
            centerline_path=data.get("centerline_path", ""),
            segment_coords=data.get("segment_coords", []),
        )
        c.tiles = {k: Tile(**v) for k, v in data.get("tiles", {}).items()}
        c.poles = {int(k): PoleCandidate(**v) for k, v in data.get("poles", {}).items()}
        c.spans = {k: Span(**v) for k, v in data.get("spans", {}).items()}
        c.catenaries = {
            k: [CatenaryModel(**m) for m in cats]
            for k, cats in data.get("catenaries", {}).items()
        }
        c.encroachment = {
            k: EncroachmentStats(**v) for k, v in data.get("encroachment", {}).items()
        }
        return c


# ---------------------------------------------------------------------------
# Project (multi-corridor)
# ---------------------------------------------------------------------------

class WireProject:
    """Central project state. Supports multiple corridors.

    All existing code uses proxy properties (tiles, poles, spans, etc.)
    that delegate to the active corridor, so no downstream changes needed.
    """

    def __init__(self, project_dir: str | Path, config: ProjectConfig | None = None):
        self.project_dir = Path(project_dir)
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.config = config or ProjectConfig()

        # Multi-corridor storage
        self.corridors: dict[str, CorridorData] = {}
        self.active_corridor_id: str = ""
        self._ensure_default_corridor()

    def _ensure_default_corridor(self) -> None:
        if not self.corridors:
            c = CorridorData(corridor_id="C_0", name="Corridor 1")
            self.corridors["C_0"] = c
            self.active_corridor_id = "C_0"

    @property
    def active_corridor(self) -> CorridorData:
        if self.active_corridor_id not in self.corridors:
            self._ensure_default_corridor()
        return self.corridors[self.active_corridor_id]

    def add_corridor(self, name: str = "") -> CorridorData:
        """Add a new corridor and return it."""
        idx = len(self.corridors)
        cid = f"C_{idx}"
        while cid in self.corridors:
            idx += 1
            cid = f"C_{idx}"
        c = CorridorData(corridor_id=cid, name=name or f"Corridor {idx + 1}")
        self.corridors[cid] = c
        return c

    def set_active_corridor(self, corridor_id: str) -> None:
        if corridor_id in self.corridors:
            self.active_corridor_id = corridor_id

    # -- Proxy properties (delegate to active corridor) ---------------------
    # All existing code uses project.tiles, project.poles, etc.
    # These proxies make that work transparently with multi-corridor.

    @property
    def centerline_path(self) -> str:
        return self.active_corridor.centerline_path

    @centerline_path.setter
    def centerline_path(self, value: str) -> None:
        self.active_corridor.centerline_path = value

    @property
    def tiles(self) -> dict:
        return self.active_corridor.tiles

    @tiles.setter
    def tiles(self, value: dict) -> None:
        self.active_corridor.tiles = value

    @property
    def poles(self) -> dict:
        return self.active_corridor.poles

    @poles.setter
    def poles(self, value: dict) -> None:
        self.active_corridor.poles = value

    @property
    def spans(self) -> dict:
        return self.active_corridor.spans

    @spans.setter
    def spans(self, value: dict) -> None:
        self.active_corridor.spans = value

    @property
    def catenaries(self) -> dict:
        return self.active_corridor.catenaries

    @catenaries.setter
    def catenaries(self, value: dict) -> None:
        self.active_corridor.catenaries = value

    @property
    def encroachment(self) -> dict:
        return self.active_corridor.encroachment

    @encroachment.setter
    def encroachment(self, value: dict) -> None:
        self.active_corridor.encroachment = value

    # -- Path properties ----------------------------------------------------

    @property
    def json_path(self) -> Path:
        return self.project_dir / "wirescope_project.json"

    @property
    def config_path(self) -> Path:
        return self.project_dir / "config.yaml"

    @property
    def tiles_dir(self) -> Path:
        d = self.project_dir / "tiles" / self.active_corridor_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def export_dir(self) -> Path:
        d = self.project_dir / "export"
        d.mkdir(exist_ok=True)
        return d

    # -- Pole helpers -------------------------------------------------------

    def confirmed_poles(self) -> list[PoleCandidate]:
        return sorted(
            [p for p in self.poles.values() if p.status != "rejected"],
            key=lambda p: p.chainage,
        )

    def build_spans(self) -> None:
        poles = self.confirmed_poles()
        self.spans.clear()
        for i in range(len(poles) - 1):
            a, b = poles[i], poles[i + 1]
            sid = f"S_{i:04d}"
            self.spans[sid] = Span(
                span_id=sid,
                pole_start_id=a.pole_id,
                pole_end_id=b.pole_id,
                chainage_start=a.chainage,
                chainage_end=b.chainage,
                length=b.chainage - a.chainage,
            )

    # -- Catenary helpers ---------------------------------------------------

    def span_catenaries(self, span_id: str) -> list[CatenaryModel]:
        return [c for c in self.catenaries.get(span_id, []) if c.status == "accepted"]

    def add_catenary(self, cat: CatenaryModel) -> None:
        if cat.span_id not in self.catenaries:
            self.catenaries[cat.span_id] = []
        cat.validated_at = datetime.now().isoformat(timespec="seconds")
        self.catenaries[cat.span_id].append(cat)

    # -- Persistence --------------------------------------------------------

    def save(self) -> None:
        save_config(self.config, self.config_path)

        state = {
            "version": 2,
            "active_corridor_id": self.active_corridor_id,
            "corridors": {
                cid: c.to_dict() for cid, c in self.corridors.items()
            },
        }

        class _NumpyEncoder(json.JSONEncoder):
            def default(self, obj):
                if isinstance(obj, (np.integer,)):
                    return int(obj)
                if isinstance(obj, (np.floating,)):
                    return float(obj)
                if isinstance(obj, np.ndarray):
                    return obj.tolist()
                return super().default(obj)

        tmp_path = self.json_path.with_suffix(".json.tmp")
        with open(tmp_path, "w") as f:
            json.dump(state, f, indent=2, cls=_NumpyEncoder)
        tmp_path.replace(self.json_path)

    @classmethod
    def load(cls, project_dir: str | Path) -> WireProject:
        project_dir = Path(project_dir)
        config_path = project_dir / "config.yaml"
        config = load_config(config_path) if config_path.exists() else ProjectConfig()
        proj = cls(project_dir, config)

        json_path = project_dir / "wirescope_project.json"
        if not json_path.exists():
            return proj

        with open(json_path) as f:
            state = json.load(f)

        # Multi-corridor format
        if "corridors" in state:
            proj.corridors = {
                cid: CorridorData.from_dict(cdata)
                for cid, cdata in state["corridors"].items()
            }
            proj.active_corridor_id = state.get("active_corridor_id", "")
            if proj.active_corridor_id not in proj.corridors and proj.corridors:
                proj.active_corridor_id = next(iter(proj.corridors))
        else:
            # Legacy single-corridor format: migrate
            c = CorridorData(corridor_id="C_0", name="Corridor 1")
            c.centerline_path = state.get("centerline_path", "")
            c.tiles = {k: Tile(**v) for k, v in state.get("tiles", {}).items()}
            c.poles = {int(k): PoleCandidate(**v) for k, v in state.get("poles", {}).items()}
            c.spans = {k: Span(**v) for k, v in state.get("spans", {}).items()}
            c.catenaries = {
                k: [CatenaryModel(**m) for m in cats]
                for k, cats in state.get("catenaries", {}).items()
            }
            c.encroachment = {
                k: EncroachmentStats(**v) for k, v in state.get("encroachment", {}).items()
            }
            proj.corridors = {"C_0": c}
            proj.active_corridor_id = "C_0"

        proj._ensure_default_corridor()
        return proj
