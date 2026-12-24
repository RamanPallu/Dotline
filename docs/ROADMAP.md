# Dotline AI & Future Expansion Roadmap

Because Dotline's backend is built in **Python**, new AI models and advanced Jacquard CAD features can be integrated incrementally without rewriting the desktop studio.

## 1. Plugging In Deep Learning / AI Sketch Models (`dotline/ai/`)

Implement `BaseSketchExtractor` and register it with `default_registry`:

```python
from dotline.ai import BaseSketchExtractor, ExtractionConfig, ExtractionResult, default_registry

class CustomSareeLineAI(BaseSketchExtractor):
    extractor_id = "saree_controlnet_v1"
    display_name = "AI Saree Line Extractor (PyTorch)"
    is_ai_model = True

    @classmethod
    def is_available(cls) -> bool:
        # Check torch + local checkpoint presence
        return True

    def extract(self, image_rgb, config: ExtractionConfig | None = None) -> ExtractionResult:
        # 1. Run PyTorch / ONNX / Gemini model to produce crisp sketch & foreground mask
        # 2. Return ExtractionResult(drawing_gray=..., foreground_mask=..., brocade_binary=..., ...)
        ...

default_registry.register(CustomSareeLineAI)
```

### Recommended Future AI Modules
- **AI Silk-Glare & Fold Removal**: Pre-processing diffusion/U-Net to flatten curved saree drape photos into orthographic 2D motifs before pixelation.
- **Motif Segmentation (SAM / Mask2Former)**: One-click isolation of Border, Body Butta, and Pallu regions from a full saree photograph.
- **Generative Border & Jaal Synthesizer**: Prompt-driven or sketch-guided generation of traditional motifs (peacocks, yali, rudraksha, mango paisley, temple gopuram).
- **Neural Super-Resolution for Low-Res WhatsApp Photos**: Clean edge-guided upscaling before loom grid quantization.

## 2. Future Jacquard CAD Extensions
- **Proprietary Binary Loom Cards**: Add exporters in `dotline/formats/` for Staubli `.jc5`, Bonas native binary `.ep`, and Grosse formats via `default_format_registry.register(...)`.
- **Multi-Layer Weave Structures**: Assign distinct weave structures (satin, twill, extra-weft zari, tissue ground) per color index instead of a single global binder.
- **Saree Full-Dhoti / 6-Yard Composition View**: Arrange Border + Body Repeat + Pallu + Blouse zones on a single sheet with automated hook allocation checks.
- **Yarn & Zari Consumption Estimator**: Calculate gram/meter estimates of silk warp, weft, and gold zari from active cell counts and EPI/PPI.
