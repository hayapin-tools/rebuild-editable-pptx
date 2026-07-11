# Rebuild Editable PPTX Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** スライド画像を高忠実かつ編集可能な PowerPoint に再構築し、視覚一致と編集可能性を機械検証する Codex スキルを作る。

**Architecture:** OCR・画像解析の証拠を `manifest.json` に集約し、`@oai/artifact-tool` の決定的な生成器で PPTX を作る。元画像との視覚差分と OOXML 構造検査を別ゲートにし、manifest の対象要素だけを反復修正する。

**Tech Stack:** Codex skills, Python 3, OpenCV, Pillow, Tesseract CLI, JavaScript ES modules, `@oai/artifact-tool`, OOXML, LibreOffice/PowerPoint rendering

---

### Task 1: Initialize the skill

**Files:**
- Create: `rebuild-editable-pptx/SKILL.md`
- Create: `rebuild-editable-pptx/agents/openai.yaml`
- Create: `rebuild-editable-pptx/scripts/`
- Create: `rebuild-editable-pptx/references/`

**Step 1:** Run `init_skill.py rebuild-editable-pptx --path . --resources scripts,references` with Japanese UI metadata.

**Step 2:** Run `quick_validate.py rebuild-editable-pptx` and confirm that only template TODOs remain.

### Task 2: Define the manifest contract

**Files:**
- Create: `rebuild-editable-pptx/references/manifest-schema.md`
- Create: `rebuild-editable-pptx/references/quality-gates.md`
- Create: `rebuild-editable-pptx/tests/fixtures/sample-manifest.json`

**Step 1:** Write a fixture containing text, shapes, a connector, an image, and a native table.

**Step 2:** Document required IDs, pixel coordinates, z-order, styles, confidence, and evidence fields.

**Step 3:** Validate that the fixture represents a 1280×720 slide with no out-of-bounds objects.

### Task 3: Implement source analysis and asset extraction

**Files:**
- Create: `rebuild-editable-pptx/scripts/analyze_source.py`
- Create: `rebuild-editable-pptx/scripts/extract_asset.py`
- Create: `rebuild-editable-pptx/tests/test_image_tools.py`

**Step 1:** Write tests for metadata, dominant colors, OCR TSV parsing, geometry candidates, padded crops, and background removal.

**Step 2:** Run `python3 -m unittest rebuild-editable-pptx/tests/test_image_tools.py -v` and confirm failure before implementation.

**Step 3:** Implement the smallest CLI and library functions that make the tests pass.

**Step 4:** Run the tests again and confirm PASS.

### Task 4: Implement manifest validation

**Files:**
- Create: `rebuild-editable-pptx/scripts/validate_manifest.py`
- Create: `rebuild-editable-pptx/tests/test_validate_manifest.py`

**Step 1:** Write failing tests for duplicate IDs, invalid bbox, missing image assets, unresolved connectors, invalid table dimensions, and out-of-bounds objects.

**Step 2:** Implement JSON validation without requiring third-party schema packages.

**Step 3:** Run the unit tests and validate the sample fixture.

### Task 5: Implement editable PPTX rendering

**Files:**
- Create: `rebuild-editable-pptx/scripts/render_manifest.mjs`
- Test: `rebuild-editable-pptx/tests/fixtures/sample-manifest.json`

**Step 1:** Initialize an external artifact-tool workspace under `/tmp`.

**Step 2:** Render connectors first, then shapes, text, images, and tables by z-order while preserving stable names.

**Step 3:** Export PPTX, per-slide PNG, layout JSON, and inspect NDJSON.

**Step 4:** Run the renderer on the sample fixture and confirm all files are created.

### Task 6: Implement visual and editability QA

**Files:**
- Create: `rebuild-editable-pptx/scripts/compare_render.py`
- Create: `rebuild-editable-pptx/scripts/validate_pptx.py`
- Create: `rebuild-editable-pptx/tests/test_quality_tools.py`

**Step 1:** Write tests for identical images, shifted elements, different-size inputs, editability counts, and full-slide-image detection.

**Step 2:** Implement SSIM-like luminance similarity, edge F1, color similarity, diff heatmap, and connected error regions.

**Step 3:** Implement OOXML counts and manifest-to-PPTX text/object reconciliation.

**Step 4:** Run all QA tests and confirm PASS.

### Task 7: Write the operational skill

**Files:**
- Modify: `rebuild-editable-pptx/SKILL.md`
- Create: `rebuild-editable-pptx/references/workflow.md`

**Step 1:** Encode the balanced/fidelity/editability routing rules.

**Step 2:** Require direct image inspection, manifest-first authoring, no glyph icons, no full-slide image, and bounded correction loops.

**Step 3:** Add exact commands for analysis, rendering, comparison, OOXML audit, and final verification.

**Step 4:** Keep SKILL.md below 500 lines and move detailed schema/QA instructions to references.

### Task 8: Integration and forward test

**Files:**
- Create: `rebuild-editable-pptx/tests/fixtures/source-reference.png`
- Create: `rebuild-editable-pptx/tests/output/` during tests only

**Step 1:** Render the sample manifest to a source PNG and PPTX.

**Step 2:** Run image analysis, manifest validation, PPTX rendering, visual comparison, and OOXML audit end to end.

**Step 3:** Inspect every rendered slide at full size and fix overlap, clipping, and wrapping.

**Step 4:** Ask a fresh subagent to use the skill with only the source image and output folder.

**Step 5:** Review the raw output, tighten the skill, rerun the regression tests, and delete contaminated forward-test scratch artifacts.

### Task 9: Final validation

**Files:**
- Modify as needed: `rebuild-editable-pptx/**`

**Step 1:** Run all Python tests.

**Step 2:** Run `quick_validate.py rebuild-editable-pptx`.

**Step 3:** Run PowerPoint overflow checks and open/render compatibility checks.

**Step 4:** Confirm `git diff --check`, inspect the final tree, and record verified results in the project log.
