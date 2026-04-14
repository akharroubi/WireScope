"""2D plot widgets: catenary fit visualization with matplotlib embedded in Qt."""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QSizePolicy

from wirescope.catenary import catenary_func
from wirescope.gui.theme import BG_DARK, BG_MEDIUM, TEXT, TEXT_BRIGHT, TEXT_DIM, ACCENT, DANGER, SUCCESS, BORDER


class CatenaryPlotWidget(QWidget):
    """Matplotlib widget showing catenary fit: points + curve + residuals.

    Includes a compact navigation toolbar for zoom, pan, and home reset.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.figure = Figure(dpi=100, facecolor=BG_DARK)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.canvas, stretch=1)

        # Navigation toolbar for zoom/pan (compact, dark-themed)
        self._toolbar = NavigationToolbar2QT(self.canvas, self)
        self._toolbar.setStyleSheet(
            f"background: {BG_DARK}; border: none; "
            f"QToolButton {{ background: transparent; padding: 2px; }}"
        )
        self._toolbar.setFixedHeight(28)
        layout.addWidget(self._toolbar)

        # Two subplots: fit (top) and residuals (bottom)
        self.ax_fit = self.figure.add_subplot(211)
        self.ax_resid = self.figure.add_subplot(212)
        self._style_axes()

    def _style_axes(self) -> None:
        for ax in [self.ax_fit, self.ax_resid]:
            ax.set_facecolor(BG_MEDIUM)
            ax.tick_params(colors=TEXT_DIM, labelsize=9)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color(BORDER)
            ax.spines["bottom"].set_color(BORDER)

        self.ax_fit.set_ylabel("Height (m)", fontsize=10, color=TEXT)
        self.ax_resid.set_xlabel("Chainage (m)", fontsize=10, color=TEXT)
        self.ax_resid.set_ylabel("Residual (m)", fontsize=10, color=TEXT)
        try:
            self.figure.tight_layout(pad=2.0)
        except Exception:
            pass

    def clear(self) -> None:
        """Clear the figure."""
        self.figure.clear()
        self.ax_fit = self.figure.add_subplot(211)
        self.ax_resid = self.figure.add_subplot(212)
        self._style_axes()
        self.canvas.draw()

    def _ensure_two_subplots(self) -> None:
        """Ensure the figure has two subplots (fit + residuals)."""
        self.figure.clear()
        self.ax_fit = self.figure.add_subplot(211)
        self.ax_resid = self.figure.add_subplot(212)

    def plot_fit(
        self,
        wire_s: np.ndarray,
        wire_z: np.ndarray,
        inlier_mask: np.ndarray | None,
        a: float,
        s0: float,
        z0: float,
        seed_s: np.ndarray,
        seed_z: np.ndarray,
        rmse: float,
        sag: float,
        inlier_threshold: float = 0.3,
        catenary_model=None,
    ) -> None:
        """Plot the catenary fit with points, curve, seeds, and residuals."""
        self._ensure_two_subplots()

        # --- Top plot: points + fitted curve ---
        # All wire points (gray)
        self.ax_fit.scatter(
            wire_s, wire_z, s=1, c="#C7C7CC", alpha=0.4, label="Wire points", zorder=1
        )

        # Inliers (blue)
        if inlier_mask is not None:
            self.ax_fit.scatter(
                wire_s[inlier_mask], wire_z[inlier_mask],
                s=3, c=ACCENT, alpha=0.7, label="Inliers", zorder=2
            )

        # Fitted wire curve (parabola if model available, else catenary)
        s_range = np.linspace(wire_s.min(), wire_s.max(), 500)
        if catenary_model is not None and hasattr(catenary_model, 'eval_z'):
            z_curve = catenary_model.eval_z(s_range)
        else:
            z_curve = catenary_func(s_range, a, s0, z0)
        self.ax_fit.plot(s_range, z_curve, color=DANGER, linewidth=2, label="Wire fit", zorder=3)

        # Seed points (large red circles)
        self.ax_fit.scatter(
            seed_s, seed_z, s=80, c=DANGER, edgecolors="white",
            linewidths=1.5, zorder=4, label="Seeds"
        )

        # Annotation
        self.ax_fit.set_title(
            f"RMSE = {rmse:.3f} m   |   Sag = {sag:.2f} m",
            fontsize=11, color=TEXT_BRIGHT, fontweight="medium"
        )
        self.ax_fit.legend(fontsize=8, loc="upper right", framealpha=0.8)

        # --- Bottom plot: residuals ---
        if inlier_mask is not None:
            s_in = wire_s[inlier_mask]
            z_in = wire_z[inlier_mask]
        else:
            s_in, z_in = wire_s, wire_z

        if catenary_model is not None and hasattr(catenary_model, 'eval_z'):
            z_pred = catenary_model.eval_z(s_in)
        else:
            z_pred = catenary_func(s_in, a, s0, z0)
        residuals = z_in - z_pred

        colors = np.where(
            np.abs(residuals) < inlier_threshold, ACCENT, DANGER
        )
        self.ax_resid.scatter(s_in, residuals, s=3, c=colors, alpha=0.6)
        self.ax_resid.axhline(0, color=TEXT_DIM, linewidth=0.5, linestyle="-")
        self.ax_resid.axhline(inlier_threshold, color=BORDER, linewidth=0.5, linestyle="--")
        self.ax_resid.axhline(-inlier_threshold, color=BORDER, linewidth=0.5, linestyle="--")

        self._style_axes()
        try:
            self.figure.tight_layout(pad=2.0)
        except Exception:
            pass
        self.canvas.draw()

    def plot_cross_section(
        self,
        d: np.ndarray,
        z: np.ndarray,
        classification: np.ndarray,
        section_chainage: float,
        wire_class: int = 5,
        pole_class: int = 7,
        ground_class: int = 1,
        catenaries: list | None = None,
        clearance_distances: np.ndarray | None = None,
        critical_dist: float = 3.0,
        warning_dist: float = 5.0,
    ) -> None:
        """Plot a perpendicular cross-section of the corridor.

        X = cross-track distance (d), Y = height (z).
        Uses the FULL figure (single axes, no residual subplot).
        """
        # Clear everything and use one full-size axes
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(BG_MEDIUM)

        if len(d) == 0:
            ax.text(0.5, 0.5, "No points in this section",
                    transform=ax.transAxes, ha="center", va="center", color=TEXT_DIM)
            self.canvas.draw()
            return

        # Separate by class
        wire_mask = classification == wire_class
        pole_mask = classification == pole_class
        ground_mask = classification == ground_class
        veg_mask = ~wire_mask & ~pole_mask & ~ground_mask

        # Ground (gray, small)
        if ground_mask.any():
            ax.scatter(d[ground_mask], z[ground_mask], s=1, c="#555555", alpha=0.3, zorder=1)

        # Vegetation (colored by clearance if available, else green)
        if veg_mask.any():
            if clearance_distances is not None and len(clearance_distances) == len(d):
                veg_dists = clearance_distances[veg_mask]
                colors = np.full((veg_mask.sum(), 3), 0.3)  # dark default
                safe = veg_dists >= warning_dist
                warn = (veg_dists >= critical_dist) & (veg_dists < warning_dist)
                crit = veg_dists < critical_dist
                colors[safe] = [0.3, 0.78, 0.35]     # green
                colors[warn] = [0.91, 0.66, 0.22]     # amber
                colors[crit] = [0.88, 0.32, 0.32]     # red
                ax.scatter(d[veg_mask], z[veg_mask], s=3, c=colors, alpha=0.6, zorder=2)
            else:
                ax.scatter(d[veg_mask], z[veg_mask], s=2, c="#6aaa64", alpha=0.4, zorder=2)

        # Poles (orange, medium)
        if pole_mask.any():
            ax.scatter(d[pole_mask], z[pole_mask], s=8, c="#ff8c00", alpha=0.8, zorder=3, marker="s")

        # Wire points (blue, prominent)
        if wire_mask.any():
            ax.scatter(d[wire_mask], z[wire_mask], s=12, c=ACCENT, alpha=0.9, zorder=4, label="Wires")

        # Catenary predictions (red X markers)
        if catenaries:
            for cat in catenaries:
                if hasattr(cat, 'eval_z'):
                    z_pred = cat.eval_z(np.array([section_chainage]))[0]
                else:
                    z_pred = catenary_func(np.array([section_chainage]), cat.a, cat.s0, cat.z0)[0]
                ax.scatter(
                    [cat.d_offset], [z_pred], s=80, c=DANGER,
                    marker="x", linewidths=2, zorder=5, label="Catenary"
                )

        ax.set_xlabel("Cross-track distance (m)", fontsize=10, color=TEXT)
        ax.set_ylabel("Height (m)", fontsize=10, color=TEXT)
        ax.set_title(
            f"Cross-section at chainage {section_chainage:.0f} m  ({len(d)} pts)",
            fontsize=11, color=TEXT_BRIGHT, fontweight="medium"
        )
        ax.tick_params(colors=TEXT_DIM, labelsize=9)
        for spine in ["top", "right"]:
            ax.spines[spine].set_visible(False)
        for spine in ["left", "bottom"]:
            ax.spines[spine].set_color(BORDER)

        # Avoid duplicate legend entries
        handles, labels = ax.get_legend_handles_labels()
        seen = set()
        unique = [(h, l) for h, l in zip(handles, labels) if l not in seen and not seen.add(l)]
        if unique:
            ax.legend(*zip(*unique), fontsize=8, loc="upper right", framealpha=0.7)

        try:
            self.figure.tight_layout(pad=1.5)
        except Exception:
            pass
        self.canvas.draw()

    def plot_empty_message(self, message: str = "Select a span and pick seed points to begin.") -> None:
        """Show a centered message."""
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(BG_DARK)
        ax.text(
            0.5, 0.5, message, transform=ax.transAxes,
            ha="center", va="center", fontsize=12, color=TEXT_DIM
        )
        ax.set_axis_off()
        try:
            self.figure.tight_layout()
        except Exception:
            pass
        self.canvas.draw()
