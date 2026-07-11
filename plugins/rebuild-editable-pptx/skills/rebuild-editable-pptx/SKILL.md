---
name: rebuild-editable-pptx
description: Convert one or more slide images, screenshots, PNG, JPEG, or WebP files into high-fidelity editable PowerPoint (.pptx) slides using native text, shapes, connectors, and tables plus isolated raster assets, with OCR/layout evidence, render-diff iteration, and OOXML editability QA. Use when a user asks to make an image editable in PowerPoint, reconstruct a flattened slide, convert AI-generated slide images to PPTX, batch-convert slide screenshots, or says「画像を編集可能なパワーポイントにして」「画像スライドをPPTX化して」.
---

# Rebuild editable PPTX

Flattened slide images cannot reveal the original object tree. Reconstruct the visible result into the smallest practical set of editable PowerPoint objects, preserve uncertain evidence, and prove both visual fidelity and editability.

## Load the required references

Read these files before working:

1. Read [manifest-schema.md](references/manifest-schema.md) before writing a manifest.
2. Read [quality-gates.md](references/quality-gates.md) before choosing thresholds or delivering output.
3. Read [workflow.md](references/workflow.md) for commands, runtime discovery, and correction-loop details.
4. Load the available Presentations skill and follow its current `@oai/artifact-tool`, rendering, and full-size QA requirements.

## Keep these rules non-negotiable

- Keep the source image unchanged.
- Inspect every source image directly at full resolution. Do not rely on OCR alone.
- Use `@oai/artifact-tool` from a JavaScript ES module for PPTX generation. Do not use `python-pptx` or PptxGenJS as the primary generator.
- Use native text for every legible text region outside an inseparable photo or screenshot.
- Use native shapes for cards, bands, circles, simple icons, dividers, arrows, and table structure when confidence is sufficient.
- Keep photos, device screenshots, textures, and complex icons as separate cropped images. Prefer a transparent crop when it does not damage edges.
- Never replace an icon with a Unicode glyph or emoji.
- Never use a full-slide screenshot as the final editable slide. Allow a declared photo background only when the source itself is a full-frame photo; exclude it from editable-area scoring.
- Create or send connectors behind node shapes. Prevent lines from crossing labels.
- Preserve explicit Japanese line breaks, punctuation, and no-break terms. Disable unwanted wrapping for one-line labels and banners.
- Keep stable IDs and object names through every iteration.
- Do not invent unreadable text, hidden chart data, source fonts, or original grouping. Mark uncertainty in the manifest and QA report.
- Keep processing local by default. Ask before sending source images to an external OCR or document-analysis service.
- Keep raw manifests, renderer summaries, and task QA private. Before attaching a report to a public issue or sending it to a third party, create a separate copy with `scripts/sanitize_report.py` and inspect the sanitized text for sensitive OCR content.

## Choose the mode

Use `balanced` unless the user specifies otherwise.

- `balanced`: target both high visual similarity and at least 95% editable non-photo area.
- `fidelity`: preserve exact complex parts as isolated raster crops; target the strictest visual score.
- `editability`: rebuild more parts as native objects; accept a small visual difference for at least 98% editable non-photo area.

Record the selected mode in `manifest.json` and `qa-report.json`.

## Run the reconstruction workflow

### 1. Create a retained task workspace

Use an external scratch workspace for intermediate files. Put only the final PPTX and explicitly requested reports in the destination. Create these subdirectories:

```text
tmp/
  analysis/
  assets/
  manifests/
  preview/
  layout/
  qa/
```

For multiple source images, sort them deterministically by filename or the user-provided order. Process slides in parallel only after defining shared fonts, colors, slide size, and naming rules.

### 2. Analyze the source

Run both `scripts/analyze_source.py` and, on macOS, `scripts/run_apple_vision_ocr.py` for independent OCR evidence, then inspect the original image with vision. If Apple Vision is unavailable, record that fact and use Tesseract plus direct inspection; do not claim dual-OCR agreement.

Classify each visible region as one of:

- native text;
- native basic shape;
- native connector or free line;
- native table;
- editable grouped shapes for a chart or simple icon;
- isolated raster asset;
- unresolved and requiring review.

Treat OCR and contour output as evidence, not as the final structure. Merge split OCR tokens into intended text boxes, preserve visible line breaks, and cross-check every Japanese string against the source.

### 3. Build and validate the manifest

Write one manifest for the task. Include source dimensions, object type, bbox, z-order, style, confidence, and evidence for every object.

Run `scripts/validate_manifest.py`. Fix every error before generating a deck. Review warnings about overlaps, low confidence, and raster coverage; mark intentional overlap explicitly in the manifest when supported rather than ignoring it.

### 4. Extract only complex raster assets

Use `scripts/extract_asset.py` for photos, screens, textures, and complex icons. Inspect each extracted PNG at full size.

- Keep enough padding for shadows and antialiased edges.
- Reject transparency that removes the icon outline or interior light colors.
- Fall back to an opaque isolated crop if alpha removal damages the asset.
- Do not crop nearby text into an icon image.

### 5. Generate the editable PPTX

Initialize an artifact-tool workspace as described in [workflow.md](references/workflow.md), then run `scripts/render_manifest.mjs`.

Render exact source-pixel slide dimensions at 96 DPI. Preserve object names. Build free connectors first or send connected lines behind shapes. Use explicit text boxes and fixed line breaks rather than letting PowerPoint choose new wrapping.

For charts with unreadable or ambiguous data, rebuild visible bars, axes, labels, and legends as editable shapes instead of inventing a native chart dataset. For ambiguous tables, prefer cell shapes plus native text over a single table image.

### 6. Run both QA gates

Render every slide and inspect each image at full size.

Run:

- `scripts/compare_render.py` for structural, edge, color, changed-pixel, and difference-region evidence;
- `scripts/validate_pptx.py` for OOXML element counts, text reconciliation, picture coverage, and full-slide-image detection;
- the Presentations skill overflow test for content outside the canvas.

The analysis and QA scripts must emit basenames rather than absolute source or output paths. Keep the raw artifact-tool renderer summary private because its resolved package evidence is intentionally machine-specific.

Do not call the result complete because PowerPoint objects are selectable. Require both visual and editability gates to pass.

### 7. Correct only the failing regions

Run at most four correction iterations.

1. Rank the largest difference regions.
2. Map each region to intersecting manifest object IDs.
3. Change only the probable cause: bbox, font, font size, line spacing, margin, fill, stroke, radius, crop, or z-order.
4. Regenerate from the manifest.
5. Keep the change only when the weighted score improves and no hard gate regresses.

If a gate still fails after four iterations, deliver only when the user accepts the limitation; otherwise report the unresolved regions and the closest safe output.

## Enforce the final acceptance gate

Before calling the task complete, require all of the following:

- The renderer summary identifies `@oai/artifact-tool` and includes its resolved package entry.
- The deck was generated by `scripts/render_manifest.mjs`; do not write or run an ad-hoc `create_ppt.py`.
- `validate_pptx.py` returns `passed: true`, an empty `errors` array, a passing `text_gate`, and no `unexpected_text` entries.
- `manifest_reconciliation.missing_object_names` is empty for every stable manifest object that should appear in OOXML.
- A manifest image object is emitted as a `p:pic`; never recreate it as a checkmark, emoji, or other text glyph.
- Any LibreOffice/PowerPoint renderer crash is reported as an environment warning, not hidden. Artifact-tool preview, visual QA, and OOXML QA must still pass.

If any item fails, return a failed QA report instead of presenting a partially acceptable PPTX as complete.

## Coordinate multiple slides

When subagents are available, delegate one slide or a small slide group per worker. Give each worker the source image, shared style contract, output manifest fragment path, and this skill only. Do not expose expected output object counts.

Use one independent final reviewer for the complete deck. The reviewer must check cross-slide font mapping, colors, object naming, raster policy, and QA thresholds without being told which areas were difficult.

## Deliver the result

Return the final PPTX and a concise QA summary. Provide `qa-report.json` when requested or when any warning remains. Retain the manifest, extracted assets, full-size previews, layout exports, and diff heatmaps in the task workspace for follow-up edits.

When the report will leave the user's private task context, create a separate share-safe copy:

```bash
python3 "$SKILL_DIR/scripts/sanitize_report.py" \
  "$TMP_DIR/qa/qa-report.json" \
  --output "$TMP_DIR/qa/qa-report.share-safe.json"
```

Never overwrite the raw report. Inspect the share-safe copy because automated redaction cannot determine whether OCR text itself contains confidential information.

State clearly:

- which regions remain raster images;
- whether every high-confidence text string matched;
- the visual and editable-area scores;
- any unresolved font substitution or low-confidence region;
- which application rendered the final verification.
