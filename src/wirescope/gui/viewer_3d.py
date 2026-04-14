"""3D point cloud viewer: PyVista + pyvistaqt with point picking and overlays."""

from __future__ import annotations

import logging
from typing import Callable

import numpy as np
import pyvista as pv
from pyvistaqt import QtInteractor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel
from PySide6.QtCore import Signal, Qt

from wirescope.gui.theme import BG_DARKEST, BG_DARK, ACCENT, TEXT_DIM

log = logging.getLogger(__name__)

# Classification colors (class -> RGB 0-255)
CLASS_COLORS = {
    0: (128, 128, 128),
    1: (180, 180, 180),
    2: (139, 90, 43),
    3: (124, 179, 66),
    4: (56, 142, 60),
    5: (0, 120, 255),     # wire (blue)
    6: (255, 193, 7),     # building (amber)
    7: (255, 87, 34),     # pole (orange)
    8: (0, 188, 212),
    9: (96, 125, 139),
}
DEFAULT_COLOR = (200, 200, 200)


class PointCloudViewer(QWidget):
    """PyVista-based 3D point cloud viewer with point picking."""

    point_picked = Signal(list)  # emits [x, y, z]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._picking_enabled = False
        self._pick_callback: Callable | None = None
        self._point_cloud_actor = None
        self._overlay_actors: dict[str, object] = {}
        self._loaded_xyz: np.ndarray | None = None
        self._loaded_cls: np.ndarray | None = None
        self._pick_tree = None
        self._cloud_mesh = None
        self._hover_actor_name = "hover_preview"
        self._pick_count = 0
        self._hover_throttle = 0
        self._last_hover_pos = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(8, 4, 8, 4)

        self._btn_reset = QPushButton("Reset View")
        self._btn_reset.setToolTip("Reset the camera to show all points")
        self._btn_reset.setFixedHeight(28)
        self._btn_reset.clicked.connect(self._reset_view)
        toolbar.addWidget(self._btn_reset)

        self._btn_top = QPushButton("Top")
        self._btn_top.setToolTip("Look straight down from above")
        self._btn_top.setFixedHeight(28)
        self._btn_top.setProperty("cssClass", "secondary")
        self._btn_top.clicked.connect(lambda: self._set_view("top"))
        toolbar.addWidget(self._btn_top)

        self._btn_front = QPushButton("Front")
        self._btn_front.setToolTip("Look at the scene from the front")
        self._btn_front.setFixedHeight(28)
        self._btn_front.setProperty("cssClass", "secondary")
        self._btn_front.clicked.connect(lambda: self._set_view("front"))
        toolbar.addWidget(self._btn_front)

        toolbar.addStretch()

        self._pick_label = QLabel("")
        self._pick_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        toolbar.addWidget(self._pick_label)

        self._btn_pick = QPushButton("Pick Mode: Off")
        self._btn_pick.setToolTip("Toggle point picking on or off")
        self._btn_pick.setFixedHeight(28)
        self._btn_pick.setCheckable(True)
        self._btn_pick.clicked.connect(self._toggle_picking)
        toolbar.addWidget(self._btn_pick)

        layout.addLayout(toolbar)

        # PyVista plotter
        self._plotter = QtInteractor(self)
        self._plotter.set_background(BG_DARKEST)
        try:
            self._plotter.enable_anti_aliasing("msaa")
        except Exception:
            pass
        layout.addWidget(self._plotter.interactor, stretch=1)

        # VTK picker setup — use vtkPointPicker which picks actual mesh points
        import vtkmodules.vtkRenderingCore as vtk_rc
        self._vtk_world_picker = vtk_rc.vtkWorldPointPicker()
        self._vtk_cell_picker = vtk_rc.vtkCellPicker()
        self._vtk_cell_picker.SetTolerance(0.005)

    def keyPressEvent(self, event):
        """Esc cancels picking mode."""
        if event.key() == Qt.Key_Escape and self._picking_enabled:
            self.disable_picking()
        else:
            super().keyPressEvent(event)

    # ---- Point cloud loading -----------------------------------------------

    def load_points(
        self,
        xyz: np.ndarray,
        classification: np.ndarray | None = None,
        subsample: int = 5_000_000,
    ) -> None:
        """Load a point cloud into the viewer."""
        self._plotter.clear()
        self._overlay_actors.clear()
        self._pick_tree = None
        self._pick_count = 0

        n = len(xyz)
        if n > subsample:
            idx = np.random.choice(n, subsample, replace=False)
            idx.sort()
            xyz = xyz[idx]
            if classification is not None:
                classification = classification[idx]
            log.info(f"Subsampled {n:,} -> {subsample:,} for display")

        self._loaded_xyz = xyz
        self._loaded_cls = classification

        if classification is not None:
            # Vectorized color lookup via index array (avoids Python loop)
            max_cls = max(CLASS_COLORS.keys())
            lut = np.full((max_cls + 2, 3), DEFAULT_COLOR, dtype=np.uint8)
            for cls_id, rgb in CLASS_COLORS.items():
                lut[cls_id] = rgb
            cls_clamped = np.clip(classification.astype(np.int32), 0, max_cls + 1)
            colors = lut[cls_clamped]
        else:
            colors = np.full((len(xyz), 3), 200, dtype=np.uint8)

        self._cloud_mesh = pv.PolyData(xyz)
        self._cloud_mesh["RGB"] = colors
        self._point_cloud_actor = self._plotter.add_points(
            self._cloud_mesh, scalars="RGB", rgb=True, point_size=2,
            render_points_as_spheres=False, name="point_cloud"
        )
        self._plotter.reset_camera()

    # ---- Pole markers + bounding boxes -------------------------------------

    def add_pole_markers(self, poles: list, confirmed_only: bool = True) -> None:
        """Add sphere markers and bounding boxes at pole positions."""
        self.remove_overlay("poles")
        for key in list(self._overlay_actors.keys()):
            if key.startswith("pole_box_"):
                try:
                    self._plotter.remove_actor(key)
                except Exception:
                    pass
                del self._overlay_actors[key]

        filtered_poles = []
        positions = []
        colors_list = []
        for p in poles:
            if confirmed_only and p.status == "rejected":
                continue
            filtered_poles.append(p)
            positions.append([p.x, p.y, p.z_top])
            if p.status == "confirmed":
                colors_list.append([255, 140, 0])
            elif p.status == "user_added":
                colors_list.append([0, 200, 0])
            else:
                colors_list.append([255, 220, 50])

        if not positions:
            return

        pts = pv.PolyData(np.array(positions))
        colors = np.array(colors_list, dtype=np.uint8)
        pts["color"] = colors
        actor = self._plotter.add_points(
            pts, scalars="color", rgb=True, point_size=12,
            render_points_as_spheres=True, name="poles"
        )
        self._overlay_actors["poles"] = actor

        for p in filtered_poles:
            spread = 2.5
            box_color = "red" if p.status == "confirmed" else (
                "green" if p.status == "user_added" else "yellow"
            )
            name = f"pole_box_{p.pole_id}"
            try:
                box = pv.Box(bounds=[
                    p.x - spread, p.x + spread,
                    p.y - spread, p.y + spread,
                    p.z_base, p.z_top,
                ])
                self._plotter.add_mesh(
                    box, color=box_color, style="wireframe", line_width=2,
                    opacity=0.5, name=name,
                )
                self._overlay_actors[name] = True
            except Exception as e:
                log.warning(f"Could not draw box for pole {p.pole_id}: {e}")

    def zoom_to_pole(self, pole) -> None:
        """Zoom camera to focus on a specific pole."""
        margin = 15.0
        self._plotter.camera.focal_point = (pole.x, pole.y, (pole.z_base + pole.z_top) / 2)
        self._plotter.camera.position = (
            pole.x + margin, pole.y - margin * 1.5,
            pole.z_top + margin * 0.5,
        )
        self._plotter.camera.up = (0, 0, 1)
        self._plotter.render()

    # ---- Catenary + wire overlays ------------------------------------------

    def add_catenary_curve(
        self, wire_id: int, s_values: np.ndarray, xyz_values: np.ndarray,
        color: str = "red"
    ) -> None:
        """Render a catenary as a smooth tube in 3D."""
        name = f"catenary_{wire_id}"
        self.remove_overlay(name)
        n = len(xyz_values)
        if n < 2:
            return

        # Build polyline connectivity
        lines = np.empty(n + 1, dtype=np.int64)
        lines[0] = n  # number of points in the polyline
        lines[1:] = np.arange(n)

        poly = pv.PolyData(xyz_values)
        poly.lines = lines

        # Render as a tube for smooth wire appearance
        try:
            tube = poly.tube(radius=0.08, n_sides=8)
            self._plotter.add_mesh(
                tube, color=color, name=name,
                smooth_shading=True, opacity=0.9,
                pickable=False,
            )
        except Exception:
            # Fallback to line
            self._plotter.add_mesh(
                poly, color=color, line_width=3, name=name,
                render_lines_as_tubes=True,
                pickable=False,
            )
        self._overlay_actors[name] = True

    def add_seed_points(self, points: list[list[float]]) -> None:
        self.remove_overlay("seeds")
        if not points:
            return
        pts = pv.PolyData(np.array(points))
        self._plotter.add_points(
            pts, color="red", point_size=16,
            render_points_as_spheres=True, name="seeds"
        )
        self._overlay_actors["seeds"] = True

    def highlight_wire_points(
        self, xyz: np.ndarray, color: str = "cyan", name: str = "wire_highlight"
    ) -> None:
        self.remove_overlay(name)
        if len(xyz) == 0:
            return
        pts = pv.PolyData(xyz)
        self._plotter.add_points(
            pts, color=color, point_size=4,
            render_points_as_spheres=False, name=name
        )
        self._overlay_actors[name] = True

    def color_by_risk(self, xyz: np.ndarray, risk_level: np.ndarray) -> None:
        """Show vegetation risk overlay. Only critical and warning points are
        displayed (safe points stay with their original classification color
        to avoid visual clutter)."""
        self.remove_overlay("risk")
        if len(xyz) == 0:
            return
        # Only show critical and warning (safe points keep their class color)
        at_risk = risk_level > 0
        if at_risk.sum() == 0:
            return
        risk_xyz = xyz[at_risk]
        risk_lvl = risk_level[at_risk]
        colors = np.full((len(risk_xyz), 3), 255, dtype=np.uint8)
        colors[risk_lvl == 1] = [255, 159, 10]   # warning: orange
        colors[risk_lvl == 2] = [255, 59, 48]     # critical: red
        pts = pv.PolyData(risk_xyz)
        pts["risk_color"] = colors
        self._plotter.add_points(
            pts, scalars="risk_color", rgb=True, point_size=5,
            render_points_as_spheres=True, name="risk"
        )
        self._overlay_actors["risk"] = True

    def remove_overlay(self, name: str) -> None:
        if name in self._overlay_actors:
            try:
                self._plotter.remove_actor(name)
            except Exception:
                pass
            del self._overlay_actors[name]

    # ---- Point picking (VTK-based) -----------------------------------------

    def _remove_pick_observers(self) -> None:
        """Remove any existing VTK pick observers."""
        try:
            iren = self._plotter.iren.interactor
            if hasattr(self, '_pick_observer_click') and self._pick_observer_click is not None:
                iren.RemoveObserver(self._pick_observer_click)
                self._pick_observer_click = None
            if hasattr(self, '_pick_observer_move') and self._pick_observer_move is not None:
                iren.RemoveObserver(self._pick_observer_move)
                self._pick_observer_move = None
        except Exception:
            pass

    def enable_picking(self, callback: Callable[[list[float]], None]) -> None:
        """Enable point picking via direct VTK mouse events."""
        if self._loaded_xyz is None:
            log.warning("No point cloud loaded — cannot pick")
            return

        # Remove old observers first (prevents stacking)
        self._remove_pick_observers()

        self._picking_enabled = True
        self._pick_callback = callback
        self._btn_pick.setChecked(True)
        self._btn_pick.setText("Pick Mode: ON")
        self._btn_pick.setStyleSheet(f"background-color: {ACCENT}; color: #1c1c1e;")
        self._pick_label.setText("Double-click on a point to select it")

        # Build KDTree
        if self._pick_tree is None:
            from scipy.spatial import cKDTree
            self._pick_tree = cKDTree(self._loaded_xyz)

        # Connect VTK interactor events
        # Use LeftButtonPressEvent with double-click timing detection
        # (LeftButtonDoubleClickEvent is unreliable across VTK versions)
        import time
        self._last_click_time = 0.0
        iren = self._plotter.iren.interactor
        self._pick_observer_click = iren.AddObserver(
            "LeftButtonPressEvent", self._vtk_on_left_press, 10.0
        )
        self._pick_observer_move = iren.AddObserver(
            "MouseMoveEvent", self._vtk_on_mouse_move, 1.0
        )

    def disable_picking(self) -> None:
        """Disable point picking."""
        self._picking_enabled = False
        self._pick_callback = None
        self._btn_pick.setChecked(False)
        self._btn_pick.setText("Pick Mode: Off")
        self._btn_pick.setStyleSheet("")
        self._pick_label.setText("")

        self._remove_pick_observers()

        try:
            self._plotter.remove_actor(self._hover_actor_name)
        except Exception:
            pass

    def _toggle_picking(self) -> None:
        if self._btn_pick.isChecked():
            self.enable_picking(lambda xyz: self.point_picked.emit(xyz))
        else:
            self.disable_picking()

    def _vtk_pick_world_point(self, x: int, y: int) -> np.ndarray | None:
        """Use VTK picker to get 3D position from screen coords.
        Tries cell picker first (picks actual geometry), falls back to world picker.
        """
        renderer = self._plotter.renderer

        # Try cell picker first — picks actual rendered geometry
        self._vtk_cell_picker.Pick(x, y, 0, renderer)
        if self._vtk_cell_picker.GetCellId() >= 0:
            pos = self._vtk_cell_picker.GetPickPosition()
            return np.array(pos)

        # Fallback: world picker — picks the depth buffer
        self._vtk_world_picker.Pick(x, y, 0, renderer)
        pos = self._vtk_world_picker.GetPickPosition()
        if pos is not None:
            return np.array(pos)

        return None

    def _snap_to_nearest(self, world_xyz: np.ndarray) -> tuple[np.ndarray, float, int] | None:
        """Snap a 3D position to the nearest loaded point. Returns (xyz, dist, idx)."""
        if self._pick_tree is None or self._loaded_xyz is None:
            return None
        dist, idx = self._pick_tree.query(world_xyz)
        if dist > 10.0:  # too far from any point
            return None
        return self._loaded_xyz[idx], float(dist), int(idx)

    def _vtk_on_mouse_move(self, obj, event) -> None:
        """Hover preview: update coordinate label only (lightweight)."""
        if not self._picking_enabled:
            return

        # Throttle: only process every 5th event
        self._hover_throttle += 1
        if self._hover_throttle % 5 != 0:
            return

        iren = self._plotter.iren.interactor
        x, y = iren.GetEventPosition()

        # Only use the fast world picker for hover (no mesh recreation)
        renderer = self._plotter.renderer
        self._vtk_world_picker.Pick(x, y, 0, renderer)
        pos = self._vtk_world_picker.GetPickPosition()
        if pos is None:
            return

        world = np.array(pos)
        result = self._snap_to_nearest(world)
        if result is None:
            self._pick_label.setText("(no point nearby)")
            return

        snapped, dist, idx = result
        if dist > 5.0:
            return

        # Only update label — no mesh creation (fast)
        self._pick_label.setText(
            f"[{snapped[0]:.1f}, {snapped[1]:.1f}, {snapped[2]:.1f}]  d={dist:.1f}m"
        )
        self._last_hover_pos = snapped

    def _vtk_on_left_press(self, obj, event) -> None:
        """Detect double-click via timing. Single click = camera, double = pick."""
        if not self._picking_enabled or self._pick_callback is None:
            return

        import time
        now = time.time()
        dt = now - self._last_click_time
        self._last_click_time = now

        # Double-click = two clicks within 400ms
        if dt > 0.4:
            return  # single click — let camera handle it

        iren = self._plotter.iren.interactor
        x, y = iren.GetEventPosition()
        world = self._vtk_pick_world_point(x, y)
        if world is None:
            return

        result = self._snap_to_nearest(world)
        if result is None:
            return

        snapped, dist, idx = result
        if dist > 5.0:
            return

        self._pick_count += 1

        log.info(
            f"Picked #{self._pick_count}: "
            f"[{snapped[0]:.2f}, {snapped[1]:.2f}, {snapped[2]:.2f}] "
            f"(snap={dist:.2f}m)"
        )

        # Save camera before adding mesh
        cam_pos = self._plotter.camera.position
        cam_focal = self._plotter.camera.focal_point
        cam_up = self._plotter.camera.up

        # Show red dot at picked point
        name = f"picked_{self._pick_count}"
        pt = pv.PolyData(np.array([snapped]))
        self._plotter.add_points(
            pt, color="red", point_size=12,
            render_points_as_spheres=True, name=name,
            pickable=False, reset_camera=False,
        )
        self._overlay_actors[name] = True

        # Restore camera
        self._plotter.camera.position = cam_pos
        self._plotter.camera.focal_point = cam_focal
        self._plotter.camera.up = cam_up

        self._pick_callback(snapped.tolist())

    # ---- Camera controls ---------------------------------------------------

    def _reset_view(self) -> None:
        self._plotter.reset_camera()

    def _set_view(self, direction: str) -> None:
        if direction == "top":
            self._plotter.view_xy()
        elif direction == "front":
            self._plotter.view_xz()
        elif direction == "side":
            self._plotter.view_yz()

    def zoom_to_bounds(self, xmin, ymin, zmin, xmax, ymax, zmax) -> None:
        cx = (xmin + xmax) / 2
        cy = (ymin + ymax) / 2
        cz = (zmin + zmax) / 2
        extent = max(xmax - xmin, ymax - ymin, zmax - zmin)
        self._plotter.camera.focal_point = (cx, cy, cz)
        self._plotter.camera.position = (cx, cy - extent * 1.5, cz + extent * 0.5)
        self._plotter.camera.up = (0, 0, 1)
        self._plotter.render()
