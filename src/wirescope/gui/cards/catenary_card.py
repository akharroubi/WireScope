"""Catenary Card: interactive seed picking, fit, accept/reject, wire list."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QAbstractItemView, QSlider, QDoubleSpinBox,
)

from wirescope.gui.theme import SUCCESS, DANGER, ACCENT


class CatenaryCard(QWidget):
    """Step 3: Interactive catenary fitting."""

    def __init__(self, project, main_window, parent=None):
        super().__init__(parent)
        self.project = project
        self.main_window = main_window
        self._seed_points: list[list[float]] = []
        self._last_fit = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        title = QLabel("Catenary Fitting")
        title.setProperty("cssClass", "title")
        layout.addWidget(title)

        subtitle = QLabel(
            "Select a span, pick 2-3 seed points on a wire in the 3D viewer, "
            "then fit a catenary curve. Accept or reject each fit."
        )
        subtitle.setProperty("cssClass", "caption")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # -- Span selector --------------------------------------------------
        span_row = QHBoxLayout()
        span_row.addWidget(QLabel("Span:"))
        self._span_combo = QComboBox()
        self._span_combo.setToolTip("Choose a span between two poles")
        self._span_combo.currentTextChanged.connect(self._on_span_changed)
        span_row.addWidget(self._span_combo, stretch=1)
        layout.addLayout(span_row)

        # -- Cross-section slider -------------------------------------------
        cs_row = QHBoxLayout()
        cs_row.addWidget(QLabel("Section:"))
        self._cs_slider = QSlider(Qt.Horizontal)
        self._cs_slider.setRange(0, 1000)
        self._cs_slider.setValue(500)
        self._cs_slider.valueChanged.connect(self._on_section_slider_moved)
        cs_row.addWidget(self._cs_slider, stretch=1)
        self._cs_spin = QDoubleSpinBox()
        self._cs_spin.setToolTip("Position along the corridor to view")
        self._cs_spin.setSuffix(" m")
        self._cs_spin.setDecimals(0)
        self._cs_spin.setFixedWidth(90)
        self._cs_spin.valueChanged.connect(self._on_section_spin_changed)
        cs_row.addWidget(self._cs_spin)
        layout.addLayout(cs_row)

        # Cache for corridor-projected tile data (set when span changes)
        self._tile_chainage = None
        self._tile_cross_d = None
        self._tile_height_z = None
        self._tile_cls = None
        self._current_corridor = None

        # -- Seed picking ---------------------------------------------------
        pick_frame = QFrame()
        pick_frame.setProperty("cssClass", "card")
        pick_layout = QVBoxLayout(pick_frame)
        pick_layout.setSpacing(8)

        pick_header = QLabel("Guide Points")
        pick_header.setStyleSheet("font-weight: 600; font-size: 14px;")
        pick_layout.addWidget(pick_header)

        pick_hint = QLabel("Double-click 2-3 points along a wire in the 3D viewer")
        pick_hint.setProperty("cssClass", "caption")
        pick_layout.addWidget(pick_hint)

        self._seed_label = QLabel("No guide points picked yet")
        self._seed_label.setProperty("cssClass", "caption")
        pick_layout.addWidget(self._seed_label)

        pick_buttons = QHBoxLayout()
        self._btn_pick = QPushButton("Pick Points")
        self._btn_pick.setToolTip("Start picking guide points on a wire")
        self._btn_pick.clicked.connect(self._start_picking)
        pick_buttons.addWidget(self._btn_pick)

        self._btn_undo_seed = QPushButton("Undo Last")
        self._btn_undo_seed.setToolTip("Remove the last picked guide point")
        self._btn_undo_seed.setProperty("cssClass", "secondary")
        self._btn_undo_seed.clicked.connect(self._undo_last_seed)
        pick_buttons.addWidget(self._btn_undo_seed)

        self._btn_clear_seeds = QPushButton("Clear All")
        self._btn_clear_seeds.setToolTip("Remove all guide points and reset the fit")
        self._btn_clear_seeds.setProperty("cssClass", "danger")
        self._btn_clear_seeds.clicked.connect(self._clear_seeds)
        pick_buttons.addWidget(self._btn_clear_seeds)

        pick_buttons.addStretch()

        self._btn_fit = QPushButton("Fit Catenary")
        self._btn_fit.setToolTip("Fit a wire curve through the guide points")
        self._btn_fit.setEnabled(False)
        self._btn_fit.clicked.connect(self._fit_catenary)
        pick_buttons.addWidget(self._btn_fit)
        pick_layout.addLayout(pick_buttons)

        layout.addWidget(pick_frame)

        # -- Fit result -----------------------------------------------------
        result_row = QHBoxLayout()

        self._rmse_label = QLabel("-")
        self._rmse_label.setProperty("cssClass", "metric")
        result_row.addWidget(self._rmse_label)
        result_row.addWidget(QLabel("RMSE (m)"))
        result_row.addSpacing(24)

        self._sag_label = QLabel("-")
        self._sag_label.setProperty("cssClass", "metric")
        result_row.addWidget(self._sag_label)
        result_row.addWidget(QLabel("Sag (m)"))
        result_row.addStretch()
        layout.addLayout(result_row)

        # -- Accept / Reject ------------------------------------------------
        decision_row = QHBoxLayout()
        self._btn_accept = QPushButton("Accept")
        self._btn_accept.setToolTip("Save this wire fit and keep it")
        self._btn_accept.setProperty("cssClass", "success")
        self._btn_accept.setEnabled(False)
        self._btn_accept.clicked.connect(self._accept_fit)
        decision_row.addWidget(self._btn_accept)

        self._btn_reject = QPushButton("Reject")
        self._btn_reject.setToolTip("Discard this wire fit and try again")
        self._btn_reject.setProperty("cssClass", "danger")
        self._btn_reject.setEnabled(False)
        self._btn_reject.clicked.connect(self._reject_fit)
        decision_row.addWidget(self._btn_reject)

        decision_row.addStretch()

        self._btn_add_another = QPushButton("Add Another Wire")
        self._btn_add_another.setToolTip("Start picking points for another wire")
        self._btn_add_another.setProperty("cssClass", "secondary")
        self._btn_add_another.clicked.connect(self._start_new_wire)
        decision_row.addWidget(self._btn_add_another)
        layout.addLayout(decision_row)

        # -- Validated wires table ------------------------------------------
        self._table = QTableWidget()
        self._table.setColumnCount(5)
        self._table.setHorizontalHeaderLabels(["Wire", "RMSE (m)", "Sag (m)", "Inliers", "Span"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.currentCellChanged.connect(self._on_wire_selected)
        layout.addWidget(self._table, stretch=1)

        # -- Batch + next step ----------------------------------------------
        bottom_row = QHBoxLayout()
        self._btn_auto = QPushButton("Auto-Fit Remaining Spans")
        self._btn_auto.setProperty("cssClass", "secondary")
        self._btn_auto.setToolTip("Batch-fit catenaries for all spans without validated wires")
        self._btn_auto.clicked.connect(self._auto_fit_remaining)
        bottom_row.addWidget(self._btn_auto)
        bottom_row.addStretch()
        btn_next = QPushButton("Next Step \u2192")
        btn_next.setToolTip("Go to the Encroachment step")
        btn_next.setProperty("cssClass", "secondary")
        btn_next.clicked.connect(lambda: self.main_window.sidebar.set_step("encroachment"))
        bottom_row.addWidget(btn_next)
        layout.addLayout(bottom_row)

    def refresh_spans(self) -> None:
        """Populate span dropdown from project."""
        self._span_combo.clear()
        for sid, span in sorted(self.project.spans.items()):
            n_wires = len(self.project.span_catenaries(sid))
            label = f"{sid}  ({span.length:.0f}m, {n_wires} wires)"
            self._span_combo.addItem(label, sid)

    def _on_span_changed(self, text: str) -> None:
        self._refresh_table()
        span_id = self._span_combo.currentData()
        if not span_id or span_id not in self.project.spans:
            return
        span = self.project.spans[span_id]

        # Update slider range
        self._cs_spin.setRange(span.chainage_start, span.chainage_end)
        self._cs_spin.setValue((span.chainage_start + span.chainage_end) / 2)
        self._cs_slider.setRange(int(span.chainage_start), int(span.chainage_end))
        self._cs_slider.setValue(int((span.chainage_start + span.chainage_end) / 2))

        # Auto-navigate: load the tile covering this span and zoom to the poles
        self._navigate_to_span(span_id)

    def _navigate_to_span(self, span_id: str) -> None:
        """Auto-load the tile covering this span and zoom to the span poles."""
        span = self.project.spans.get(span_id)
        if not span:
            return

        # Find poles at span boundaries
        pole_start = self.project.poles.get(span.pole_start_id)
        pole_end = self.project.poles.get(span.pole_end_id)

        # Find the best tile covering this span
        best_tile = None
        best_overlap = 0
        for tile in self.project.tiles.values():
            overlap_start = max(tile.chainage_start, span.chainage_start)
            overlap_end = min(tile.chainage_end, span.chainage_end)
            overlap = max(0, overlap_end - overlap_start)
            if overlap > best_overlap:
                best_overlap = overlap
                best_tile = tile

        if not best_tile:
            return

        from wirescope.tile_manager import load_tile_points
        from wirescope.gui.workers import WorkerThread

        self.main_window.log_message(
            f"Loading {best_tile.tile_id} for span {span_id} "
            f"({span.length:.0f}m between poles {span.pole_start_id}-{span.pole_end_id})..."
        )

        def _load():
            return load_tile_points(best_tile)

        def _on_loaded(data):
            viewer = self.main_window.viewer
            viewer.load_points(data["xyz"], data.get("classification"))

            # Show poles for the current span prominently
            span_poles = [p for p in [pole_start, pole_end] if p is not None]
            all_nearby_poles = [
                p for p in self.project.poles.values()
                if p.status != "rejected"
                and best_tile.xmin - 5 <= p.x <= best_tile.xmax + 5
                and best_tile.ymin - 5 <= p.y <= best_tile.ymax + 5
            ]
            if all_nearby_poles:
                viewer.add_pole_markers(all_nearby_poles, confirmed_only=False)

            # Zoom to the span area (between the two poles)
            if pole_start and pole_end:
                margin = 20.0
                xmin = min(pole_start.x, pole_end.x) - margin
                xmax = max(pole_start.x, pole_end.x) + margin
                ymin = min(pole_start.y, pole_end.y) - margin
                ymax = max(pole_start.y, pole_end.y) + margin
                zmin = min(pole_start.z_base, pole_end.z_base) - 5
                zmax = max(pole_start.z_top, pole_end.z_top) + 10
                viewer.zoom_to_bounds(xmin, ymin, zmin, xmax, ymax, zmax)

            # Show existing catenary curves for this span in 3D
            cats = self.project.span_catenaries(span_id)
            if cats:
                import numpy as np
                from wirescope.corridor import corridor_to_world
                corridor = self.main_window.get_corridor()
                colors = ["lime", "cyan", "magenta", "yellow", "orange",
                          "pink", "white", "red", "blue", "green"]
                for ci, cat in enumerate(cats):
                    n_samples = max(100, int((cat.span_end - cat.span_start) / 0.2))
                    s_vals = np.linspace(cat.span_start, cat.span_end, n_samples)
                    z_vals = cat.eval_z(s_vals)
                    d_vals = np.full_like(s_vals, cat.d_offset)
                    cat_xyz = corridor_to_world(s_vals, d_vals, z_vals, corridor)
                    viewer.add_catenary_curve(
                        cat.wire_id, s_vals, cat_xyz,
                        color=colors[ci % len(colors)],
                    )

            # Invalidate cached corridor projection (new tile data)
            self._tile_chainage = None
            self._precompute_corridor_data()

            n_cats = len(cats) if cats else 0
            self.main_window.log_message(
                f"Span {span_id}: {data['xyz'].shape[0]:,} points loaded, "
                f"{n_cats} wire(s) shown"
            )

        self._span_load_worker = WorkerThread(_load)
        self._span_load_worker.finished.connect(_on_loaded)
        self._span_load_worker.error.connect(
            lambda msg: self.main_window.log_message(f"Tile load failed: {msg}")
        )
        self._span_load_worker.start()

    def _precompute_corridor_data(self) -> None:
        """Project the currently loaded tile data to corridor coordinates (cached)."""
        import numpy as np
        viewer = self.main_window.viewer
        if viewer._loaded_xyz is None or not self.project.centerline_path:
            self._tile_chainage = None
            return
        from wirescope.corridor import project_to_corridor
        try:
            if self._current_corridor is None:
                self._current_corridor = self.main_window.get_corridor()
            ch, cd, hz = project_to_corridor(viewer._loaded_xyz, self._current_corridor)
            self._tile_chainage = ch
            self._tile_cross_d = cd
            self._tile_height_z = hz
            self._tile_cls = viewer._loaded_cls
        except Exception as e:
            self.main_window.log_message(f"Corridor projection failed: {e}")
            self._tile_chainage = None

    def _on_section_slider_moved(self, value: int) -> None:
        """Slider moved — update spinbox and redraw cross-section."""
        self._cs_spin.blockSignals(True)
        self._cs_spin.setValue(float(value))
        self._cs_spin.blockSignals(False)
        self._update_cross_section(float(value))

    def _on_section_spin_changed(self, value: float) -> None:
        """Spinbox changed — update slider and redraw cross-section."""
        self._cs_slider.blockSignals(True)
        self._cs_slider.setValue(int(value))
        self._cs_slider.blockSignals(False)
        self._update_cross_section(value)

    def _update_cross_section(self, chainage: float) -> None:
        """Extract and plot the cross-section at the given chainage."""
        if self._tile_chainage is None:
            self._precompute_corridor_data()
        if self._tile_chainage is None:
            return

        from wirescope.cross_section import extract_cross_section
        section = extract_cross_section(
            self._tile_chainage, self._tile_cross_d, self._tile_height_z,
            self._tile_cls, chainage, half_width=2.0,
        )

        if section["n_points"] == 0:
            self.main_window.plot.plot_empty_message(f"No points at chainage {chainage:.0f}m")
            return

        # Get catenaries for the current span (if any)
        span_id = self._span_combo.currentData()
        catenaries = self.project.span_catenaries(span_id) if span_id else []

        self.main_window.plot.plot_cross_section(
            d=section["d"],
            z=section["z"],
            classification=section["classification"],
            section_chainage=chainage,
            wire_class=self.project.config.pole.wire_class,
            pole_class=self.project.config.pole.pole_class,
            ground_class=self.project.config.encroachment.ground_class,
            catenaries=catenaries,
        )

    def _start_picking(self) -> None:
        self.main_window.log_message("Click 2-3 points on a wire in the 3D viewer...")
        self.main_window.viewer.enable_picking(self.add_seed_point)
        self.main_window.viewer.add_seed_points([])

    def add_seed_point(self, xyz: list[float]) -> None:
        """Called by the 3D viewer when a point is picked."""
        self._seed_points.append(xyz)
        n = len(self._seed_points)
        self._seed_label.setText(f"{n} point(s) selected")
        self._btn_fit.setEnabled(n >= 2)
        # Show seeds in viewer
        self.main_window.viewer.add_seed_points(self._seed_points)

    def _undo_last_seed(self) -> None:
        """Remove the last picked seed point."""
        if not self._seed_points:
            return
        self._seed_points.pop()
        n = len(self._seed_points)
        self._seed_label.setText(f"{n} point(s) selected" if n > 0 else "No guide points picked yet")
        self._btn_fit.setEnabled(n >= 2)

        # Remove the last red sphere from the viewer
        viewer = self.main_window.viewer
        viewer._pick_count = max(0, viewer._pick_count - 1)
        viewer.remove_overlay(f"picked_{viewer._pick_count + 1}")

        # Update seeds display
        viewer.add_seed_points(self._seed_points)
        self.main_window.log_message(f"Removed last seed. {n} remaining.")

    def _clear_seeds(self) -> None:
        """Remove ALL picked seed points and reset the fit state."""
        # Remove all red pick spheres from viewer
        viewer = self.main_window.viewer
        for i in range(1, viewer._pick_count + 1):
            viewer.remove_overlay(f"picked_{i}")
        viewer._pick_count = 0

        self._seed_points.clear()
        self._seed_label.setText("No guide points picked yet")
        self._btn_fit.setEnabled(False)
        self._rmse_label.setText("-")
        self._sag_label.setText("-")
        self._btn_accept.setEnabled(False)
        self._btn_reject.setEnabled(False)

        # Remove catenary curve from viewer if there was a fit
        if self._last_fit is not None:
            viewer.remove_overlay(f"catenary_{self._last_fit.wire_id}")
        self._last_fit = None

        viewer.remove_overlay("seeds")
        self.main_window.plot.plot_empty_message()
        self.main_window.log_message("Cleared all seeds and fit.")

    def _fit_catenary(self) -> None:
        """Run catenary fitting using seed points."""
        import numpy as np
        from wirescope.catenary import fit_catenary_seeded
        from wirescope.corridor import project_to_corridor
        from wirescope.tile_manager import load_tile_points

        span_id = self._span_combo.currentData()
        if not span_id or not self._seed_points:
            return

        span = self.project.spans.get(span_id)
        if not span:
            return

        self.main_window.log_message(
            f"Fitting catenary from {len(self._seed_points)} seeds in {span_id}..."
        )
        self._btn_fit.setEnabled(False)
        self.main_window.viewer.disable_picking()

        seeds = np.array(self._seed_points)
        config = self.project.config.catenary
        wire_cls = self.project.config.pole.wire_class

        from wirescope.gui.workers import WorkerThread

        # Cache corridor reference before entering thread
        corridor = self.main_window.get_corridor()

        def _do_fit():

            # Load wire points from tiles covering this span
            all_xyz, all_cls = [], []
            for tile in self.project.tiles.values():
                if tile.chainage_end < span.chainage_start - 10:
                    continue
                if tile.chainage_start > span.chainage_end + 10:
                    continue
                data = load_tile_points(tile)
                all_xyz.append(data["xyz"])
                all_cls.append(data["classification"])

            xyz = np.vstack(all_xyz)
            cls = np.concatenate(all_cls)

            # Project to corridor coords
            ch_s, cross_d, height_z = project_to_corridor(xyz, corridor)

            # Filter to wire class within span
            wire_mask = (cls == wire_cls) & \
                        (ch_s >= span.chainage_start - 5) & \
                        (ch_s <= span.chainage_end + 5)
            wire_s = ch_s[wire_mask]
            wire_z = height_z[wire_mask]
            wire_d = cross_d[wire_mask]
            wire_xyz = xyz[wire_mask]

            # Project seeds to corridor
            seed_s, seed_d, seed_z = project_to_corridor(seeds, corridor)

            # Count existing wires in this span for wire_id
            existing = len(self.project.span_catenaries(span_id))

            cat = fit_catenary_seeded(
                wire_s, wire_z, wire_d, seed_s, seed_z,
                seed_d=seed_d,
                wire_id=existing,
                span_id=span_id,
                ransac_iterations=config.ransac_iterations,
                inlier_threshold=config.inlier_threshold_m,
                attract_radius=config.attract_radius_m,
                min_inliers=config.min_inliers,
                max_sag=config.max_sag_m,
                min_sag=config.min_sag_m,
                max_rmse=config.max_rmse_m,
                min_span_coverage=config.min_span_coverage,
                seed_fidelity_factor=config.seed_fidelity_factor,
                seed_fidelity_min_m=config.seed_fidelity_min_m,
            )
            return cat, wire_s, wire_z, wire_d, wire_xyz, seed_s, seed_z

        def _on_fit_done(result):
            cat, wire_s, wire_z, wire_d, wire_xyz, seed_s, seed_z = result
            self._btn_fit.setEnabled(True)

            if cat is None:
                self.main_window.log_message("Fitting failed. Try different seed points.")
                self._rmse_label.setText("FAIL")
                self._sag_label.setText("-")
                self.main_window.plot.clear()
                return

            self._last_fit = cat
            self._last_wire_data = (wire_s, wire_z, wire_d, wire_xyz, seed_s, seed_z)
            self._rmse_label.setText(f"{cat.rmse:.3f}")
            # Color RMSE by quality: green < 0.3, yellow < 0.7, red >= 0.7
            if cat.rmse < 0.3:
                self._rmse_label.setStyleSheet(f"color: {SUCCESS}; font-size: 18px; font-weight: 600;")
            elif cat.rmse < 0.7:
                self._rmse_label.setStyleSheet("color: #e8a838; font-size: 18px; font-weight: 600;")
            else:
                self._rmse_label.setStyleSheet("color: #e05252; font-size: 18px; font-weight: 600;")
            self._sag_label.setText(f"{cat.sag:.2f}")
            self._btn_accept.setEnabled(True)
            self._btn_reject.setEnabled(True)

            self.main_window.log_message(
                f"Fit OK: RMSE={cat.rmse:.3f}m, sag={cat.sag:.2f}m, {cat.n_inliers} inliers"
            )

            # Update 2D plot — use parabola eval
            z_pred = cat.eval_z(wire_s)
            d_offset_mask = np.abs(wire_d - cat.d_offset) < 2.0
            inlier_mask = d_offset_mask & (np.abs(wire_z - z_pred) < self.project.config.catenary.inlier_threshold_m * 3)

            self.main_window.plot.plot_fit(
                wire_s, wire_z, inlier_mask,
                cat.a, cat.s0, cat.z0,
                seed_s, seed_z,
                cat.rmse, cat.sag,
                self.project.config.catenary.inlier_threshold_m,
                catenary_model=cat,
            )

            # Show wire curve in 3D viewer
            from wirescope.corridor import corridor_to_world
            corridor = self.main_window.get_corridor()
            n_samples = max(100, int((cat.span_end - cat.span_start) / 0.2))
            s_vals = np.linspace(cat.span_start, cat.span_end, n_samples)
            z_vals = cat.eval_z(s_vals)  # parabola, not catenary
            d_vals = np.full_like(s_vals, cat.d_offset)
            cat_xyz = corridor_to_world(s_vals, d_vals, z_vals, corridor)
            self.main_window.viewer.add_catenary_curve(cat.wire_id, s_vals, cat_xyz, color="red")

        def _on_fit_error(msg):
            self._btn_fit.setEnabled(True)
            self.main_window.log_message(f"Fit error: {msg}")

        self._fit_worker = WorkerThread(_do_fit)
        self._fit_worker.finished.connect(_on_fit_done)
        self._fit_worker.error.connect(_on_fit_error)
        self._fit_worker.start()

    def _accept_fit(self) -> None:
        if self._last_fit:
            self.project.add_catenary(self._last_fit)
            self.project.save()
            self.main_window.log_message(
                f"Wire {self._last_fit.wire_id} accepted in {self._last_fit.span_id}"
            )
            # Catenary stays in 3D (accepted = keep it visible)

        self._btn_accept.setEnabled(False)
        self._btn_reject.setEnabled(False)
        self._last_fit = None

        # Clean up pick spheres and seeds for next wire
        self._reset_pick_visuals()

        self._refresh_table()
        self.main_window.update_status()
        self.main_window.sidebar.set_count(
            "catenary",
            sum(len(self.project.span_catenaries(s)) for s in self.project.spans)
        )

    def _start_new_wire(self) -> None:
        """Clean up and start picking for a new wire. Keeps accepted catenaries visible."""
        self._reset_pick_visuals()
        self._btn_accept.setEnabled(False)
        self._btn_reject.setEnabled(False)
        self._last_fit = None
        self.main_window.log_message("Ready for next wire. Click 'Pick Points' to begin.")

    def _reset_pick_visuals(self) -> None:
        """Remove all red pick spheres and seeds from the viewer. Ready for next wire."""
        viewer = self.main_window.viewer
        for i in range(1, viewer._pick_count + 1):
            viewer.remove_overlay(f"picked_{i}")
        viewer._pick_count = 0
        viewer.remove_overlay("seeds")
        self._seed_points.clear()
        self._seed_label.setText("No guide points picked yet")
        self._btn_fit.setEnabled(False)
        self._rmse_label.setText("-")
        self._sag_label.setText("-")
        self.main_window.plot.plot_empty_message("Ready for next wire.")

    def _reject_fit(self) -> None:
        """Reject the current fit: remove catenary from 3D, clear seeds, reset."""
        # Remove catenary curve from viewer BEFORE clearing _last_fit
        if self._last_fit is not None:
            self.main_window.viewer.remove_overlay(f"catenary_{self._last_fit.wire_id}")
            self.main_window.log_message(f"Rejected wire {self._last_fit.wire_id}.")
        else:
            self.main_window.log_message("Rejected. Pick new seed points.")
        self._last_fit = None
        self._clear_seeds()
        self.main_window.plot.plot_empty_message("Rejected. Pick new seed points.")

    def _auto_fit_remaining(self) -> None:
        """Batch auto-fit catenaries for all spans without validated wires."""
        from wirescope.auto_fit import auto_fit_all_spans
        from wirescope.gui.workers import WorkerThread

        unfitted = [
            sid for sid in self.project.spans
            if not self.project.span_catenaries(sid)
        ]
        if not unfitted:
            self.main_window.log_message("All spans already have fitted wires.")
            return

        self._btn_auto.setEnabled(False)
        self._btn_auto.setText(f"Auto-fitting {len(unfitted)} spans...")
        self.main_window.log_message(
            f"Starting auto-fit for {len(unfitted)} span(s)..."
        )

        corridor = self.main_window.get_corridor()

        def _do_auto_fit():
            return auto_fit_all_spans(self.project, corridor)

        def _on_done(results):
            self._btn_auto.setEnabled(True)
            self._btn_auto.setText("Auto-Fit Remaining Spans")

            # Store catenaries in project (main thread, thread-safe)
            for sid, res in results.items():
                for cat in res.catenaries:
                    self.project.add_catenary(cat)
            self.project.save()

            total_fitted = sum(r.n_wires_fitted for r in results.values())
            total_found = sum(r.n_wires_found for r in results.values())
            total_failed = sum(len(r.failures) for r in results.values())

            self.main_window.log_message(
                f"Auto-fit complete: {total_fitted}/{total_found} wires fitted "
                f"across {len(results)} span(s), {total_failed} failures"
            )

            for sid, res in sorted(results.items()):
                status = f"{res.n_wires_fitted}/{res.n_wires_found} wires"
                if res.failures:
                    status += f" ({len(res.failures)} failed)"
                self.main_window.log_message(f"  {sid}: {status}")

            self._refresh_table()
            self.refresh_spans()
            self.main_window.update_status()
            self.main_window.sidebar.set_count(
                "catenary",
                sum(len(self.project.span_catenaries(s)) for s in self.project.spans),
            )

        def _on_error(msg):
            self._btn_auto.setEnabled(True)
            self._btn_auto.setText("Auto-Fit Remaining Spans")
            self.main_window.log_message(f"Auto-fit error: {msg}")

        self._auto_worker = WorkerThread(_do_auto_fit)
        self._auto_worker.finished.connect(_on_done)
        self._auto_worker.error.connect(_on_error)
        self._auto_worker.start()

    def _on_wire_selected(self, row: int, col: int, prev_row: int, prev_col: int) -> None:
        """Highlight the selected wire in both 3D viewer and 2D plot."""
        import numpy as np
        span_id = self._span_combo.currentData()
        if not span_id or row < 0:
            return
        cats = self.project.span_catenaries(span_id)
        if row >= len(cats):
            return

        selected_cat = cats[row]
        viewer = self.main_window.viewer
        corridor = self.main_window.get_corridor()
        if corridor is None:
            return

        # Re-render all catenary curves: selected = white + thick, others = dim
        from wirescope.corridor import corridor_to_world
        for ci, cat in enumerate(cats):
            n_samples = max(100, int((cat.span_end - cat.span_start) / 0.2))
            s_vals = np.linspace(cat.span_start, cat.span_end, n_samples)
            z_vals = cat.eval_z(s_vals)
            d_vals = np.full_like(s_vals, cat.d_offset)
            cat_xyz = corridor_to_world(s_vals, d_vals, z_vals, corridor)

            if ci == row:
                # Selected wire: bright white, thick
                viewer.remove_overlay(f"catenary_{cat.wire_id}")
                name = f"catenary_{cat.wire_id}"
                import pyvista as pv
                lines = np.empty(n_samples + 1, dtype=np.int64)
                lines[0] = n_samples
                lines[1:] = np.arange(n_samples)
                poly = pv.PolyData(cat_xyz)
                poly.lines = lines
                try:
                    tube = poly.tube(radius=0.15, n_sides=8)
                    viewer._plotter.add_mesh(
                        tube, color="white", name=name,
                        smooth_shading=True, opacity=1.0, pickable=False,
                    )
                except Exception:
                    viewer._plotter.add_mesh(
                        poly, color="white", line_width=5, name=name,
                        render_lines_as_tubes=True, pickable=False,
                    )
                viewer._overlay_actors[name] = True
            else:
                # Other wires: dim color
                colors = ["lime", "cyan", "magenta", "yellow", "orange",
                          "pink", "gray", "red", "blue", "green"]
                viewer.add_catenary_curve(
                    cat.wire_id, s_vals, cat_xyz,
                    color=colors[ci % len(colors)],
                )

        # Update 2D plot to show the selected wire's fit
        if self._tile_chainage is not None:
            wire_cls = self.project.config.pole.wire_class
            wire_mask = self._tile_cls == wire_cls
            wire_s = self._tile_chainage[wire_mask]
            wire_z = self._tile_height_z[wire_mask]
            wire_d = self._tile_cross_d[wire_mask]

            z_pred = selected_cat.eval_z(wire_s)
            d_mask = np.abs(wire_d - selected_cat.d_offset) < 2.0
            inlier_mask = d_mask & (np.abs(wire_z - z_pred) < self.project.config.catenary.inlier_threshold_m * 3)

            seed_s = np.array([sp[0] for sp in selected_cat.seed_points]) if selected_cat.seed_points else np.array([])
            seed_z = np.array([sp[1] for sp in selected_cat.seed_points]) if selected_cat.seed_points else np.array([])

            self.main_window.plot.plot_fit(
                wire_s, wire_z, inlier_mask,
                selected_cat.a, selected_cat.s0, selected_cat.z0,
                seed_s, seed_z,
                selected_cat.rmse, selected_cat.sag,
                self.project.config.catenary.inlier_threshold_m,
                catenary_model=selected_cat,
            )

    def _refresh_table(self) -> None:
        """Show validated catenaries for the current span."""
        span_id = self._span_combo.currentData()
        if not span_id:
            return
        cats = self.project.span_catenaries(span_id)
        self._table.setRowCount(len(cats))
        for i, cat in enumerate(cats):
            self._table.setItem(i, 0, QTableWidgetItem(str(cat.wire_id)))
            self._table.setItem(i, 1, QTableWidgetItem(f"{cat.rmse:.3f}"))
            self._table.setItem(i, 2, QTableWidgetItem(f"{cat.sag:.2f}"))
            self._table.setItem(i, 3, QTableWidgetItem(str(cat.n_inliers)))
            self._table.setItem(i, 4, QTableWidgetItem(cat.span_id))
