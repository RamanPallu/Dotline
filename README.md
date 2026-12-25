# Dotline — Jacquard Saree CAD Studio

**Dotline** is a clean, layman-friendly Jacquard saree CAD desktop application built in **Python** (for image processing, textile CAD optimization, and future AI model integration) paired with a sleek native macOS desktop UI (`Dotline.app`).

It turns real saree photos, hand sketches, or existing CAD grids into loom-ready files—without cluttered 50-button menus.

---

## Key Features

1. **3-Step Photo-to-Loom Workflow**
   - **Step 1 — Upload**: Drag and drop any saree fabric photo, hand-drawn paper sketch, indexed BMP, `.wif`, `.ep`, or `.dotline` file (or start with built-in Kanjivaram, Banarasi, and Temple Peacock samples).
   - **Dedicated Single-Line CAD Punch Card Converter (`Punch Card (1-Line)`)**: Converts dense hand/printed saree sketches into crisp 1-cell continuous or evenly spaced dotted single-line Jacquard punch cards fitted to `400 / 600 / 800 / 1200 / 1344 / 2400` hooks, with 1-click `.bmp` (1-bit / 8-bit), `.wif`, `.ep`, and `.jpg` download.
   - **Step 2 — Loom Setup & Drawing Extraction**:
     - Separates woven motifs from silk slub texture and paper shading cleanly (`Motif Detail` & `Remove Silk Texture`).
     - Supports **Brocade Solid**, **1-px Line Sketch**, and **Multi-Color Weft (2–8 shuttles)**.
     - Built-in Indian saree presets (`Kanjivaram 192×60`, `Banarasi 160×80`, `Paithani 120×84`, `Fine Silk 100×75`, `Square 1:1`, or custom **EPI / PPI / Width**).
     - Automatic **Match Cloth Shape (Weave-as-seen)** row calculation so designs weave with true visual proportions.
   - **Step 3 — Studio & Optimizers**:
     - **True Density View (`As Woven`)** & **Realistic Silk Cloth Look** toggles alongside crisp **Square Grid** editing and **2×2 Repeat** seam checking.
     - **Snap-to-Shape Pencil**: Draw rough strokes and pause briefly to snap cleanly into **Line, Box, Diamond, or Circle** (`Cmd/Ctrl + Z` restores your original hand stroke).
     - **1-px Outline Polish**: Strips anti-aliased grey fringes and thins thick strokes into crisp single-pixel continuous lines.
     - **Jaal / Dense Ground Filler**: Automatically extracts sub-motifs and packs rotated/mirrored copies seamlessly into open ground with live orange overlay and 2×2 tile seam preview.
     - **Jacquard Float Guard**: Detects overly long snag-prone warp/weft floats and inserts clean satin or twill bindings inside solid blocks while keeping borders sharp.
     - **Replace Color (`Q`) & Symmetry (`M`)**: Connected or global color swapping, color locking, and Horizontal/Vertical/4-Way symmetry drawing.

2. **Industry Loom & Design Formats**
   - **`.bmp`**: 8-bit Indexed Palette BMP (recommended), 1-bit Monochrome Punch Card BMP, and 24-bit RGB BMP.
   - **`.jpg` / `.png`**: High-resolution cloth previews with EPI/PPI aspect ratio and optional silk weave sheen.
   - **`.wif`**: Open-standard Weaving Information File 1.1 (import & export).
   - **`.ep`**: Electronic Jacquard card matrix with EPI/PPI & hook metadata (import & export).
   - **`.svg`**: Clean RLE-optimized vector contours.
   - **`.csv`**: Loom production sheet (Ends, Picks, Recommended Hooks, Cloth Dimensions, Weft % Breakdown).
   - **`.dotline`**: Lossless native project format (re-uploadable anytime).

---

## 1-Px Line Studio (Jacquard CAD Line Converter)

**1-Px Line Studio** is a dedicated, self-contained module inside Dotline (`dotline/onepx/` & `dotline/ui/onepx/`) for turning photos, scans, sketches, logos, or `.svg` artwork into **strictly 1-pixel-wide binary line drawings** (`0` = ground, `1` = line) calibrated to exact Jacquard loom dimensions for NedGraphics, EAT DesignScope, Pointcarré, Textronics, and Arahne.

### Textile Terms & Settings Guide
- **Hooks**: Total number of harness hooks available on the Jacquard machine (e.g., `600`, `1344`, `2400`).
- **Ends (Warp)**: Horizontal pixel columns in the CAD grid (`1 pixel = 1 warp thread`). **EPI (Ends Per Inch)** is warp density.
- **Picks (Weft)**: Vertical pixel rows in the CAD grid (`1 pixel = 1 weft pick`). **PPI (Picks Per Inch)** is weft density.
- **Aspect Correction**: Because looms often weave denser warp than weft (e.g., `192 EPI × 60 PPI`), raw artwork is pre-scaled vertically by `PPI / EPI` *before* thinning so circles and paisleys weave round in the **Woven Preview**.
- **Saree Sections (`Border`, `Body`, `Pallu`, `Buti`, `Jaal`, `Blouse`)**:
  - **Border / Kinar**: Running side edge pattern (`Kinar` = guard border separating border and body).
  - **Body**: Main saree field.
  - **Buti**: Small scattered standalone motif.
  - **Jaal**: All-over repeating net/floral ground pattern.
  - **Pallu**: Decorative end-piece panel (often 2400+ hooks and thousands of picks).
- **Repeat & Seamless Mode**: Checks whether repeat width divides evenly into section hooks, checks Border–Body pick synchronization, and wraps lines seamlessly across tile edges (`Straight`, `Half-Drop`, `Brick 1/3`, `Brick 1/4`, `Mirror`).
- **Connectivity & CAD Fill Mode (`4-way` vs `8-way`)**:
  - `8-Connected`: Allows diagonal pixel steps (thinnest look); blocks `4-way` CAD flood fills.
  - `4-Connected`: Bridges diagonal corners so lines are 100% leak-proof against `8-way` CAD flood fills.
- **Cleanup Rules**:
  - `Min Frag N`: Drops tiny isolated dust speckles shorter than `N` pixels.
  - `Max Spur M`: Prunes loose side hairs shorter than `M` pixels.
  - `Gap G`: Closes small breaks between facing endpoints up to `G` pixels so regions seal cleanly.
  - `Spacing S`: Ensures at least `S` (`1–3`) empty pixels remain between parallel lines so adjacent threads don't merge on the loom.
  - `Min Area A`: Flags enclosed pockets smaller than `A` pixels that are too tiny to hold a weave structure.

---

## Quick Start

### Requirements
- Python 3.11+ (`Flask`, `numpy`, `opencv-python-headless`, `pillow`, `scipy`, `scikit-learn`)
- macOS with Xcode Command Line Tools (`clang`) to build the native `Dotline.app` wrapper (optional; works in Chrome/browser app-mode on any OS).

### Run as Desktop App
```bash
# Build native macOS Dotline.app
bash desktop/build_app.sh
open Dotline.app
```

Or launch directly from Python:
```bash
python3 run_dotline.py
```

### Run Automated Tests
```bash
python3 -m unittest discover -s tests -v
```

---

## Future AI & Feature Roadmap
Dotline is intentionally built in **Python** with modular registries (`dotline/ai/`, `dotline/engine/`, `dotline/formats/`). See [Architecture](docs/ARCHITECTURE.md) and [Roadmap](docs/ROADMAP.md) for plugging in PyTorch / ONNX / ControlNet / Segment Anything / Gemini Vision models.
