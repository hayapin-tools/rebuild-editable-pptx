# Manifest schema

Use one JSON manifest as the reconstruction source of truth. Keep all geometry in source-image pixels at 96 DPI. Do not write PowerPoint code until this manifest passes `validate_manifest.py`.

## Root

```json
{
  "version": "1.0",
  "mode": "balanced",
  "source": { "path": "source.png", "width": 1280, "height": 720 },
  "quality_targets": {
    "text_exact": 1.0,
    "editable_area": 0.95,
    "visual_similarity": 0.95
  },
  "slides": []
}
```

- `version`: use `1.0`.
- `mode`: use `balanced`, `fidelity`, or `editability`.
- `source`: record the untouched input and its pixel dimensions. Store a basename or a path relative to the retained task workspace; do not store a user-home absolute path in a report that may be shared.
- `slides`: add one object per output slide.

## Slide

```json
{
  "id": "slide-01",
  "width": 1280,
  "height": 720,
  "background": "#F8FAFC",
  "objects": []
}
```

Require a unique slide ID, positive dimensions, a hex background, and objects ordered by intended `z` value. The renderer creates connectors before other objects so relationship lines stay behind nodes.

## Common object fields

Every object requires:

```json
{
  "id": "unique-object-id",
  "type": "text",
  "z": 10,
  "bbox": { "x": 64, "y": 48, "w": 640, "h": 72 },
  "confidence": { "overall": 0.98, "geometry": 0.99, "style": 0.9 },
  "evidence": [
    { "kind": "ocr", "ref": "ocr-12", "confidence": 0.98 }
  ]
}
```

- Keep IDs unique within a slide and stable between iterations.
- Use finite non-negative pixel values. Keep every bbox inside the slide.
- Use confidence values from `0` to `1`.
- Record evidence. Never silently upgrade an uncertain inference to fact.

## Text

```json
{
  "id": "title",
  "type": "text",
  "z": 20,
  "bbox": { "x": 72, "y": 54, "w": 760, "h": 72 },
  "text": "画像から編集可能なPowerPointへ",
  "style": {
    "font_family": "Aptos",
    "font_size": 36,
    "bold": true,
    "italic": false,
    "color": "#0F172A",
    "align": "left",
    "vertical_align": "middle",
    "margin": 0,
    "line_spacing": 1.0,
    "wrap": false
  },
  "confidence": { "overall": 0.99, "text": 1.0, "geometry": 0.98, "style": 0.9 },
  "evidence": []
}
```

Preserve explicit `\n` line breaks. Set `wrap: false` for labels and titles that must remain on one line. Do not replace icons with Unicode glyphs.

## Shape

```json
{
  "id": "card-1",
  "type": "shape",
  "z": 10,
  "bbox": { "x": 72, "y": 170, "w": 340, "h": 240 },
  "geometry": "roundRect",
  "rotation": 0,
  "style": {
    "fill": "#FFFFFF",
    "line": { "color": "#CBD5E1", "width": 1, "style": "solid" },
    "radius": 18,
    "shadow": "shadow-sm"
  },
  "confidence": { "overall": 0.98 },
  "evidence": []
}
```

Use PowerPoint preset geometry names such as `rect`, `roundRect`, `ellipse`, `rightArrow`, and `triangle`.

## Connector or free line

Use shape-bound connectors when endpoints are known:

```json
{
  "id": "flow-1",
  "type": "connector",
  "z": 3,
  "from_id": "card-1",
  "to_id": "card-2",
  "from_side": "right",
  "to_side": "left",
  "kind": "straight",
  "style": {
    "line": { "color": "#64748B", "width": 3, "style": "solid" },
    "head": { "type": "triangle", "width": "med", "length": "med" }
  },
  "confidence": { "overall": 0.96 },
  "evidence": []
}
```

For a free line, omit endpoint IDs and provide `bbox`; the bbox start is `(x,y)` and the end is `(x+w,y+h)`.

## Image

```json
{
  "id": "exact-icon",
  "type": "image",
  "z": 30,
  "bbox": { "x": 1040, "y": 76, "w": 80, "h": 80 },
  "src": "assets/exact-icon.png",
  "role": "complex_icon",
  "fit": "contain",
  "alt": "source icon crop",
  "geometry": "rect",
  "confidence": { "overall": 0.99 },
  "evidence": []
}
```

Allow either `src` relative to the manifest or `data_url`. Require meaningful alt text and one `role`: `photo`, `screenshot`, `texture`, `complex_icon`, or `photo_background`. A full-slide image is valid only with `photo_background` when the source itself is a full-frame photo; it must remain declared raster and is excluded from editable-area scoring. Use images only for these roles.

## Table

```json
{
  "id": "comparison-table",
  "type": "table",
  "z": 25,
  "bbox": { "x": 560, "y": 190, "w": 620, "h": 300 },
  "rows": 3,
  "columns": 2,
  "values": [["項目", "状態"], ["文字", "編集可能"], ["図形", "編集可能"]],
  "column_widths": [300, 320],
  "row_heights": [72, 114, 114],
  "merges": [],
  "style": {
    "font_family": "Aptos",
    "font_size": 22,
    "color": "#0F172A",
    "fill": "#FFFFFF",
    "header_fill": "#DBEAFE",
    "border": { "color": "#94A3B8", "width": 1, "style": "solid" },
    "margin": 8
  },
  "confidence": { "overall": 0.97, "text": 1.0, "geometry": 0.96 },
  "evidence": []
}
```

Make `values` dimensions match `rows × columns`. Record merged-cell ranges as zero-based inclusive coordinates.
