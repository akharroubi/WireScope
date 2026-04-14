"""Tile Card: load files, centerline, retile, navigate tiles."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFileDialog, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QSpinBox, QDoubleSpinBox, QProgressBar, QAbstractItemView,
    QMessageBox, QDialog, QDialogButtonBox, QComboBox,
)

from wirescope.gui.theme import ACCENT, SUCCESS, TEXT_DIM, WARNING


class SegmentGapDialog(QDialog):
    """Simple dialog showing gaps between centerline segments.

    The user sets a max gap threshold. Segments within the threshold
    are auto-connected. Gaps above the threshold break the centerline.
    """

    def __init__(self, segments, gaps, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Centerline Gaps")
        self.setMinimumWidth(450)
        self._accepted_max_gap = 5.0

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        total_length = sum(s.length for s in segments)
        layout.addWidget(QLabel(
            f"Found {len(segments)} segments (total {total_length:.0f} m) "
            f"with {len(gaps)} gap(s):"
        ))

        # Gap table
        self._table = QTableWidget()
        self._table.setColumnCount(3)
        self._table.setHorizontalHeaderLabels(["Between", "Gap (m)", "Status"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setRowCount(len(gaps))
        self._gaps = gaps
        for i, gap in enumerate(gaps):
            self._table.setItem(i, 0, QTableWidgetItem(
                f"Seg {i + 1} to {i + 2}"))
            self._table.setItem(i, 1, QTableWidgetItem(f"{gap:.1f}"))
        layout.addWidget(self._table)

        # Max gap threshold
        thresh_row = QHBoxLayout()
        thresh_row.addWidget(QLabel("Accept gaps up to:"))
        self._gap_spin = QDoubleSpinBox()
        self._gap_spin.setToolTip("Max gap distance to auto-connect segments")
        self._gap_spin.setRange(0.1, 500.0)
        self._gap_spin.setValue(2.0)
        self._gap_spin.setSuffix(" m")
        self._gap_spin.setSingleStep(1.0)
        self._gap_spin.valueChanged.connect(self._update_status)
        thresh_row.addWidget(self._gap_spin)
        thresh_row.addStretch()
        layout.addLayout(thresh_row)

        self._summary = QLabel("")
        layout.addWidget(self._summary)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

        self._update_status()

    def _update_status(self):
        threshold = self._gap_spin.value()
        n_ok = sum(1 for g in self._gaps if g <= threshold)
        n_too_big = len(self._gaps) - n_ok
        for i, gap in enumerate(self._gaps):
            status = QTableWidgetItem(
                "connect" if gap <= threshold else "TOO LARGE")
            if gap > threshold:
                status.setForeground(Qt.GlobalColor.red)
            else:
                status.setForeground(Qt.GlobalColor.green)
            self._table.setItem(i, 2, status)
        if n_too_big > 0:
            self._summary.setText(
                f"{n_ok} gap(s) will be connected. "
                f"{n_too_big} gap(s) exceed threshold (segments will be dropped)."
            )
        else:
            self._summary.setText(f"All {n_ok} gap(s) within threshold. Full corridor will be used.")

    def get_max_gap(self) -> float:
        return self._gap_spin.value()


class TileCard(QWidget):
    """Step 1: Data loading and tile management."""

    tile_selected = Signal(str)

    def __init__(self, project, main_window, parent=None):
        super().__init__(parent)
        self.project = project
        self.main_window = main_window
        self._laz_paths: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # -- Header -----------------------------------------------------------
        title = QLabel("Data")
        title.setProperty("cssClass", "title")
        layout.addWidget(title)

        # -- 1. Centerline (load first, creates corridors) -----------------
        cl_row = QHBoxLayout()
        self._cl_label = QLabel("No centerline")
        self._cl_label.setProperty("cssClass", "caption")
        cl_row.addWidget(self._cl_label, stretch=1)
        btn_cl = QPushButton("Load Centerline")
        btn_cl.setToolTip("Load a centerline file (GeoPackage or SHP)")
        btn_cl.clicked.connect(self._load_centerline)
        cl_row.addWidget(btn_cl)
        layout.addLayout(cl_row)

        # -- 2. Corridor selector (populated after centerline load) --------
        cor_row = QHBoxLayout()
        cor_row.addWidget(QLabel("Corridor:"))
        self._corridor_combo = QComboBox()
        self._corridor_combo.setToolTip("Select the active corridor to work on")
        self._corridor_combo.setMinimumWidth(150)
        self._corridor_combo.currentIndexChanged.connect(self._on_corridor_changed)
        cor_row.addWidget(self._corridor_combo, stretch=1)
        btn_rm_cor = QPushButton("Remove")
        btn_rm_cor.setToolTip("Delete this corridor and all its data")
        btn_rm_cor.setProperty("cssClass", "danger")
        btn_rm_cor.clicked.connect(self._remove_corridor)
        cor_row.addWidget(btn_rm_cor)
        layout.addLayout(cor_row)

        # -- 3. LAZ files --------------------------------------------------
        laz_row = QHBoxLayout()
        self._laz_label = QLabel("No files")
        self._laz_label.setProperty("cssClass", "caption")
        laz_row.addWidget(self._laz_label, stretch=1)
        btn_add = QPushButton("Add LAZ")
        btn_add.setToolTip("Add point cloud files (LAZ, LAS, COPC)")
        btn_add.clicked.connect(self._add_laz_files)
        laz_row.addWidget(btn_add)
        layout.addLayout(laz_row)

        # -- Classification codes ------------------------------------------
        cls_row = QHBoxLayout()
        cls_row.addWidget(QLabel("Classes:"))

        cls_row.addWidget(QLabel("Wire"))
        self._spin_wire_cls = QSpinBox()
        self._spin_wire_cls.setRange(0, 255)
        self._spin_wire_cls.setValue(self.project.config.pole.wire_class)
        self._spin_wire_cls.setFixedWidth(55)
        self._spin_wire_cls.setToolTip("LAS classification code for wires/conductors")
        self._spin_wire_cls.valueChanged.connect(self._on_class_changed)
        cls_row.addWidget(self._spin_wire_cls)

        cls_row.addSpacing(8)
        cls_row.addWidget(QLabel("Pole"))
        self._spin_pole_cls = QSpinBox()
        self._spin_pole_cls.setRange(0, 255)
        self._spin_pole_cls.setValue(self.project.config.pole.pole_class)
        self._spin_pole_cls.setFixedWidth(55)
        self._spin_pole_cls.setToolTip("LAS classification code for poles/towers")
        self._spin_pole_cls.valueChanged.connect(self._on_class_changed)
        cls_row.addWidget(self._spin_pole_cls)

        cls_row.addSpacing(8)
        cls_row.addWidget(QLabel("Ground"))
        self._spin_ground_cls = QSpinBox()
        self._spin_ground_cls.setRange(0, 255)
        self._spin_ground_cls.setValue(self.project.config.encroachment.ground_class)
        self._spin_ground_cls.setFixedWidth(55)
        self._spin_ground_cls.setToolTip("LAS classification code for ground")
        self._spin_ground_cls.valueChanged.connect(self._on_class_changed)
        cls_row.addWidget(self._spin_ground_cls)

        cls_row.addStretch()
        layout.addLayout(cls_row)

        # -- Retile row ----------------------------------------------------
        retile_row = QHBoxLayout()
        retile_row.addWidget(QLabel("Tile length:"))
        self._tile_length_spin = QSpinBox()
        self._tile_length_spin.setToolTip("Length of each tile along the corridor")
        self._tile_length_spin.setRange(100, 2000)
        self._tile_length_spin.setValue(500)
        self._tile_length_spin.setSuffix(" m")
        self._tile_length_spin.setFixedWidth(100)
        retile_row.addWidget(self._tile_length_spin)
        retile_row.addStretch()
        self._btn_retile = QPushButton("Retile Corridor")
        self._btn_retile.setToolTip("Split point cloud into tiles along corridor")
        self._btn_retile.setObjectName("primary")
        self._btn_retile.setEnabled(False)
        self._btn_retile.clicked.connect(self._retile)
        retile_row.addWidget(self._btn_retile)
        layout.addLayout(retile_row)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        # -- Tile table (main content) -------------------------------------
        self._table = QTableWidget()
        self._table.setColumnCount(4)
        self._table.setHorizontalHeaderLabels(["Tile", "Points", "Length", "Status"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.verticalHeader().setDefaultSectionSize(28)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.cellClicked.connect(self._on_tile_clicked)
        layout.addWidget(self._table, stretch=1)

        # -- Bottom: reset + next ------------------------------------------
        bottom = QHBoxLayout()
        btn_reset = QPushButton("Reset Project")
        btn_reset.setToolTip("Delete all data and start over")
        btn_reset.setProperty("cssClass", "danger")
        btn_reset.clicked.connect(self._reset_project)
        bottom.addWidget(btn_reset)
        bottom.addStretch()
        btn_next = QPushButton("Next \u2192")
        btn_next.setToolTip("Go to the Poles step")
        btn_next.setProperty("cssClass", "secondary")
        btn_next.clicked.connect(lambda: self.main_window.sidebar.set_step("poles"))
        bottom.addWidget(btn_next)
        layout.addLayout(bottom)

        self._refresh()

    # -- Actions -----------------------------------------------------------

    def _reset_project(self) -> None:
        reply = QMessageBox.question(
            self, "Reset Project",
            "Delete ALL corridors, tiles, poles, catenaries, and results?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        # Clean tile files for ALL corridors
        tiles_root = self.project.project_dir / "tiles"
        if tiles_root.exists():
            import shutil
            shutil.rmtree(tiles_root, ignore_errors=True)

        # Reset to single empty corridor
        self.project.corridors.clear()
        self.project._ensure_default_corridor()
        self.project._centerline_segments = None
        self.project.save()

        self._laz_paths.clear()
        self._laz_label.setText("No files")
        self._cl_label.setText("No centerline")
        self._cl_label.setStyleSheet("")
        self._update_retile_button()

        # Clear viewer and plot
        self.main_window.viewer._plotter.clear()
        self.main_window.viewer._loaded_xyz = None
        self.main_window.viewer._loaded_cls = None
        self.main_window.viewer._pick_tree = None
        self.main_window.viewer._overlay_actors.clear()
        self.main_window.plot.plot_empty_message("Project reset. Load data to begin.")
        self.main_window.invalidate_corridor_cache()

        # Reset sidebar
        for step_id in ["tiles", "poles", "catenary", "encroachment", "export"]:
            self.main_window.sidebar.set_completed(step_id, False)
            self.main_window.sidebar.set_count(step_id, 0)

        self._refresh()
        self.main_window.update_status()
        self.main_window.log_message("Project reset")
        self.main_window.log_message("Project reset")

    def _add_laz_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select LAZ/COPC files", "",
            "Point Clouds (*.laz *.las *.copc.laz);;All (*)"
        )
        if paths:
            self._laz_paths.extend(paths)
            self._laz_label.setText(f"{len(self._laz_paths)} file(s)")
            self._update_retile_button()
            self.main_window.log_message(f"Added {len(paths)} file(s)")

    def _load_centerline(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Centerline", "",
            "GeoPackage (*.gpkg);;Shapefile (*.shp);;All (*)"
        )
        if not path:
            return

        import numpy as np
        import geopandas as gpd
        from shapely.geometry import LineString, MultiLineString
        from shapely.ops import linemerge

        gdf = gpd.read_file(path)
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
            self.main_window.log_message("No line geometries found in file.")
            return

        # Try to merge connected segments
        merged = linemerge(MultiLineString(lines)) if len(lines) > 1 else lines[0]

        if merged.geom_type != "MultiLineString" or len(list(merged.geoms)) <= 1:
            # Single corridor: simple case
            self.project._centerline_segments = None
            self._save_segments_to_corridor(None)
            self.project.centerline_path = path
            self.main_window.invalidate_corridor_cache()
            self._cl_label.setText(f"\u2713 {Path(path).name}")
            self._cl_label.setStyleSheet(f"color: {SUCCESS};")
            self._update_retile_button()
            self.main_window.log_message(
                f"Centerline: {Path(path).name} ({merged.length:.0f}m)")
            return

        # Multiple disjoint segments: order by proximity, compute gaps
        segments = list(merged.geoms)
        ordered = [segments[0]]
        remaining = list(segments[1:])
        while remaining:
            last_end = np.array(ordered[-1].coords[-1][:2])
            best_idx, best_dist, flip = 0, np.inf, False
            for i, seg in enumerate(remaining):
                d_start = np.linalg.norm(last_end - np.array(seg.coords[0][:2]))
                d_end = np.linalg.norm(last_end - np.array(seg.coords[-1][:2]))
                if d_start < best_dist:
                    best_idx, best_dist, flip = i, d_start, False
                if d_end < best_dist:
                    best_idx, best_dist, flip = i, d_end, True
            seg = remaining.pop(best_idx)
            if flip:
                seg = LineString(seg.coords[::-1])
            ordered.append(seg)

        gaps = []
        for i in range(len(ordered) - 1):
            end = np.array(ordered[i].coords[-1][:2])
            start = np.array(ordered[i + 1].coords[0][:2])
            gaps.append(float(np.linalg.norm(end - start)))

        # Show gap dialog: small gaps = connect, large gaps = separate corridors
        dlg = SegmentGapDialog(ordered, gaps, self)
        if dlg.exec() != QDialog.Accepted:
            return

        max_gap = dlg.get_max_gap()

        # Group segments into corridors: split at gaps > max_gap
        corridor_groups: list[list] = [[ordered[0]]]
        for i, seg in enumerate(ordered[1:]):
            if gaps[i] <= max_gap:
                corridor_groups[-1].append(seg)
            else:
                corridor_groups.append([seg])

        if len(corridor_groups) == 1:
            # All segments connect into one corridor
            self.project._centerline_segments = corridor_groups[0]
            self._save_segments_to_corridor(corridor_groups[0])
            self.project.centerline_path = path
            self.main_window.invalidate_corridor_cache()
            total = sum(s.length for s in corridor_groups[0])
            self._cl_label.setText(f"\u2713 {Path(path).name}")
            self._cl_label.setStyleSheet(f"color: {SUCCESS};")
            self._update_retile_button()
            self.main_window.log_message(
                f"Centerline: {len(corridor_groups[0])} segments connected ({total:.0f}m)")
        else:
            # Multiple corridors detected: create one per group
            self.main_window.log_message(
                f"Found {len(corridor_groups)} separate corridors in {Path(path).name}"
            )
            for gi, group in enumerate(corridor_groups):
                total = sum(s.length for s in group)
                if gi == 0:
                    # Use the active corridor for the first group
                    c = self.project.active_corridor
                else:
                    c = self.project.add_corridor(f"Corridor {len(self.project.corridors)}")

                c.centerline_path = path
                c.name = f"Corridor {gi + 1} ({total:.0f}m)"
                # Store pre-ordered segments for this corridor
                if not hasattr(self.project, '_corridor_segments'):
                    self.project._corridor_segments = {}
                self.project._corridor_segments[c.corridor_id] = group

                self.main_window.log_message(
                    f"  {c.name}: {len(group)} segments, {total:.0f}m")

            # Set first corridor as active
            first_cid = list(self.project.corridors.keys())[0]
            self.project.set_active_corridor(first_cid)
            self.project._centerline_segments = self.project._corridor_segments.get(first_cid)

            self.main_window.invalidate_corridor_cache()
            self._cl_label.setText(f"\u2713 {Path(path).name}")
            self._cl_label.setStyleSheet(f"color: {SUCCESS};")
            self._update_retile_button()
            self._refresh_corridor_combo()
            self._refresh()

    def _on_class_changed(self) -> None:
        """Update project config when classification codes change."""
        self.project.config.pole.wire_class = self._spin_wire_cls.value()
        self.project.config.pole.pole_class = self._spin_pole_cls.value()
        self.project.config.encroachment.ground_class = self._spin_ground_cls.value()
        self.main_window.log_message(
            f"Classes: wire={self._spin_wire_cls.value()}, "
            f"pole={self._spin_pole_cls.value()}, "
            f"ground={self._spin_ground_cls.value()}"
        )

    # -- Corridor management -----------------------------------------------

    def _refresh_corridor_combo(self) -> None:
        """Populate corridor combo from project."""
        self._corridor_combo.blockSignals(True)
        self._corridor_combo.clear()
        for cid, c in sorted(self.project.corridors.items()):
            n_tiles = len(c.tiles)
            label = c.name or cid
            if n_tiles:
                label += f" ({n_tiles} tiles)"
            self._corridor_combo.addItem(label, cid)
        # Select active
        for i in range(self._corridor_combo.count()):
            if self._corridor_combo.itemData(i) == self.project.active_corridor_id:
                self._corridor_combo.setCurrentIndex(i)
                break
        self._corridor_combo.blockSignals(False)

    def _on_corridor_changed(self, index: int) -> None:
        """Switch to a different corridor."""
        cid = self._corridor_combo.itemData(index)
        if not cid or cid == self.project.active_corridor_id:
            return
        self.project.set_active_corridor(cid)
        self._load_segments_from_corridor()
        self.main_window.invalidate_corridor_cache()

        # Clear viewer
        self.main_window.viewer._plotter.clear()
        self.main_window.viewer._loaded_xyz = None
        self.main_window.viewer._loaded_cls = None
        self.main_window.viewer._overlay_actors.clear()
        self.main_window.plot.plot_empty_message(f"Switched to {self.project.active_corridor.name}")

        # Update centerline label
        if self.project.centerline_path:
            self._cl_label.setText(f"\u2713 {Path(self.project.centerline_path).name}")
            self._cl_label.setStyleSheet(f"color: {SUCCESS};")
        else:
            self._cl_label.setText("No centerline")
            self._cl_label.setStyleSheet("")

        self._laz_paths.clear()
        self._laz_label.setText("No files")
        self._update_retile_button()
        self._refresh()
        self.main_window.log_message(f"Switched to: {self.project.active_corridor.name}")

    def _save_segments_to_corridor(self, segments) -> None:
        """Persist segment coordinates in the active corridor data."""
        from shapely.geometry import LineString
        if segments:
            self.project.active_corridor.segment_coords = [
                [list(c[:2]) for c in seg.coords] for seg in segments
            ]
        else:
            self.project.active_corridor.segment_coords = []

    def _load_segments_from_corridor(self):
        """Restore segment LineStrings from persisted coordinates."""
        from shapely.geometry import LineString
        coords = self.project.active_corridor.segment_coords
        if coords:
            segments = [LineString(c) for c in coords]
            self.project._centerline_segments = segments
        else:
            self.project._centerline_segments = None

    def _remove_corridor(self) -> None:
        """Remove the active corridor from the project."""
        if len(self.project.corridors) <= 1:
            self.main_window.log_message("Cannot remove the last corridor.")
            return
        cid = self.project.active_corridor_id
        name = self.project.active_corridor.name
        reply = QMessageBox.question(
            self, "Remove Corridor",
            f"Remove '{name}' and all its tiles, poles, and wires?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        # Clean tile files
        tiles_dir = self.project.tiles_dir
        if tiles_dir.exists():
            for f in tiles_dir.glob("*.laz"):
                f.unlink()
        del self.project.corridors[cid]
        # Switch to first remaining corridor
        first = next(iter(self.project.corridors))
        self.project.set_active_corridor(first)
        self._load_segments_from_corridor()
        self.main_window.invalidate_corridor_cache()
        self.main_window.viewer._plotter.clear()
        self.main_window.viewer._loaded_xyz = None
        self.main_window.viewer._overlay_actors.clear()
        self.main_window.plot.plot_empty_message()
        self.project.save()
        self._refresh_corridor_combo()
        self._refresh()
        self.main_window.log_message(f"Removed corridor: {name}")

    def _add_corridor(self) -> None:
        """Add a new corridor to the project."""
        n = len(self.project.corridors) + 1
        c = self.project.add_corridor(f"Corridor {n}")
        self.project.set_active_corridor(c.corridor_id)
        self.main_window.invalidate_corridor_cache()

        # Clear viewer
        self.main_window.viewer._plotter.clear()
        self.main_window.viewer._loaded_xyz = None
        self.main_window.viewer._loaded_cls = None
        self.main_window.viewer._overlay_actors.clear()
        self.main_window.plot.plot_empty_message(f"New corridor: {c.name}")

        self._cl_label.setText("No centerline")
        self._cl_label.setStyleSheet("")
        self._laz_paths.clear()
        self._laz_label.setText("No files")
        self._update_retile_button()
        self._refresh_corridor_combo()
        self._refresh()
        self.main_window.log_message(f"Added corridor: {c.name}")

    def _update_retile_button(self) -> None:
        self._btn_retile.setEnabled(
            len(self._laz_paths) > 0 and bool(self.project.centerline_path)
        )

    def _retile(self) -> None:
        from wirescope.gui.workers import WorkerThread
        from wirescope.corridor import load_centerline, corridor_mask
        from wirescope.tile_manager import retile_corridor

        self._btn_retile.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self.main_window.log_message("Retiling...")

        tile_length = self._tile_length_spin.value()
        cl_path = self.project.centerline_path
        laz_paths = list(self._laz_paths)
        out_dir = str(self.project.tiles_dir)
        buffer_dist = self.project.config.corridor.buffer_distance_m
        overlap = self.project.config.tile.tile_overlap_m

        # Define worker function before creating thread to avoid race condition
        def _do():
            corridor = load_centerline(cl_path, self.project.config.corridor.densify_step_m)
            self.main_window._corridor_cache = corridor
            def _prog(pct, msg):
                self._retile_worker.progress.emit(float(pct), msg)
            return retile_corridor(
                laz_paths, None, None, tile_length, overlap, out_dir,
                progress_callback=_prog,
                corridor=corridor,
                buffer_distance=buffer_dist,
            )

        self._retile_worker = WorkerThread(_do)
        self._retile_worker.progress.connect(lambda pct, msg: self._progress.setValue(int(pct)))
        self._retile_worker.finished.connect(self._on_retile_done)
        self._retile_worker.error.connect(self._on_retile_error)
        self._retile_worker.start()

    def _on_retile_done(self, tiles) -> None:
        self.project.tiles = tiles
        self.project.save()
        self._progress.setVisible(False)
        self._btn_retile.setEnabled(True)
        self.main_window.log_message(f"Retiled: {len(tiles)} tiles")
        self.main_window.sidebar.set_completed("tiles", True)
        self._refresh()

    def _on_retile_error(self, msg) -> None:
        self._progress.setVisible(False)
        self._btn_retile.setEnabled(True)
        self.main_window.log_message(f"Retile failed: {msg}")

    def _on_tile_clicked(self, row, col) -> None:
        item = self._table.item(row, 0)
        if item:
            self.tile_selected.emit(item.text())

    def _refresh(self) -> None:
        self._refresh_corridor_combo()
        tiles = sorted(self.project.tiles.values(), key=lambda t: t.chainage_start)
        self._table.setRowCount(len(tiles))
        for i, tile in enumerate(tiles):
            self._table.setItem(i, 0, QTableWidgetItem(tile.tile_id))
            self._table.setItem(i, 1, QTableWidgetItem(f"{tile.n_points:,}"))
            self._table.setItem(i, 2, QTableWidgetItem(f"{tile.chainage_end - tile.chainage_start:.0f}m"))
            status = QTableWidgetItem(tile.state)
            if tile.state != "raw":
                status.setForeground(Qt.GlobalColor.green)
            self._table.setItem(i, 3, status)
        if self.project.centerline_path:
            self._cl_label.setText(f"\u2713 {Path(self.project.centerline_path).name}")
            self._cl_label.setStyleSheet(f"color: {SUCCESS};")
        self.main_window.update_status()
