"""WireScope theme — QGIS/ArcGIS Pro inspired. Compact, professional, data-focused."""

# -- Palette ----------------------------------------------------------------
BG_DARKEST = "#1e1e1e"      # viewer background
BG_DARK = "#272727"          # panels, sidebars
BG_MEDIUM = "#2d2d2d"       # cards, inputs, table alt rows
BG_LIGHT = "#383838"        # hover
BG_LIGHTER = "#454545"      # active/pressed

ACCENT = "#3d8af7"          # primary blue (ArcGIS-like)
ACCENT_HOVER = "#5a9df8"
ACCENT_MUTED = "#2a6ad4"

SUCCESS = "#4ec969"
WARNING = "#e8a838"
DANGER = "#e05252"
INFO = "#5ac8fa"

TEXT = "#d4d4d4"             # primary text
TEXT_BRIGHT = "#eeeeee"      # headings
TEXT_DIM = "#8c8c8c"         # captions, secondary
TEXT_DISABLED = "#555555"

BORDER = "#3c3c3c"
BORDER_LIGHT = "#4a4a4a"

ICON_COLOR = "#8c8c8c"
ICON_COLOR_HOVER = "#c0c0c0"

# -- Typography (single consistent scale) -----------------------------------
FONT_FAMILY = "'Segoe UI', 'Roboto', 'Helvetica Neue', sans-serif"
FONT_SIZE = 12               # ONE size for everything: buttons, labels, inputs, tables


def build_stylesheet() -> str:
    F = FONT_SIZE
    return f"""
    /* === GLOBAL === */
    * {{
        font-family: {FONT_FAMILY};
        font-size: {F}px;
    }}
    QMainWindow, QWidget {{
        background-color: {BG_DARK};
        color: {TEXT};
    }}

    /* === BUTTONS (compact, all same height) === */
    QPushButton {{
        background-color: {BG_MEDIUM};
        color: {TEXT};
        border: 1px solid {BORDER};
        padding: 4px 10px;
        border-radius: 3px;
        max-height: 24px;
    }}
    QPushButton:hover {{
        background-color: {BG_LIGHT};
        border-color: {BORDER_LIGHT};
    }}
    QPushButton:pressed {{
        background-color: {BG_LIGHTER};
    }}
    QPushButton:disabled {{
        color: {TEXT_DISABLED};
        border-color: {BORDER};
    }}
    QPushButton#primary {{
        background-color: {ACCENT};
        color: white;
        border: 1px solid {ACCENT};
    }}
    QPushButton#primary:hover {{
        background-color: {ACCENT_HOVER};
    }}
    QPushButton#primary:disabled {{
        background-color: {BG_LIGHTER};
        color: {TEXT_DISABLED};
    }}
    QPushButton[cssClass="secondary"] {{
        background-color: transparent;
        color: {ACCENT};
        border: 1px solid {ACCENT_MUTED};
    }}
    QPushButton[cssClass="secondary"]:hover {{
        background-color: rgba(61, 138, 247, 0.1);
    }}
    QPushButton[cssClass="danger"] {{
        background-color: {DANGER};
        color: white;
        border: 1px solid {DANGER};
    }}
    QPushButton[cssClass="success"] {{
        background-color: {SUCCESS};
        color: white;
        border: 1px solid {SUCCESS};
    }}

    /* === INPUTS (same height as buttons) === */
    QLineEdit, QSpinBox, QDoubleSpinBox {{
        background-color: {BG_MEDIUM};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 3px;
        padding: 3px 6px;
        max-height: 24px;
    }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border-color: {ACCENT};
    }}
    QComboBox {{
        background-color: {BG_MEDIUM};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 3px;
        padding: 3px 6px;
        max-height: 24px;
    }}
    QComboBox:hover {{
        border-color: {BORDER_LIGHT};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}
    QComboBox::down-arrow {{
        image: none;
        border-left: 3px solid transparent;
        border-right: 3px solid transparent;
        border-top: 4px solid {TEXT_DIM};
        margin-right: 6px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {BG_MEDIUM};
        color: {TEXT};
        border: 1px solid {BORDER};
        selection-background-color: {BG_LIGHT};
        padding: 2px;
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button,
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        background-color: {BG_LIGHT};
        border: none;
        width: 16px;
        border-radius: 2px;
    }}

    /* === CHECKBOXES === */
    QCheckBox {{
        spacing: 6px;
        color: {TEXT};
        background: transparent;
    }}
    QCheckBox::indicator {{
        width: 14px;
        height: 14px;
        border: 1px solid {BORDER_LIGHT};
        border-radius: 3px;
        background-color: {BG_MEDIUM};
    }}
    QCheckBox::indicator:checked {{
        background-color: {ACCENT};
        border-color: {ACCENT};
    }}

    /* === LABELS === */
    QLabel {{
        color: {TEXT};
        background: transparent;
        border: none;
    }}
    QLabel[cssClass="title"] {{
        font-size: 13px;
        font-weight: 600;
        color: {TEXT_BRIGHT};
    }}
    QLabel[cssClass="subtitle"] {{
        color: {TEXT_DIM};
    }}
    QLabel[cssClass="metric"] {{
        font-size: 18px;
        font-weight: 600;
        color: {TEXT_BRIGHT};
    }}
    QLabel[cssClass="caption"] {{
        color: {TEXT_DIM};
    }}
    QLabel[cssClass="section"] {{
        font-weight: 600;
        color: {TEXT_DIM};
        text-transform: uppercase;
    }}

    /* === TABLES (prominent, data-focused) === */
    QTableWidget, QTableView {{
        background-color: {BG_DARK};
        alternate-background-color: {BG_MEDIUM};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 3px;
        gridline-color: {BORDER};
        outline: none;
        selection-background-color: rgba(61, 138, 247, 0.25);
        selection-color: {TEXT_BRIGHT};
    }}
    QTableWidget::item {{
        padding: 2px 6px;
        border: none;
    }}
    QHeaderView::section {{
        background-color: {BG_MEDIUM};
        color: {TEXT_DIM};
        padding: 4px 6px;
        border: none;
        border-right: 1px solid {BORDER};
        border-bottom: 1px solid {BORDER};
        font-weight: 600;
    }}

    /* === SCROLLBARS (thin) === */
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
    }}
    QScrollBar::handle:vertical {{
        background: {BG_LIGHTER};
        min-height: 24px;
        border-radius: 3px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {TEXT_DIM};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 6px;
    }}
    QScrollBar::handle:horizontal {{
        background: {BG_LIGHTER};
        min-width: 24px;
        border-radius: 3px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* === SPLITTERS === */
    QSplitter::handle {{
        background-color: {BORDER};
    }}
    QSplitter::handle:hover {{
        background-color: {ACCENT};
    }}
    QSplitter::handle:horizontal {{ width: 2px; }}
    QSplitter::handle:vertical {{ height: 2px; }}

    /* === STATUS BAR === */
    QStatusBar {{
        background-color: {BG_DARK};
        color: {TEXT_DIM};
        border-top: 1px solid {BORDER};
        max-height: 22px;
    }}
    QStatusBar::item {{ border: none; }}

    /* === PROGRESS BAR === */
    QProgressBar {{
        background-color: {BG_MEDIUM};
        border: none;
        border-radius: 2px;
        height: 3px;
    }}
    QProgressBar::chunk {{
        background-color: {ACCENT};
        border-radius: 2px;
    }}

    /* === TABS === */
    QTabWidget::pane {{
        background-color: {BG_DARK};
        border: 1px solid {BORDER};
        border-top: none;
    }}
    QTabBar::tab {{
        background-color: {BG_DARK};
        color: {TEXT_DIM};
        padding: 6px 14px;
        border: none;
        border-bottom: 2px solid transparent;
    }}
    QTabBar::tab:selected {{
        color: {TEXT_BRIGHT};
        border-bottom-color: {ACCENT};
    }}
    QTabBar::tab:hover {{
        color: {TEXT};
        background-color: {BG_MEDIUM};
    }}

    /* === GROUP BOXES === */
    QGroupBox {{
        background: transparent;
        border: 1px solid {BORDER};
        border-radius: 4px;
        margin-top: 14px;
        padding-top: 14px;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 10px;
        padding: 0 4px;
        color: {TEXT_BRIGHT};
    }}

    /* === TOOLTIPS === */
    QToolTip {{
        background-color: {BG_MEDIUM};
        color: {TEXT_BRIGHT};
        border: 1px solid {BORDER};
        padding: 4px 8px;
        border-radius: 3px;
    }}

    /* === FRAMES === */
    QFrame[cssClass="card"] {{
        background-color: {BG_MEDIUM};
        border: 1px solid {BORDER};
        border-radius: 4px;
    }}

    /* === MENUS === */
    QMenuBar {{
        background-color: {BG_DARK};
        color: {TEXT};
        border-bottom: 1px solid {BORDER};
    }}
    QMenuBar::item {{
        padding: 4px 10px;
        background: transparent;
    }}
    QMenuBar::item:selected {{
        background-color: {BG_LIGHT};
    }}
    QMenu {{
        background-color: {BG_MEDIUM};
        border: 1px solid {BORDER};
        padding: 4px 0;
    }}
    QMenu::item {{
        padding: 5px 20px;
    }}
    QMenu::item:selected {{
        background-color: {BG_LIGHT};
    }}
    """
