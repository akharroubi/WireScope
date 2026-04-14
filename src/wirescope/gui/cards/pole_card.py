"""Pole Card: detect, validate, confirm/reject poles."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QHBoxLayout,
    QAbstractItemView, QComboBox, QDoubleSpinBox, QSpinBox,
    QDialog, QDialogButtonBox, QGridLayout,
)

from wirescope.gui.theme import SUCCESS, DANGER, TEXT_DIM, BG_MEDIUM, BORDER


class PoleCard(QWidget):
    """Step 2: Pole detection and validation."""

    def __init__(self, project, main_window, parent=None):
        super().__init__(parent)
        self.project = project
        self.main_window = main_window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # -- Header: title + tile selector ---------------------------------
        header = QHBoxLayout()
        title = QLabel("Poles")
        title.setProperty("cssClass", "title")
        header.addWidget(title)
        header.addStretch()
        header.addWidget(QLabel("Tile:"))
        self._tile_combo = QComboBox()
        self._tile_combo.setToolTip("Choose a tile to view and detect poles")
        self._tile_combo.setMinimumWidth(180)
        self._tile_combo.currentTextChanged.connect(self._on_tile_selected)
        header.addWidget(self._tile_combo)
        layout.addLayout(header)

        # -- Action row: detect + settings + confirm/reject ----------------
        actions = QHBoxLayout()

        btn_settings = QPushButton("\u2699")
        btn_settings.setFixedSize(32, 32)
        btn_settings.setToolTip("Detection parameters")
        btn_settings.clicked.connect(self._show_params_dialog)
        actions.addWidget(btn_settings)

        self._btn_detect = QPushButton("Detect Poles")
        self._btn_detect.setToolTip("Auto-detect poles in all tiles")
        self._btn_detect.setObjectName("primary")
        self._btn_detect.clicked.connect(self._detect_poles)
        actions.addWidget(self._btn_detect)

        actions.addStretch()

        self._btn_confirm = QPushButton("\u2713 Confirm")
        self._btn_confirm.setToolTip("Mark selected pole as confirmed")
        self._btn_confirm.setProperty("cssClass", "success")
        self._btn_confirm.clicked.connect(self._confirm_selected)
        actions.addWidget(self._btn_confirm)

        self._btn_reject = QPushButton("\u2717 Reject")
        self._btn_reject.setToolTip("Mark selected pole as rejected")
        self._btn_reject.setProperty("cssClass", "danger")
        self._btn_reject.clicked.connect(self._reject_selected)
        actions.addWidget(self._btn_reject)

        self._btn_zoom = QPushButton("Zoom")
        self._btn_zoom.setToolTip("Zoom the 3D viewer to the selected pole")
        self._btn_zoom.clicked.connect(self._zoom_to_selected)
        actions.addWidget(self._btn_zoom)

        self._btn_add = QPushButton("+ Add")
        self._btn_add.setToolTip("Manually add a pole by clicking the viewer")
        self._btn_add.setProperty("cssClass", "secondary")
        self._btn_add.clicked.connect(self._start_add_pole)
        actions.addWidget(self._btn_add)
        layout.addLayout(actions)

        # -- Table (main content, takes most space) ------------------------
        self._table = QTableWidget()
        self._table.setColumnCount(5)
        self._table.setHorizontalHeaderLabels(["ID", "Height", "Wires", "Chainage", "Status"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.verticalHeader().setDefaultSectionSize(26)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.cellDoubleClicked.connect(self._on_pole_double_clicked)
        layout.addWidget(self._table, stretch=1)

        # -- Bottom: build spans + next -----------------------------------
        bottom = QHBoxLayout()
        self._btn_build = QPushButton("Build Spans")
        self._btn_build.setToolTip("Create wire spans between confirmed poles")
        self._btn_build.setObjectName("primary")
        self._btn_build.clicked.connect(self._build_spans)
        bottom.addWidget(self._btn_build)
        bottom.addStretch()
        self._metric = QLabel("")
        self._metric.setProperty("cssClass", "caption")
        bottom.addWidget(self._metric)
        bottom.addStretch()
        btn_next = QPushButton("Next \u2192")
        btn_next.setToolTip("Go to the Catenary Fitting step")
        btn_next.setProperty("cssClass", "secondary")
        btn_next.clicked.connect(lambda: self.main_window.sidebar.set_step("catenary"))
        bottom.addWidget(btn_next)
        layout.addLayout(bottom)

        # -- Build params dialog -------------------------------------------
        self._build_params_dialog()
        self._refresh()

    # -- Params dialog (popup) ---------------------------------------------

    def _build_params_dialog(self) -> None:
        cfg = self.project.config.pole
        self._params_dialog = QDialog(self)
        self._params_dialog.setWindowTitle("Pole Detection Parameters")
        self._params_dialog.setMinimumWidth(400)
        dlg = QVBoxLayout(self._params_dialog)
        dlg.setSpacing(10)
        dlg.setContentsMargins(16, 16, 16, 16)
        g = QGridLayout()
        g.setSpacing(8)

        def _row(r, label, spin, tip):
            l = QLabel(label)
            l.setToolTip(tip)
            g.addWidget(l, r, 0)
            spin.setToolTip(tip)
            g.addWidget(spin, r, 1)

        self._spin_pole_class = QSpinBox(); self._spin_pole_class.setRange(0,255); self._spin_pole_class.setValue(cfg.pole_class)
        _row(0, "Pole class", self._spin_pole_class, "Classification code for poles")
        self._spin_wire_class = QSpinBox(); self._spin_wire_class.setRange(0,255); self._spin_wire_class.setValue(cfg.wire_class)
        _row(1, "Wire class", self._spin_wire_class, "Classification code for wires")
        self._spin_conn_radius = QDoubleSpinBox(); self._spin_conn_radius.setRange(0.5,10); self._spin_conn_radius.setValue(cfg.connectivity_radius_m); self._spin_conn_radius.setSingleStep(0.5)
        _row(2, "Connectivity radius (m)", self._spin_conn_radius, "Max XY distance to link points")
        self._spin_min_pts = QSpinBox(); self._spin_min_pts.setRange(1,500); self._spin_min_pts.setValue(cfg.min_points)
        _row(3, "Min points", self._spin_min_pts, "Min points per cluster")
        self._spin_min_h = QDoubleSpinBox(); self._spin_min_h.setRange(0.5,30); self._spin_min_h.setValue(cfg.min_height_m); self._spin_min_h.setSingleStep(0.5)
        _row(4, "Min height (m)", self._spin_min_h, "Min vertical extent")
        self._spin_max_h = QDoubleSpinBox(); self._spin_max_h.setRange(5,100); self._spin_max_h.setValue(cfg.max_height_m); self._spin_max_h.setSingleStep(5)
        _row(5, "Max height (m)", self._spin_max_h, "Max vertical extent")
        self._spin_spread = QDoubleSpinBox(); self._spin_spread.setRange(0.5,20); self._spin_spread.setValue(cfg.max_xy_spread_m); self._spin_spread.setSingleStep(0.5)
        _row(6, "Max XY spread (m)", self._spin_spread, "Max std dev of XY (wide=tree)")
        self._spin_wire_radius = QDoubleSpinBox(); self._spin_wire_radius.setRange(1,50); self._spin_wire_radius.setValue(cfg.wire_proximity_radius_m); self._spin_wire_radius.setSingleStep(1)
        _row(7, "Wire search radius (m)", self._spin_wire_radius, "Search for nearby wires")
        dlg.addLayout(g)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._params_dialog.accept)
        bb.rejected.connect(self._params_dialog.reject)
        dlg.addWidget(bb)

    def _show_params_dialog(self) -> None:
        # Sync dialog spinboxes with current config (may have been changed in Step 1)
        cfg = self.project.config.pole
        self._spin_pole_class.setValue(cfg.pole_class)
        self._spin_wire_class.setValue(cfg.wire_class)
        self._spin_conn_radius.setValue(cfg.connectivity_radius_m)
        self._spin_min_pts.setValue(cfg.min_points)
        self._spin_min_h.setValue(cfg.min_height_m)
        self._spin_max_h.setValue(cfg.max_height_m)
        self._spin_spread.setValue(cfg.max_xy_spread_m)
        self._spin_wire_radius.setValue(cfg.wire_proximity_radius_m)

        if self._params_dialog.exec() == QDialog.Accepted:
            from wirescope.config import PoleConfig
            self.project.config.pole = PoleConfig(
                pole_class=self._spin_pole_class.value(), wire_class=self._spin_wire_class.value(),
                connectivity_radius_m=self._spin_conn_radius.value(), min_points=self._spin_min_pts.value(),
                min_height_m=self._spin_min_h.value(), max_height_m=self._spin_max_h.value(),
                max_xy_spread_m=self._spin_spread.value(), wire_proximity_radius_m=self._spin_wire_radius.value(),
            )
            self.main_window.log_message("Parameters updated")

    # -- Add pole interactively --------------------------------------------

    def _start_add_pole(self) -> None:
        viewer = self.main_window.viewer
        if viewer._loaded_xyz is None:
            self.main_window.log_message("Load a tile first.")
            return
        self._btn_add.setText("Click viewer...")
        self._btn_add.setEnabled(False)
        self.main_window.log_message("Click on the point cloud to place a pole.")
        viewer.enable_picking(self._on_add_pole_picked)

    def _on_add_pole_picked(self, xyz: list[float]) -> None:
        import numpy as np
        from wirescope.project import PoleCandidate
        from wirescope.corridor import load_centerline, project_to_corridor

        self.main_window.viewer.disable_picking()
        self._btn_add.setText("+ Add")
        self._btn_add.setEnabled(True)

        x, y, z = xyz
        loaded = self.main_window.viewer._loaded_xyz
        if loaded is not None:
            dists = np.sqrt((loaded[:,0]-x)**2 + (loaded[:,1]-y)**2)
            nearby = dists < 3.0
            if nearby.sum() > 0:
                z_base, z_top = float(loaded[nearby,2].min()), float(loaded[nearby,2].max())
            else:
                z_base, z_top = z-2, z+2
        else:
            z_base, z_top = z-2, z+2

        chainage = 0.0
        if self.project.centerline_path:
            try:
                cor = load_centerline(self.project.centerline_path, self.project.config.corridor.densify_step_m)
                s, _, _ = project_to_corridor(np.array([[x,y,z]]), cor)
                chainage = float(s[0])
            except Exception: pass

        pid = max(self.project.poles.keys(), default=-1) + 1
        self.project.poles[pid] = PoleCandidate(
            pole_id=pid, x=x, y=y, z_base=z_base, z_top=z_top,
            height=z_top-z_base, n_points=0, has_nearby_wires=True,
            status="user_added", chainage=chainage,
        )
        self.project.save()
        self.main_window.log_message(f"Added pole {pid}")
        self._refresh()
        self._show_poles_on_current_tile()

    # -- Tile navigation ---------------------------------------------------

    def _on_tile_selected(self, text: str) -> None:
        if not text:
            return
        tile_id = text.split(" ")[0]
        if tile_id in self.project.tiles:
            self.main_window.load_tile_in_viewer(tile_id)

    # -- Pole table actions ------------------------------------------------

    def _confirm_selected(self) -> None:
        for item in self._table.selectedItems():
            r = item.row()
            pid = self._table.item(r, 0)
            if pid:
                p = self.project.poles.get(int(pid.text()))
                if p: p.status = "confirmed"
        self._refresh()
        self._show_poles_on_current_tile()

    def _reject_selected(self) -> None:
        for item in self._table.selectedItems():
            r = item.row()
            pid = self._table.item(r, 0)
            if pid:
                p = self.project.poles.get(int(pid.text()))
                if p: p.status = "rejected"
        self._refresh()
        self._show_poles_on_current_tile()

    def _show_poles_on_current_tile(self) -> None:
        viewer = self.main_window.viewer
        if viewer._loaded_xyz is None:
            return
        xyz = viewer._loaded_xyz
        xmin, ymin = xyz[:,0].min(), xyz[:,1].min()
        xmax, ymax = xyz[:,0].max(), xyz[:,1].max()
        poles = [p for p in self.project.poles.values()
                 if p.status != "rejected" and xmin-5<=p.x<=xmax+5 and ymin-5<=p.y<=ymax+5]
        viewer.add_pole_markers(poles, confirmed_only=False)

    def _find_tile_for_pole(self, pole):
        for tid, t in self.project.tiles.items():
            if t.xmin-5<=pole.x<=t.xmax+5 and t.ymin-5<=pole.y<=t.ymax+5:
                return tid
        return None

    def _navigate_to_pole(self, pole_id: int) -> None:
        pole = self.project.poles.get(pole_id)
        if not pole: return
        tid = self._find_tile_for_pole(pole)
        if not tid: return
        from wirescope.tile_manager import load_tile_points
        from wirescope.gui.workers import WorkerThread
        tile = self.project.tiles[tid]
        def _load(): return load_tile_points(tile)
        def _done(data):
            self.main_window.viewer.load_points(data["xyz"], data.get("classification"))
            self._show_poles_on_current_tile()
            self.main_window.viewer.zoom_to_pole(pole)
        self._nav_worker = WorkerThread(_load)
        self._nav_worker.finished.connect(_done)
        self._nav_worker.error.connect(lambda m: self.main_window.log_message(f"Load failed: {m}"))
        self._nav_worker.start()

    def _zoom_to_selected(self) -> None:
        rows = set(i.row() for i in self._table.selectedItems())
        if not rows: return
        pid = self._table.item(min(rows), 0)
        if pid: self._navigate_to_pole(int(pid.text()))

    def _on_pole_double_clicked(self, row, col) -> None:
        pid = self._table.item(row, 0)
        if pid: self._navigate_to_pole(int(pid.text()))

    def _build_spans(self) -> None:
        self.project.build_spans()
        self.main_window.log_message(f"Built {len(self.project.spans)} spans")
        self.main_window.update_status()

    # -- Detect poles ------------------------------------------------------

    def _detect_poles(self) -> None:
        from wirescope.gui.workers import WorkerThread
        from wirescope.poles import detect_poles
        from wirescope.corridor import load_centerline, project_to_corridor, compute_hag
        from wirescope.tile_manager import load_tile_points

        if not self.project.tiles:
            self.main_window.log_message("No tiles. Go to Tiles step first.")
            return
        if not self.project.centerline_path:
            self.main_window.log_message("No centerline loaded.")
            return

        import time as _time
        self._detect_t0 = _time.time()
        self._btn_detect.setEnabled(False)
        self.main_window.log_message("Detecting poles...")
        config = self.project.config.pole

        def _do():
            import numpy as np
            corridor = load_centerline(self.project.centerline_path, self.project.config.corridor.densify_step_m)
            def chainage_fn(xyz):
                s, _, _ = project_to_corridor(xyz, corridor)
                return s
            all_xyz, all_cls, all_hag = [], [], []
            for tile in self.project.tiles.values():
                data = load_tile_points(tile)
                hag = compute_hag(data["xyz"], data["classification"], self.project.config.corridor.ground_grid_size_m, ground_class=self.project.config.encroachment.ground_class)
                keep = (data["classification"]==config.pole_class)|(data["classification"]==config.wire_class)
                all_xyz.append(data["xyz"][keep])
                all_cls.append(data["classification"][keep])
                all_hag.append(hag[keep])
            return detect_poles(np.vstack(all_xyz), np.concatenate(all_cls), np.concatenate(all_hag), chainage_fn, config)

        def _done(candidates):
            self.project.poles = {c.pole_id: c for c in candidates}
            self.project.save()
            self._btn_detect.setEnabled(True)
            nc = sum(1 for c in candidates if c.status=="confirmed")
            nr = sum(1 for c in candidates if c.status=="auto")
            import time as _time
            elapsed = _time.time() - self._detect_t0
            self.main_window.log_message(
                f"{len(candidates)} poles ({nc} confirmed, {nr} review) in {elapsed:.1f}s"
            )
            self._refresh()
            self._show_poles_on_current_tile()

        def _err(msg):
            self._btn_detect.setEnabled(True)
            self.main_window.log_message(f"Detection failed: {msg}")

        self._worker = WorkerThread(_do)
        self._worker.finished.connect(_done)
        self._worker.error.connect(_err)
        self._worker.start()

    # -- Refresh -----------------------------------------------------------

    def _refresh(self) -> None:
        poles = sorted(self.project.poles.values(), key=lambda p: p.chainage)
        confirmed = [p for p in poles if p.status != "rejected"]
        self._metric.setText(f"{len(confirmed)} poles confirmed  \u2022  {len(self.project.spans)} spans")

        # Tile combo
        self._tile_combo.blockSignals(True)
        cur = self._tile_combo.currentText()
        self._tile_combo.clear()
        for tid, t in sorted(self.project.tiles.items()):
            np_ = sum(1 for p in confirmed if t.xmin-5<=p.x<=t.xmax+5 and t.ymin-5<=p.y<=t.ymax+5)
            self._tile_combo.addItem(f"{tid}  ({t.n_points:,} pts, {np_} poles)")
        idx = self._tile_combo.findText(cur)
        if idx >= 0: self._tile_combo.setCurrentIndex(idx)
        self._tile_combo.blockSignals(False)

        # Table
        self._table.setRowCount(len(poles))
        for i, p in enumerate(poles):
            self._table.setItem(i, 0, QTableWidgetItem(str(p.pole_id)))
            self._table.setItem(i, 1, QTableWidgetItem(f"{p.height:.1f}m"))
            self._table.setItem(i, 2, QTableWidgetItem("\u2713" if p.has_nearby_wires else "\u2717"))
            self._table.setItem(i, 3, QTableWidgetItem(f"{p.chainage:.0f}m"))
            st = QTableWidgetItem(p.status)
            if p.status == "confirmed": st.setForeground(Qt.GlobalColor.green)
            elif p.status == "rejected": st.setForeground(Qt.GlobalColor.red)
            elif p.status == "user_added": st.setForeground(Qt.GlobalColor.cyan)
            self._table.setItem(i, 4, st)
        self.main_window.update_status()
