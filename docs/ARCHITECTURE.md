# Dotline Architecture

Dotline separates **textile math & computer vision** (Python), **file format codecs** (Python), **desktop UX** (HTML5 Canvas / Vanilla JS), and **OS windowing** (native Cocoa `WKWebView` wrapper).

```
Dotline.app (Cocoa + WKWebView)  <-- HTTP/JSON + Native Save Bridge -->  dotline.server (Flask)
                                                                              │
            ┌─────────────────────────┬───────────────────────┬───────────────┴──────────────┐
            ▼                         ▼                       ▼                              ▼
     dotline.ai                dotline.engine          dotline.formats               dotline.core
  (Sketch/AI Hooks)        (Thinning, Jaal, Floats,     (BMP, JPG, WIF,             (LoomSpec, Presets,
                            Resizer, ClothSim, Snap)     EP, SVG, CSV, .dotline)     DotlineProject)
```

## Module Responsibilities

- `dotline/core/`
  - `loom.py`: `LoomSpec` (EPI, PPI, width, hooks) and weave-as-seen physical proportion calculations.
  - `project.py`: `DotlineProject` storing `(H, W)` `uint8` indexed grid, palette, locks, and cloth metrics.
  - `presets.py`: Curated South & North Indian saree weaving presets and indexed palettes.
- `dotline/ai/`
  - `base.py`: `BaseSketchExtractor` contract (`extract(image_rgb, config) -> ExtractionResult`).
  - `registry.py`: `ExtractorRegistry` allowing runtime selection of CV or deep learning extractors.
  - `classical.py`: Offline `ClassicalSilkExtractor` using bilateral weave smoothing, Lab color-gradient edges, and adaptive foreground separation.
  - `future_hooks.py`: Extension templates for PyTorch/ONNX LineArt and Gemini Vision extractors.
- `dotline/engine/`
  - `converter.py`: Upload decoding (`1-bit`, `8-bit P`, RGB) and end-to-end photo/sketch/CAD conversion.
  - `line_cleaner.py`: Vectorized Zhang-Suen 1-px thinning, spur pruning, anti-alias fringe stripping, and de-speckling.
  - `punch_card.py`: Dedicated Single-Line CAD Punch Card converter (`continuous`, `dotted_2`, `dotted_3` topological skeleton tracing & Jacquard hook fitting).
  - `resizer.py`: `weave_ready` crisp nearest-index resizing and `miniature` stroke-preserving 1-px resizer.
  - `jaal_maker.py`: Connected-component motif extraction and periodic distance-transform ground packing.
  - `float_guard.py`: Contiguous warp/weft run-length analyzer and interior satin/twill binder.
  - `geometry.py`: Freehand stroke classifier (`line`, `box`, `diamond`, `circle`) and Bresenham/midpoint rasterizer.
  - `cloth_sim.py`: True-density woven thread simulator for client-ready `.jpg` previews.
- `dotline/formats/`
  - `registry.py`: Unified `FormatRegistry` so new proprietary loom card binaries drop in cleanly.
  - `bmp_io.py`, `raster_io.py`, `wif_io.py`, `ep_io.py`, `svg_io.py`, `spec_io.py`, `project_io.py`.
