# Quality gates

Run visual QA and editability QA separately. A visually similar deck can still be one flat image, while a highly editable deck can still look wrong.

## Mode thresholds

| Gate | balanced | fidelity | editability |
| --- | ---: | ---: | ---: |
| High-confidence text exact match | 1.00 | 1.00 | 1.00 |
| Weighted visual similarity | 0.95 | 0.97 | 0.92 |
| Major-region similarity | 0.93 | 0.96 | 0.90 |
| Non-photo editable area | 0.95 | 0.90 | 0.98 |
| Unintended overflow or overlap | 0 | 0 | 0 |

Treat thresholds as gates, not marketing claims. Recalibrate them only against a versioned golden set rendered by the same application.

## Visual score

`compare_render.py` reports:

- luminance structural similarity;
- edge precision, recall, and F1;
- normalized RGB error and color similarity;
- changed-pixel ratio;
- bounding boxes for the largest difference regions;
- a heatmap PNG.

Compute the weighted score as `0.50 × structural + 0.30 × edge_f1 + 0.20 × color_similarity`.

## Text gate

- Compare every high-confidence OCR token with text extracted from the PPTX.
- Preserve Japanese punctuation and explicit line breaks.
- Treat missing, added, or altered high-confidence text as a hard failure.
- Keep low-confidence text in `needs_review`; do not invent a correction.

## Editability gate

- Count native text/shape/connector/table/chart elements in OOXML.
- Count images and calculate their slide-area coverage.
- Reject a picture covering 90% or more of a slide unless it is on a reference-only slide.
- Reconcile manifest object IDs/names and text with PPTX contents where possible.
- Run a mutation smoke test when risk is high: change one text string, one fill, and one table cell; save, reopen, and rerender.

## Correction loop

1. Rank difference regions by affected area and edge error.
2. Assign each region to intersecting manifest object IDs.
3. Change only likely causes: bbox, font size, line spacing, margin, fill, stroke, radius, crop, or z-order.
4. Regenerate from the manifest.
5. Keep the change only if the score improves and no hard gate regresses.
6. Stop after four iterations and report unresolved regions honestly.

## Required handoff

Deliver the PPTX plus `qa-report.json`. Keep `manifest.json`, extracted assets, per-slide previews, and diff heatmaps in the retained task workspace for follow-up work.
