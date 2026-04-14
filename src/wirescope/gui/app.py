"""WireScope main application window — pdal_qt_vw style layout."""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QSplitter, QLabel, QStackedWidget, QStatusBar, QFrame,
    QFileDialog, QMessageBox, QTextEdit, QPushButton,
)

from wirescope.config import ProjectConfig
from wirescope.project import WireProject
from wirescope.gui.theme import (
    build_stylesheet, BG_DARKEST, BG_DARK, BG_MEDIUM, BORDER,
    TEXT, TEXT_DIM, TEXT_BRIGHT, FONT_FAMILY, FONT_SIZE, ACCENT,
)
from wirescope.gui.step_sidebar import StepSidebar
from wirescope.gui.cards.tile_card import TileCard
from wirescope.gui.cards.pole_card import PoleCard
from wirescope.gui.cards.catenary_card import CatenaryCard
from wirescope.gui.cards.encroachment_card import EncroachmentCard
from wirescope.gui.cards.export_card import ExportCard

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """WireScope main window — pdal_qt_vw style.

    +-------+---------------------------+--------------------+
    |       |                           |                    |
    | STEPS |      3D VIEWER            |   STEP CONTROLS    |
    |       |                           |   (card panel)     |
    |       |                           |                    |
    |       +---------------------------+                    |
    |       |     2D PLOT               |                    |
    |       |                           +--------------------+
    |       |                           |   LOG              |
    +-------+---------------------------+--------------------+
    """

    def __init__(self, project: WireProject):
        super().__init__()
        self.project = project
        self._corridor_cache = None  # cached CorridorSystem
        self.setWindowTitle("WireScope")
        self.setMinimumSize(1200, 700)
        self.resize(1600, 900)
        self.showMaximized()

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # -- Left: Step sidebar (72px) --------------------------------------
        self.sidebar = StepSidebar()
        self.sidebar.step_changed.connect(self._on_step_changed)
        root.addWidget(self.sidebar)

        # -- Center + Right: horizontal splitter ----------------------------
        main_hsplit = QSplitter(Qt.Horizontal)
        main_hsplit.setHandleWidth(2)
        root.addWidget(main_hsplit, stretch=1)

        # Center: viewer (top) + plot (bottom) — vertical splitter
        center_vsplit = QSplitter(Qt.Vertical)
        center_vsplit.setHandleWidth(2)

        from wirescope.gui.viewer_3d import PointCloudViewer
        self.viewer = PointCloudViewer()
        center_vsplit.addWidget(self.viewer)

        from wirescope.gui.plot_2d import CatenaryPlotWidget
        self.plot = CatenaryPlotWidget()
        self.plot.plot_empty_message()
        center_vsplit.addWidget(self.plot)

        center_vsplit.setSizes([600, 250])
        main_hsplit.addWidget(center_vsplit)

        # Right: cards (top) + log (bottom) — vertical splitter
        right_vsplit = QSplitter(Qt.Vertical)
        right_vsplit.setHandleWidth(2)

        self._card_stack = QStackedWidget()
        self._cards: dict[str, QWidget] = {}
        right_vsplit.addWidget(self._card_stack)

        # Log panel
        log_w = QWidget()
        log_lay = QVBoxLayout(log_w)
        log_lay.setContentsMargins(0, 0, 0, 0)
        log_lay.setSpacing(0)

        log_bar = QHBoxLayout()
        log_bar.setContentsMargins(10, 6, 10, 6)
        lbl = QLabel("LOG")
        lbl.setProperty("cssClass", "section")
        log_bar.addWidget(lbl)
        log_bar.addStretch()
        btn_cl = QPushButton("Clear")
        btn_cl.setFixedHeight(26)
        btn_cl.setFixedWidth(60)
        btn_cl.clicked.connect(lambda: self._log_text.clear())
        log_bar.addWidget(btn_cl)
        log_lay.addLayout(log_bar)

        self._log_text = QTextEdit()
        self._log_text.setReadOnly(True)
        self._log_text.setPlainText("Ready")
        self._log_text.setStyleSheet(
            f"color: {TEXT_DIM}; font-size: 12px; padding: 8px; "
            f"font-family: 'Cascadia Code', 'Consolas', monospace; "
            f"background: {BG_DARK}; border: 1px solid {BORDER}; border-radius: 6px;"
        )
        log_lay.addWidget(self._log_text)
        right_vsplit.addWidget(log_w)

        right_vsplit.setSizes([600, 200])
        main_hsplit.addWidget(right_vsplit)

        # Proportions: 65% center, 35% right
        main_hsplit.setSizes([900, 450])

        # -- Status bar -----------------------------------------------------
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self._status_tiles = QLabel("0 tiles")
        self._status_poles = QLabel("0 poles")
        self._status_wires = QLabel("0 wires")
        self._status_risk = QLabel("")
        for w in [self._status_tiles, self._status_poles, self._status_wires, self._status_risk]:
            self.status_bar.addPermanentWidget(w)

        # -- Init cards (deferred to avoid blocking the UI on startup) --------
        QTimer.singleShot(0, self._deferred_init)

    def _deferred_init(self) -> None:
        """Initialize cards and connections after the window is shown."""
        self._init_cards()

        tile_card = self._cards.get("tiles")
        if tile_card:
            tile_card.tile_selected.connect(self.load_tile_in_viewer)

        self.sidebar.set_step("tiles")
        self.update_status()

    def _init_cards(self) -> None:
        step_widgets = {
            "tiles": TileCard(self.project, self),
            "poles": PoleCard(self.project, self),
            "catenary": CatenaryCard(self.project, self),
            "encroachment": EncroachmentCard(self.project, self),
            "export": ExportCard(self.project, self),
        }
        for step_id, widget in step_widgets.items():
            self._card_stack.addWidget(widget)
            self._cards[step_id] = widget

    def _on_step_changed(self, step_id: str) -> None:
        widget = self._cards.get(step_id)
        if widget:
            self._card_stack.setCurrentWidget(widget)

        # Clear step-specific overlays when leaving a step
        if step_id != "encroachment":
            self.viewer.remove_overlay("risk")

        if step_id == "catenary":
            self._cards["catenary"].refresh_spans()
        elif step_id == "poles":
            self._cards["poles"]._refresh()
        elif step_id == "encroachment":
            self._cards["encroachment"]._refresh()

    def load_tile_in_viewer(self, tile_id: str) -> None:
        tile = self.project.tiles.get(tile_id)
        if not tile:
            return
        self.log_message(f"Loading {tile_id}...")

        from wirescope.tile_manager import load_tile_points
        from wirescope.gui.workers import WorkerThread

        def _load():
            return load_tile_points(tile)

        def _on_loaded(data):
            self.viewer.load_points(data["xyz"], data.get("classification"))
            poles_in_tile = [
                p for p in self.project.poles.values()
                if p.status != "rejected"
                and tile.xmin - 5 <= p.x <= tile.xmax + 5
                and tile.ymin - 5 <= p.y <= tile.ymax + 5
            ]
            if poles_in_tile:
                self.viewer.add_pole_markers(poles_in_tile, confirmed_only=False)
            self.log_message(f"Loaded {tile_id}: {data['xyz'].shape[0]:,} points")

        worker = WorkerThread(_load)
        worker.finished.connect(_on_loaded)
        worker.error.connect(lambda msg: self.log_message(f"Load failed: {msg}"))
        self._tile_load_worker = worker  # prevent GC
        worker.start()

    def get_corridor(self):
        """Return cached CorridorSystem, loading if needed."""
        if self._corridor_cache is None and self.project.centerline_path:
            from wirescope.corridor import load_centerline
            segments = getattr(self.project, '_centerline_segments', None)
            self._corridor_cache = load_centerline(
                self.project.centerline_path,
                self.project.config.corridor.densify_step_m,
                preordered_segments=segments,
            )
        return self._corridor_cache

    def invalidate_corridor_cache(self):
        """Clear cached corridor (call when centerline changes)."""
        self._corridor_cache = None

    def log_message(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_text.append(f"[{ts}] {msg}")
        sb = self._log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def update_status(self) -> None:
        n_tiles = len(self.project.tiles)
        n_poles = len([p for p in self.project.poles.values() if p.status != "rejected"])
        n_cats = sum(
            len([c for c in cats if c.status == "accepted"])
            for cats in self.project.catenaries.values()
        )
        n_crit = sum(e.n_critical for e in self.project.encroachment.values())

        self._status_tiles.setText(f"{n_tiles} tiles")
        self._status_poles.setText(f"\u2022  {n_poles} poles")
        self._status_wires.setText(f"\u2022  {n_cats} wires fitted")
        if n_crit > 0:
            self._status_risk.setText(f"\u2022  {n_crit} critical")
            self._status_risk.setStyleSheet("color: #FF3B30; font-weight: 600;")
        else:
            self._status_risk.setText("")

        self.sidebar.set_count("tiles", n_tiles)
        self.sidebar.set_count("poles", n_poles)
        self.sidebar.set_count("catenary", n_cats)

        # Gate steps: lock steps whose prerequisites are not met
        has_tiles = n_tiles > 0
        has_poles = n_poles > 0
        has_spans = len(self.project.spans) > 0
        has_wires = n_cats > 0

        self.sidebar.set_locked("poles", not has_tiles)
        self.sidebar.set_locked("catenary", not has_spans)
        self.sidebar.set_locked("encroachment", not has_wires)
        self.sidebar.set_locked("export", not has_wires)

    def closeEvent(self, event):
        from PySide6.QtWidgets import QMessageBox

        # Check if there's work that hasn't been exported
        has_wires = any(
            c.status == "accepted"
            for cats in self.project.catenaries.values()
            for c in cats
        )
        has_encroachment = len(self.project.encroachment) > 0

        # Always save project state on close (tiles, poles, wires, stats)
        self.project.save()

        if has_wires or has_encroachment:
            reply = QMessageBox.information(
                self, "Close WireScope",
                "Project saved. All tiles, poles, wires, and encroachment stats "
                "will be available next time you open WireScope.\n\n"
                "Note: if you haven't exported deliverables (Step 5), "
                "remember to do so before sharing results.",
                QMessageBox.Ok | QMessageBox.Cancel,
                QMessageBox.Ok,
            )
            if reply == QMessageBox.Cancel:
                event.ignore()
                return

        event.accept()


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    app = QApplication(sys.argv)
    app.setApplicationName("WireScope")
    app.setStyle("Fusion")

    font = QFont(FONT_FAMILY.split(",")[0].strip().strip("'"), FONT_SIZE)
    app.setFont(font)
    app.setStyleSheet(build_stylesheet())

    project_dir = Path.home() / ".wirescope" / "default_project"
    if (project_dir / "wirescope_project.json").exists():
        project = WireProject.load(project_dir)
        log.info(f"Loaded project from {project_dir}")
    else:
        project = WireProject(project_dir)
        log.info(f"Created new project at {project_dir}")

    window = MainWindow(project)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
