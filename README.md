# WireScope

Powerline corridor analyzer: pole detection, wire catenary fitting, vegetation encroachment analysis, and report generation from classified LiDAR point clouds.

## Installation

Requires Python 3.10+ with a conda environment.

```bash
# Create environment
conda create -n wirescope python=3.10
conda activate wirescope

# Install dependencies
pip install PySide6 pyvista pyvistaqt "laspy[lazrs]" numpy scipy scikit-learn geopandas shapely matplotlib pydantic pyyaml numba
```

## Usage

```bash
# Set the source path and run
set PYTHONPATH=src
python -m wirescope
```

On Linux/Mac:
```bash
PYTHONPATH=src python -m wirescope
```

## Sample Data

A sample dataset for testing is available at:
[Google Drive - WireScope Sample Data](https://drive.google.com/drive/folders/116cciHgJ7kMSIHGy1ZETx4bX5e5IDjsN?usp=sharing)

Classification codes for the sample data:
- **Wire**: 5
- **Pole**: 7
- **Ground**: 1

After loading, set these class codes in Step 1 (Data) and change the tile length to **200 m** before retiling.

## Workflow

WireScope uses a 5-step pipeline:

### Step 1: Data Loading and Tiling

Load a corridor centerline (GeoPackage/Shapefile) and classified LAZ/COPC files. Set classification codes for wires, poles, and ground, then retile the point cloud along the corridor. Supports multiple corridors from a single GeoPackage, with automatic gap detection.

![Step 1 - Data](img/1.png)

**Key elements:**
- **Load Centerline**: loads the corridor path. If the file contains multiple disjoint segments, a gap dialog lets you set the connection threshold.
- **Corridor selector**: switch between corridors when a GeoPackage contains multiple lines.
- **Classes**: set the wire, pole, and ground classification codes to match your data.
- **Tile table**: click any tile to load it in the 3D viewer. Status shows processing state.

---

### Step 2: Pole Detection

Detect poles/towers using connected components on pole-classified points. Validates height (5-50m), XY spread (<4m), and wire proximity. Confirm or reject candidates, manually add poles by clicking in 3D, then build spans.

![Step 2 - Poles](img/2.png)

**Key elements:**
- **Detect Poles**: runs connected component clustering + validation on all tiles.
- **Pole table**: shows ID, height, wires nearby, chainage, status. Double-click to zoom.
- **Confirm / Reject**: validate or discard detected poles. Red bounding boxes = confirmed, yellow = needs review.
- **Build Spans**: creates span intervals between consecutive confirmed poles (required before wire fitting).

---

### Step 3: Wire Fitting

Fit catenary curves to individual wires. Auto-fit discovers wires via cross-section DBSCAN clustering and fits parabolas via RANSAC. Manual mode lets you pick guide points for correction.

![Step 3 - Fit](img/3.png)

**Key elements:**
- **Span selector**: choose a span to work on. The 3D viewer auto-loads the tile and zooms to the poles.
- **Auto-Fit Remaining Spans**: batch-fits all spans without validated wires. Colored curves (cyan, magenta, lime, etc.) show each wire.
- **Guide Points**: double-click 2-3 points on a wire for manual fitting.
- **2D plot**: shows the cross-section with wire points, catenary predictions, and the fitted curve with residuals.
- **Wire table**: lists all fitted wires with RMSE, sag, and inlier count. Click a wire to highlight it in 3D (white) and show its fit in 2D.

---

### Step 4: Vegetation Encroachment

Compute 3D distance from vegetation to fitted wires and classify risk levels. Fall-in risk (vegetation above wires) uses horizontal distance only. Click spans in the table to view their risk points.

![Step 4 - Risk](img/4.png)

**Key elements:**
- **Critical / Warning thresholds**: set the distance thresholds (default 3m / 5m).
- **Compute Encroachment**: measures vegetation clearance for all spans with fitted wires.
- **Risk table**: shows min clearance, critical/warning/safe counts per span. Sortable. Click a row to load that span's tile with risk overlay.
- **3D overlay**: red = critical (<3m), orange = warning (<5m). Only at-risk points are shown, safe vegetation keeps its classification color.
- **Go to Worst**: jumps to the span with the closest vegetation.

---

### Step 5: Export Deliverables

Generate output files for the client. Select deliverables and output directory.

![Step 5 - Export](img/5.png)

**Deliverables:**
- **Classified LAZ**: points enriched with wire_id, risk_level, clearance_m, HAG as extra dimensions.
- **Catenary GeoPackage**: 3D wire vectors (LineStringZ) with sag, RMSE, span length.
- **Threat zones GeoPackage**: DBSCAN-clustered vegetation risk polygons with clearance, area, chainage range.
- **Summary report (JSON)**: project-level statistics with timestamp.
- **Per-span CSV**: tabular risk summary for spreadsheet analysis.

## Configuration

Default parameters in `configs/default.yaml`. Key settings:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `pole.pole_class` | 7 | LAS class code for poles |
| `pole.wire_class` | 5 | LAS class code for wires |
| `encroachment.ground_class` | 1 | LAS class code for ground |
| `encroachment.critical_distance_m` | 3.0 | Critical clearance threshold |
| `encroachment.warning_distance_m` | 5.0 | Warning clearance threshold |
| `catenary.ransac_iterations` | 500 | RANSAC iterations per wire |
| `catenary.inlier_threshold_m` | 0.3 | Max residual for inlier |
| `auto_fit.section_step_m` | 20.0 | Cross-section spacing |
| `auto_fit.dbscan_eps_m` | 0.6 | DBSCAN neighborhood radius |

Classification codes are configurable in the GUI (Step 1) to support both ASPRS standard and custom classification schemes.

## Project Structure

```
src/wirescope/
  config.py          Configuration models (Pydantic)
  project.py         Multi-corridor state and persistence
  corridor.py        Chainage coordinate system, HAG
  tile_manager.py    Chunked LAZ/COPC reading and tiling
  poles.py           Pole detection (connected components)
  catenary.py        RANSAC parabola fitting
  auto_fit.py        Automatic wire detection (DBSCAN + tracking)
  cross_section.py   Cross-section extraction
  encroachment.py    Vegetation clearance analysis
  export.py          Deliverables (LAZ, GPKG, JSON, CSV)
  gui/
    app.py           Main window
    viewer_3d.py     PyVista 3D viewer with point picking
    plot_2d.py       Matplotlib 2D plot with zoom/pan
    workers.py       Background thread workers
    step_sidebar.py  5-step navigation
    theme.py         Dark theme stylesheet
    cards/           Step-specific UI panels
```

## Key Algorithms

- **Pole detection**: KD-tree connected components + height/spread/wire-proximity validation
- **Wire fitting**: Parabola approximation of catenary (<1mm error), RANSAC with 2D seed-weighted sampling and seed fidelity scoring
- **Auto-fit**: Multi-section DBSCAN clustering in (d,z) cross-section space, Hungarian algorithm for wire tracking, virtual seed generation
- **Encroachment**: Vectorized distance computation with fall-in risk awareness (horizontal-only distance for vegetation above wires)
- **Terrain handling**: All fitting uses absolute Z coordinates; HAG used only for filtering

## Terrain Support

The system works on any terrain (flat, hilly, mountainous):
- Catenary fitting uses absolute Z and horizontal chainage (correct physics)
- Parabola linear term handles any slope between poles
- For steep terrain, reduce `corridor.ground_grid_size_m` to 0.5m
