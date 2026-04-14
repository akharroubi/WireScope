"""Encroachment Card: compute vegetation clearance, risk table, go-to-worst."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QDoubleSpinBox,
    QAbstractItemView,
)

from wirescope.gui.theme import DANGER, WARNING, SUCCESS


class EncroachmentCard(QWidget):
    """Step 4: Vegetation encroachment analysis."""

    def __init__(self, project, main_window, parent=None):
        super().__init__(parent)
        self.project = project
        self.main_window = main_window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        title = QLabel("Encroachment")
        title.setProperty("cssClass", "title")
        layout.addWidget(title)

        subtitle = QLabel(
            "Compute distance from vegetation to fitted wires "
            "and classify risk levels."
        )
        subtitle.setProperty("cssClass", "caption")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # -- Thresholds -----------------------------------------------------
        thresh_row = QHBoxLayout()
        thresh_row.addWidget(QLabel("Critical (m):"))
        self._critical_spin = QDoubleSpinBox()
        self._critical_spin.setToolTip("Distance below which vegetation is critical")
        self._critical_spin.setRange(0.5, 20.0)
        self._critical_spin.setValue(3.0)
        self._critical_spin.setSingleStep(0.5)
        thresh_row.addWidget(self._critical_spin)

        thresh_row.addSpacing(16)
        thresh_row.addWidget(QLabel("Warning (m):"))
        self._warning_spin = QDoubleSpinBox()
        self._warning_spin.setToolTip("Distance below which vegetation is a warning")
        self._warning_spin.setRange(1.0, 30.0)
        self._warning_spin.setValue(5.0)
        self._warning_spin.setSingleStep(0.5)
        thresh_row.addWidget(self._warning_spin)

        thresh_row.addStretch()
        self._btn_compute = QPushButton("Compute Encroachment")
        self._btn_compute.setToolTip("Measure vegetation clearance to all wires")
        self._btn_compute.clicked.connect(self._compute)
        thresh_row.addWidget(self._btn_compute)
        layout.addLayout(thresh_row)

        # -- Metrics --------------------------------------------------------
        metrics_row = QHBoxLayout()

        self._metric_critical = QLabel("0")
        self._metric_critical.setProperty("cssClass", "metric")
        self._metric_critical.setStyleSheet(f"color: {DANGER};")
        metrics_row.addWidget(self._metric_critical)
        metrics_row.addWidget(QLabel("critical"))
        metrics_row.addSpacing(24)

        self._metric_warning = QLabel("0")
        self._metric_warning.setProperty("cssClass", "metric")
        self._metric_warning.setStyleSheet(f"color: {WARNING};")
        metrics_row.addWidget(self._metric_warning)
        metrics_row.addWidget(QLabel("warning"))
        metrics_row.addSpacing(24)

        self._metric_min = QLabel("-")
        self._metric_min.setProperty("cssClass", "metric")
        metrics_row.addWidget(self._metric_min)
        metrics_row.addWidget(QLabel("min clearance (m)"))

        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # -- Results table --------------------------------------------------
        self._table = QTableWidget()
        self._table.setColumnCount(5)
        self._table.setHorizontalHeaderLabels([
            "Span", "Min Clearance (m)", "Critical", "Warning", "Safe"
        ])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSortingEnabled(True)
        self._table.cellClicked.connect(self._on_span_clicked)
        layout.addWidget(self._table, stretch=1)

        # -- Go to worst + next step ----------------------------------------
        bottom_row = QHBoxLayout()
        self._btn_worst = QPushButton("Go to Worst Location")
        self._btn_worst.setToolTip("Jump to the closest vegetation point")
        self._btn_worst.setProperty("cssClass", "danger")
        self._btn_worst.clicked.connect(self._go_to_worst)
        bottom_row.addWidget(self._btn_worst)
        bottom_row.addStretch()
        btn_next = QPushButton("Next Step \u2192")
        btn_next.setToolTip("Go to the Export step")
        btn_next.setProperty("cssClass", "secondary")
        btn_next.clicked.connect(lambda: self.main_window.sidebar.set_step("export"))
        bottom_row.addWidget(btn_next)
        layout.addLayout(bottom_row)

    def _compute(self) -> None:
        """Run encroachment analysis for all spans with validated catenaries."""
        from wirescope.gui.workers import WorkerThread
        from wirescope.encroachment import compute_encroachment
        from wirescope.corridor import project_to_corridor, compute_hag
        from wirescope.tile_manager import load_tile_points
        import numpy as np

        # Find spans with validated catenaries
        spans_with_cats = [
            sid for sid in self.project.spans
            if self.project.span_catenaries(sid)
        ]
        if not spans_with_cats:
            self.main_window.log_message("No validated catenaries. Fit wires first.")
            return

        self._btn_compute.setEnabled(False)
        self.main_window.log_message(
            f"Computing encroachment for {len(spans_with_cats)} span(s)..."
        )

        critical_dist = self._critical_spin.value()
        warning_dist = self._warning_spin.value()
        config = self.project.config

        corridor = self.main_window.get_corridor()
        import logging as _log

        def _do_compute():
            tiles = self.project.tiles
            results = {}
            per_span_risk = {}
            log_msgs = []
            n_total = len(spans_with_cats)

            for si, sid in enumerate(spans_with_cats):
                span = self.project.spans[sid]
                cats = self.project.span_catenaries(sid)
                log_msgs.append(
                    f"Encroachment {si+1}/{n_total}: {sid} ({len(cats)} wires)..."
                )

                span_xyz, span_cls = [], []
                for tile in tiles.values():
                    if tile.chainage_end < span.chainage_start - 10:
                        continue
                    if tile.chainage_start > span.chainage_end + 10:
                        continue
                    data = load_tile_points(tile)
                    span_xyz.append(data["xyz"])
                    span_cls.append(data["classification"])

                if not span_xyz:
                    log_msgs.append(f"  {sid}: no tile data")
                    continue

                xyz = np.vstack(span_xyz)
                cls = np.concatenate(span_cls)
                hag = compute_hag(xyz, cls, config.corridor.ground_grid_size_m,
                                  ground_class=config.encroachment.ground_class)
                ch_s, cross_d, height_z = project_to_corridor(xyz, corridor)

                result = compute_encroachment(
                    xyz, cls, hag, ch_s, cross_d, height_z,
                    cats, sid,
                    wire_class=config.pole.wire_class,
                    pole_class=config.pole.pole_class,
                    ground_class=config.encroachment.ground_class,
                    critical_distance=critical_dist,
                    warning_distance=warning_dist,
                    min_veg_hag=config.encroachment.min_veg_hag_m,
                )
                results[sid] = result.stats

                log_msgs.append(
                    f"  {sid}: {result.stats.n_critical} critical, "
                    f"{result.stats.n_warning} warning, "
                    f"min clearance {result.stats.min_clearance:.2f}m"
                )

                if len(result.veg_xyz) > 0:
                    per_span_risk[sid] = (result.veg_xyz, result.risk_level)

            return results, per_span_risk, log_msgs

        def _on_done(result):
            stats_dict, per_span_risk, log_msgs = result

            # Display per-span progress logs
            for msg in log_msgs:
                self.main_window.log_message(msg)

            self.project.encroachment = stats_dict
            self.project.save()
            self._btn_compute.setEnabled(True)

            # Store per-span risk data for selective display
            self._per_span_risk = per_span_risk
            # Also build combined for backward compat
            if per_span_risk:
                all_xyz = np.vstack([v[0] for v in per_span_risk.values()])
                all_lvl = np.concatenate([v[1] for v in per_span_risk.values()])
                self._risk_xyz = all_xyz
                self._risk_levels = all_lvl
            else:
                self._risk_xyz = np.empty((0, 3))
                self._risk_levels = np.array([], dtype=np.int32)

            total_crit = sum(s.n_critical for s in stats_dict.values())
            total_warn = sum(s.n_warning for s in stats_dict.values())
            self.main_window.log_message(
                f"Encroachment done: {total_crit} critical, {total_warn} warning. "
                f"Click a span in the table to view its risk points."
            )
            self.main_window.sidebar.set_completed("encroachment", True)
            self._refresh()
            self.main_window.update_status()

            # Auto-show the worst span
            if stats_dict:
                worst = min(stats_dict.values(), key=lambda s: s.min_clearance)
                self._show_span_risk(worst.span_id)

        def _on_error(msg):
            self._btn_compute.setEnabled(True)
            self.main_window.log_message(f"Encroachment failed: {msg}")

        self._worker = WorkerThread(_do_compute)
        self._worker.finished.connect(_on_done)
        self._worker.error.connect(_on_error)
        self._worker.start()

    def _on_span_clicked(self, row: int, col: int) -> None:
        """When user clicks a span in the table, load its tile and show risk."""
        item = self._table.item(row, 0)
        if item:
            span_id = item.text()
            self._show_span_risk(span_id)

    def _show_span_risk(self, span_id: str) -> None:
        """Load the tile for a span and show its risk overlay after tile loads."""
        span = self.project.spans.get(span_id)
        if not span:
            return

        per_span = getattr(self, '_per_span_risk', {})
        risk_data = per_span.get(span_id)

        # Find the tile covering this span
        target_tile = None
        for tile in self.project.tiles.values():
            if tile.chainage_start <= span.chainage_start <= tile.chainage_end:
                target_tile = tile
                break

        if not target_tile:
            return

        from wirescope.tile_manager import load_tile_points
        from wirescope.gui.workers import WorkerThread

        self.main_window.log_message(f"Loading {target_tile.tile_id} for {span_id}...")

        def _load():
            return load_tile_points(target_tile)

        def _on_loaded(data):
            self.main_window.viewer.load_points(data["xyz"], data.get("classification"))

            # Show risk overlay AFTER the tile is loaded
            if risk_data is not None:
                risk_xyz, risk_levels = risk_data
                self.main_window.viewer.color_by_risk(risk_xyz, risk_levels)

            stats = self.project.encroachment.get(span_id)
            if stats:
                self.main_window.log_message(
                    f"{span_id}: {stats.n_critical} critical, {stats.n_warning} warning, "
                    f"min clearance {stats.min_clearance:.2f}m"
                )

        self._risk_load_worker = WorkerThread(_load)
        self._risk_load_worker.finished.connect(_on_loaded)
        self._risk_load_worker.error.connect(
            lambda msg: self.main_window.log_message(f"Load failed: {msg}")
        )
        self._risk_load_worker.start()

    def _go_to_worst(self) -> None:
        """Navigate viewer to the span with the worst clearance."""
        if not self.project.encroachment:
            return
        worst = min(
            self.project.encroachment.values(),
            key=lambda s: s.min_clearance,
        )
        self._show_span_risk(worst.span_id)

    def _refresh(self) -> None:
        results = sorted(self.project.encroachment.values(), key=lambda r: r.min_clearance)
        total_crit = sum(r.n_critical for r in results)
        total_warn = sum(r.n_warning for r in results)
        min_cl = min((r.min_clearance for r in results), default=999)

        self._metric_critical.setText(str(total_crit))
        self._metric_warning.setText(str(total_warn))
        self._metric_min.setText(f"{min_cl:.2f}" if min_cl < 999 else "-")

        # If stats exist but 3D visualization is not loaded, notify user
        has_stats = len(results) > 0
        has_viz = hasattr(self, '_risk_xyz') and len(getattr(self, '_risk_xyz', [])) > 0
        if has_stats and not has_viz:
            self.main_window.log_message(
                "Encroachment stats loaded from previous session. "
                "Click 'Compute Encroachment' to refresh the 3D visualization."
            )

        self._table.setRowCount(len(results))
        for i, r in enumerate(results):
            self._table.setItem(i, 0, QTableWidgetItem(r.span_id))
            cl_item = QTableWidgetItem(f"{r.min_clearance:.2f}")
            if r.min_clearance < self._critical_spin.value():
                cl_item.setForeground(Qt.GlobalColor.red)
            self._table.setItem(i, 1, cl_item)
            self._table.setItem(i, 2, QTableWidgetItem(str(r.n_critical)))
            self._table.setItem(i, 3, QTableWidgetItem(str(r.n_warning)))
            self._table.setItem(i, 4, QTableWidgetItem(str(r.n_safe)))
