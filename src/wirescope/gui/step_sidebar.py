"""Vertical step sidebar: 5 pipeline steps with icons and completion badges."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QPainter, QColor, QFont, QPen
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QSizePolicy,
)

from wirescope.gui.theme import (
    ACCENT, BG_DARK, BORDER, TEXT_DIM, TEXT_DISABLED,
    SUCCESS, BG_MEDIUM, TEXT_BRIGHT, TEXT, FONT_FAMILY,
)

# Step definitions: (id, icon_char, label, tooltip)
STEPS = [
    ("tiles",        "1",  "Tiles",        "Load and tile corridor data"),
    ("poles",        "2",  "Poles",        "Detect and validate support structures"),
    ("catenary",     "3",  "Fit",          "Interactive catenary fitting"),
    ("encroachment", "4",  "Risk",         "Vegetation encroachment analysis"),
    ("export",       "5",  "Export",       "Export deliverables"),
]


class StepButton(QWidget):
    """A single step in the sidebar: circle with number + label underneath."""

    clicked = Signal()

    def __init__(self, step_id: str, number: str, label: str, tooltip: str, parent=None):
        super().__init__(parent)
        self.step_id = step_id
        self._number = number
        self._label = label
        self._active = False
        self._completed = False
        self._count: int | None = None

        self.setToolTip(tooltip)
        self.setFixedSize(64, 64)
        self.setCursor(Qt.PointingHandCursor)
        self._locked = False

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def set_completed(self, completed: bool) -> None:
        self._completed = completed
        self.update()

    def set_count(self, count: int | None) -> None:
        self._count = count
        self.update()

    def set_locked(self, locked: bool) -> None:
        self._locked = locked
        self.setCursor(Qt.ForbiddenCursor if locked else Qt.PointingHandCursor)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self._locked:
            self.clicked.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w // 2, 22

        # Circle
        radius = 16
        if self._locked and not self._active:
            p.setOpacity(0.3)
        if self._active:
            p.setBrush(QColor(ACCENT))
            p.setPen(Qt.NoPen)
        elif self._completed:
            p.setBrush(QColor(SUCCESS))
            p.setPen(Qt.NoPen)
        else:
            p.setBrush(QColor(BG_MEDIUM))
            p.setPen(QPen(QColor(BORDER), 1.5))
        p.drawEllipse(cx - radius, cy - radius, radius * 2, radius * 2)

        # Number or checkmark
        if self._completed and not self._active:
            p.setPen(QColor("white"))
            font = QFont(FONT_FAMILY.split(",")[0].strip(), 13)
            font.setWeight(QFont.Bold)
            p.setFont(font)
            p.drawText(cx - radius, cy - radius, radius * 2, radius * 2,
                       Qt.AlignCenter, "\u2713")
        else:
            p.setPen(QColor("white") if self._active else QColor(TEXT_DIM))
            font = QFont(FONT_FAMILY.split(",")[0].strip(), 11)
            font.setWeight(QFont.Medium)
            p.setFont(font)
            p.drawText(cx - radius, cy - radius, radius * 2, radius * 2,
                       Qt.AlignCenter, self._number)

        # Label
        p.setPen(QColor(ACCENT if self._active else TEXT_DIM))
        font = QFont(FONT_FAMILY.split(",")[0].strip(), 9)
        font.setWeight(QFont.Medium if self._active else QFont.Normal)
        p.setFont(font)
        p.drawText(0, cy + radius + 2, w, 18, Qt.AlignHCenter, self._label)

        # Count badge (top-right of circle)
        if self._count is not None and self._count > 0:
            badge_text = str(self._count) if self._count < 1000 else f"{self._count // 1000}k"
            font = QFont(FONT_FAMILY.split(",")[0].strip(), 8)
            font.setWeight(QFont.Bold)
            p.setFont(font)
            bw = max(16, p.fontMetrics().horizontalAdvance(badge_text) + 8)
            bh = 14
            bx = cx + radius - bw // 2 + 4
            by = cy - radius - 2
            p.setBrush(QColor(ACCENT if self._active else TEXT_DIM))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(bx, by, bw, bh, 7, 7)
            p.setPen(QColor("white"))
            p.drawText(bx, by, bw, bh, Qt.AlignCenter, badge_text)

        p.end()


class StepSidebar(QWidget):
    """Vertical sidebar with pipeline steps."""

    step_changed = Signal(str)  # emits step_id

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(72)
        self.setStyleSheet(f"background-color: {BG_DARK}; border-right: 1px solid {BORDER};")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 16, 4, 16)
        layout.setSpacing(8)

        # Logo / app name at top
        logo = QLabel("W")
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet(
            f"font-size: 22px; font-weight: 700; color: {ACCENT}; "
            f"background: transparent; padding: 4px;"
        )
        layout.addWidget(logo)
        layout.addSpacing(16)

        self._buttons: dict[str, StepButton] = {}
        for step_id, icon, label, tooltip in STEPS:
            btn = StepButton(step_id, icon, label, tooltip)
            btn.clicked.connect(lambda sid=step_id: self._on_click(sid))
            layout.addWidget(btn, alignment=Qt.AlignHCenter)
            self._buttons[step_id] = btn

        layout.addStretch()

        # Default: first step active
        self._active_step = STEPS[0][0]
        self._buttons[self._active_step].set_active(True)

    def _on_click(self, step_id: str) -> None:
        if step_id == self._active_step:
            return
        self._buttons[self._active_step].set_active(False)
        self._active_step = step_id
        self._buttons[step_id].set_active(True)
        self.step_changed.emit(step_id)

    def set_step(self, step_id: str) -> None:
        self._on_click(step_id)

    def set_completed(self, step_id: str, completed: bool = True) -> None:
        if step_id in self._buttons:
            self._buttons[step_id].set_completed(completed)

    def set_count(self, step_id: str, count: int) -> None:
        if step_id in self._buttons:
            self._buttons[step_id].set_count(count)

    def set_locked(self, step_id: str, locked: bool) -> None:
        if step_id in self._buttons:
            self._buttons[step_id].set_locked(locked)
