# Workflow commands

Use this reference after reading the manifest schema and quality gates. Replace paths with absolute paths.

## 1. Discover runtimes

Prefer the workspace dependency runtime returned by Codex for Node and artifact-tool. For Python image analysis, use a Python that can import Pillow and NumPy; OpenCV is optional because the scripts degrade gracefully.

Keep the two Python roles explicit when both runtimes are installed:

```bash
PRESENTATIONS_PYTHON="/Users/<user>/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
IMAGE_PYTHON="$(command -v python3)"
```

Use `IMAGE_PYTHON` for OpenCV/Tesseract analysis and `PRESENTATIONS_PYTHON` for the Presentations container helpers.

Check local capabilities:

```bash
python3 -c "import PIL, numpy; print('image runtime ok')"
python3 -c "import cv2; print(cv2.__version__)"
tesseract --list-langs
```

Require `jpn` and `eng` for Japanese slide OCR. Use `jpn_vert` only when vertical text is present.

## 2. Prepare the task workspace

```bash
WORKSPACE="<absolute scratch workspace>"
TMP_DIR="$WORKSPACE/tmp"
mkdir -p "$TMP_DIR/analysis" "$TMP_DIR/assets" "$TMP_DIR/manifests" "$TMP_DIR/preview" "$TMP_DIR/layout" "$TMP_DIR/qa"
```

Keep intermediate work outside a project repository when possible.

## 3. Analyze each source image

```bash
python3 "$SKILL_DIR/scripts/analyze_source.py" \
  --input "$SOURCE_IMAGE" \
  --output "$TMP_DIR/analysis/slide-01.json" \
  --languages jpn+eng

python3 "$SKILL_DIR/scripts/run_apple_vision_ocr.py" \
  --input "$SOURCE_IMAGE" \
  --output "$TMP_DIR/analysis/slide-01-apple-vision.json" \
  --languages ja-JP,en-US
```

Read both generated JSON files and inspect the original source image. The analysis files are evidence; they are not the manifest. When the OCR engines disagree, resolve the text against the pixels and keep both candidates and confidence values in the evidence trail.

Apple Vision may need approval to run outside a restricted process sandbox because the framework creates system image buffers. If the wrapper reports `CVPixelBuffer` or `GenericObjCError`, rerun the same command with the host's normal escalation flow. Do not disable sandboxing through an undocumented workaround.

## 4. Extract a raster asset

Use source-pixel coordinates:

```bash
python3 "$SKILL_DIR/scripts/extract_asset.py" \
  --input "$SOURCE_IMAGE" \
  --output "$TMP_DIR/assets/icon-01.png" \
  --bbox 120,180,96,96 \
  --padding 8 \
  --remove-background auto
```

Inspect the output. If transparency damages the object, rerun with `--remove-background none`.

## 5. Validate the manifest

```bash
python3 "$SKILL_DIR/scripts/validate_manifest.py" \
  "$TMP_DIR/manifests/manifest.json" \
  --output "$TMP_DIR/qa/manifest-validation.json"
```

Fix errors before continuing. Review warnings rather than suppressing them globally.

## 6. Initialize artifact-tool and render

Locate the active Presentations skill directory and initialize the temporary Node workspace with its setup helper:

```bash
node "$PRESENTATIONS_SKILL_DIR/container_tools/setup_artifact_tool_workspace.mjs" \
  --workspace "$TMP_DIR"
```

Run the renderer with the artifact-tool workspace as the current directory so the bundled package resolves:

```bash
cd "$TMP_DIR"
node "$SKILL_DIR/scripts/render_manifest.mjs" \
  --manifest "$TMP_DIR/manifests/manifest.json" \
  --output "$FINAL_PPTX" \
  --preview-dir "$TMP_DIR/preview" \
  --layout-dir "$TMP_DIR/layout" \
  --inspect "$TMP_DIR/qa/inspect.ndjson" \
  > "$TMP_DIR/qa/renderer-summary.json"
```

Read `renderer-summary.json` and require `renderer` to be `@oai/artifact-tool`. A custom Python deck builder or another PPTX library is not an acceptable substitute.

Do not substitute another PPTX library when artifact-tool setup fails. Diagnose the workspace or ask for approval if a required dependency is unavailable.

## 7. Compare the render

Run once per slide using the rendered PNG at the same pixel dimensions as the source:

```bash
python3 "$SKILL_DIR/scripts/compare_render.py" \
  "$SOURCE_IMAGE" \
  "$TMP_DIR/preview/slide-01.png" \
  --output "$TMP_DIR/qa/slide-01-visual.json" \
  --heatmap "$TMP_DIR/qa/slide-01-diff.png"
```

Use the mode threshold from `quality-gates.md` and the manifest. Inspect the heatmap plus the original and rendered slide at full size.

## 8. Audit editability

```bash
python3 "$SKILL_DIR/scripts/validate_pptx.py" \
  "$FINAL_PPTX" \
  --manifest "$TMP_DIR/manifests/manifest.json" \
  --output "$TMP_DIR/qa/editability.json"
```

Require `passed: true`, `errors: []`, `text_gate.passed: true`, no `unexpected_text`, and no missing stable object names. A Unicode checkmark used in place of a declared image is a hard failure.

Also run the active Presentations skill overflow checker with the bundled workspace Python (the system Python may not have `pdf2image`):

```bash
"$PRESENTATIONS_PYTHON" "$PRESENTATIONS_SKILL_DIR/container_tools/slides_test.py" "$FINAL_PPTX"
```

## 9. Assemble the QA report

Combine manifest validation, per-slide visual reports, editability audit, overflow output, renderer identity, and unresolved warnings into `qa-report.json`. Do not average away a hard failure.

Suggested status values:

- `pass`: every hard gate passed;
- `pass_with_warnings`: hard gates passed and only declared low-confidence regions remain;
- `fail`: one or more hard gates failed.

The individual analysis and QA tools emit basenames rather than absolute paths. The renderer summary remains private because `artifact_tool_entry` must prove the exact resolved package. Before sharing any combined report outside the private task context, create a separate sanitized copy:

```bash
python3 "$SKILL_DIR/scripts/sanitize_report.py" \
  "$TMP_DIR/qa/qa-report.json" \
  --output "$TMP_DIR/qa/qa-report.share-safe.json"
```

Inspect the sanitized copy before sharing. The sanitizer removes path fields, email addresses, and common secret formats, but cannot identify confidential content inside OCR text.

## 10. Final compatibility check

Prefer verification in the user's target application. When PowerPoint is available, open the final deck and confirm there is no repair dialog, font substitution surprise, clipping, or changed line break. Use LibreOffice rendering only as a fallback or a second compatibility signal; do not treat it as identical to PowerPoint.
