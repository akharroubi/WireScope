"""Export Card: select deliverables, export all."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QFileDialog, QProgressBar, QFrame,
)


class ExportCard(QWidget):
    """Step 5: Export deliverables."""

    def __init__(self, project, main_window, parent=None):
        super().__init__(parent)
        self.project = project
        self.main_window = main_window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        title = QLabel("Export")
        title.setProperty("cssClass", "title")
        layout.addWidget(title)

        subtitle = QLabel("Select the deliverables to export and choose an output directory.")
        subtitle.setProperty("cssClass", "caption")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # -- Output directory -----------------------------------------------
        dir_row = QHBoxLayout()
        self._dir_label = QLabel("No directory selected")
        self._dir_label.setProperty("cssClass", "caption")
        dir_row.addWidget(self._dir_label, stretch=1)
        btn_dir = QPushButton("Choose Directory")
        btn_dir.setToolTip("Select where to save the exported files")
        btn_dir.setProperty("cssClass", "secondary")
        btn_dir.clicked.connect(self._choose_dir)
        dir_row.addWidget(btn_dir)
        layout.addLayout(dir_row)

        # -- Deliverables ---------------------------------------------------
        export_frame = QFrame()
        export_frame.setProperty("cssClass", "card")
        export_layout = QVBoxLayout(export_frame)
        export_layout.setSpacing(12)

        export_header = QLabel("Deliverables")
        export_header.setStyleSheet("font-weight: 600; font-size: 14px;")
        export_layout.addWidget(export_header)

        self._cb_laz = QCheckBox("Classified LAZ (wire_id, risk_level, clearance, HAG) [slow]")
        self._cb_laz.setChecked(False)  # unchecked by default: re-reads all tiles
        self._cb_laz.setToolTip("Re-reads and re-writes every tile with extra attributes. Can be slow for large datasets.")
        export_layout.addWidget(self._cb_laz)

        self._cb_catenary = QCheckBox("Catenary vectors (GeoPackage - 3D LineStringZ per wire)")
        self._cb_catenary.setChecked(True)
        export_layout.addWidget(self._cb_catenary)

        self._cb_risk = QCheckBox("Risk zones (GeoPackage - critical/warning vegetation points)")
        self._cb_risk.setChecked(True)
        export_layout.addWidget(self._cb_risk)

        self._cb_json = QCheckBox("Summary report (JSON)")
        self._cb_json.setChecked(True)
        export_layout.addWidget(self._cb_json)

        self._cb_csv = QCheckBox("Per-span statistics (CSV)")
        self._cb_csv.setChecked(True)
        export_layout.addWidget(self._cb_csv)

        layout.addWidget(export_frame)

        # -- Progress -------------------------------------------------------
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        # -- Summary --------------------------------------------------------
        self._summary = QLabel("")
        self._summary.setProperty("cssClass", "caption")
        self._summary.setWordWrap(True)
        layout.addWidget(self._summary)

        layout.addStretch()

        # -- Export button --------------------------------------------------
        self._btn_export = QPushButton("Export All")
        self._btn_export.setToolTip("Export all selected deliverables")
        self._btn_export.clicked.connect(self._export)
        layout.addWidget(self._btn_export, alignment=Qt.AlignRight)

        self._output_dir: str = ""

    def _choose_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Output Directory")
        if d:
            self._output_dir = d
            self._dir_label.setText(d)

    def _export(self) -> None:
        if not self._output_dir:
            self._choose_dir()
            if not self._output_dir:
                return

        self._btn_export.setEnabled(False)
        self._btn_export.setText("Exporting...")
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._summary.setText("")
        self.main_window.log_message(f"Exporting to {self._output_dir}...")

        from wirescope.gui.workers import WorkerThread
        from wirescope.export import export_all

        output_dir = self._output_dir
        do_cat = self._cb_catenary.isChecked()
        do_json = self._cb_json.isChecked()
        do_csv = self._cb_csv.isChecked()
        do_laz = self._cb_laz.isChecked()
        do_risk = self._cb_risk.isChecked()
        corridor = self.main_window.get_corridor()

        # Grab precomputed risk data from encroachment card if available
        enc_card = self.main_window._cards.get("encroachment")
        precomputed_risk = getattr(enc_card, '_per_span_risk', None) if enc_card else None

        self._export_worker = WorkerThread()

        def _prog_cb(pct, msg):
            self._export_worker.progress.emit(float(pct), msg)

        def _do_export():
            return export_all(
                self.project, corridor, output_dir,
                do_catenary_gpkg=do_cat,
                do_summary_json=do_json,
                do_per_span_csv=do_csv,
                do_classified_laz=do_laz,
                do_risk_zones_gpkg=do_risk,
                precomputed_risk=precomputed_risk,
                progress_callback=_prog_cb,
            )

        def _on_done(result):
            exported_files, log_msgs = result
            self._btn_export.setEnabled(True)
            self._btn_export.setText("Export All")
            self._progress.setValue(100)
            # Hide progress bar after a moment so Export button stays usable
            from PySide6.QtCore import QTimer
            QTimer.singleShot(3000, lambda: self._progress.setVisible(False))
            self._summary.setText(
                f"Exported {len(exported_files)} file(s):\n" +
                "\n".join(f"  {Path(f).name}" for f in exported_files)
            )
            for msg in log_msgs:
                self.main_window.log_message(msg)
            self.main_window.sidebar.set_completed("export", True)

        def _on_error(msg):
            self._btn_export.setEnabled(True)
            self._btn_export.setText("Export All")
            self._progress.setVisible(False)
            self.main_window.log_message(f"Export failed: {msg}")

        self._export_worker._fn = _do_export
        self._export_worker.progress.connect(
            lambda pct, msg: (self._progress.setValue(int(pct)),
                              self.main_window.log_message(msg) if msg else None)
        )
        self._export_worker.finished.connect(_on_done)
        self._export_worker.error.connect(_on_error)
        self._export_worker.start()
