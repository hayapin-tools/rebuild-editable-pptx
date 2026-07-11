#!/usr/bin/env python3
"""Validate an editable-PowerPoint reconstruction manifest.

The validator deliberately keeps geometrical-overlap findings separate from
hard errors.  An overlap can be an intentional text-on-card composition, so it
must be reviewed by a person or by the later render comparison rather than
silently classified as a failure here.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import math
import re
import sys
from pathlib import Path
from typing import Any


ALLOWED_MODES = {"balanced", "fidelity", "editability"}
ALLOWED_OBJECT_TYPES = {"text", "shape", "connector", "image", "table"}
ALLOWED_CONNECTOR_SIDES = {"left", "right", "top", "bottom"}
ALLOWED_CONNECTOR_KINDS = {"straight", "elbow", "curved"}
ALLOWED_IMAGE_ROLES = {"photo", "screenshot", "texture", "complex_icon", "photo_background"}
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?$")
DATA_IMAGE = re.compile(
    r"^data:(image/[A-Za-z0-9.+-]+);base64,([A-Za-z0-9+/=\r\n]+)$"
)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_positive(value: Any) -> bool:
    return _is_number(value) and value > 0


def _add(
    target: list[dict[str, Any]],
    code: str,
    message: str,
    path: str,
    *,
    severity: str,
    **details: Any,
) -> None:
    issue: dict[str, Any] = {
        "severity": severity,
        "code": code,
        "message": message,
        "path": path,
    }
    if details:
        issue["details"] = details
    target.append(issue)


def _error(errors: list[dict[str, Any]], code: str, message: str, path: str, **details: Any) -> None:
    _add(errors, code, message, path, severity="error", **details)


def _warning(
    warnings: list[dict[str, Any]], code: str, message: str, path: str, **details: Any
) -> None:
    _add(warnings, code, message, path, severity="warning", **details)


def _validate_confidence(
    confidence: Any,
    path: str,
    errors: list[dict[str, Any]],
    *,
    require_overall: bool = True,
) -> None:
    if not isinstance(confidence, dict):
        _error(errors, "invalid_confidence", "confidence must be an object", path)
        return
    if require_overall and "overall" not in confidence:
        _error(errors, "missing_confidence_overall", "confidence.overall is required", path)
    for key, value in confidence.items():
        if not _is_number(value) or not 0 <= value <= 1:
            _error(
                errors,
                "invalid_confidence",
                "confidence values must be finite numbers from 0 to 1",
                f"{path}.{key}",
                value=value,
            )


def _validate_bbox(
    bbox: Any,
    path: str,
    slide_width: float | None,
    slide_height: float | None,
    errors: list[dict[str, Any]],
) -> dict[str, float] | None:
    if not isinstance(bbox, dict):
        _error(errors, "invalid_bbox", "bbox must be an object", path)
        return None
    if any(key not in bbox for key in ("x", "y", "w", "h")):
        _error(errors, "invalid_bbox", "bbox requires x, y, w, and h", path)
        return None
    values = {key: bbox[key] for key in ("x", "y", "w", "h")}
    if any(not _is_number(value) for value in values.values()):
        _error(errors, "invalid_bbox", "bbox values must be finite numbers", path)
        return None
    x, y, width, height = (float(values[key]) for key in ("x", "y", "w", "h"))
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        _error(
            errors,
            "bbox_out_of_bounds",
            "bbox x/y must be non-negative and w/h must be positive",
            path,
            bbox=values,
        )
        return None
    if slide_width is not None and slide_height is not None:
        epsilon = 1e-6
        if x + width > slide_width + epsilon or y + height > slide_height + epsilon:
            _error(
                errors,
                "bbox_out_of_bounds",
                "bbox extends outside the slide",
                path,
                bbox=values,
                slide={"width": slide_width, "height": slide_height},
            )
    return {"x": x, "y": y, "w": width, "h": height}


def _validate_evidence(value: Any, path: str, errors: list[dict[str, Any]]) -> None:
    if not isinstance(value, list):
        _error(errors, "invalid_evidence", "evidence must be a list", path)
        return
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not isinstance(item, dict):
            _error(errors, "invalid_evidence", "each evidence item must be an object", item_path)
            continue
        if not isinstance(item.get("kind"), str) or not item["kind"].strip():
            _error(errors, "invalid_evidence", "evidence.kind is required", f"{item_path}.kind")
        if not isinstance(item.get("ref"), str) or not item["ref"].strip():
            _error(errors, "invalid_evidence", "evidence.ref is required", f"{item_path}.ref")
        if "confidence" in item:
            confidence = item["confidence"]
            if not _is_number(confidence) or not 0 <= confidence <= 1:
                _error(
                    errors,
                    "invalid_evidence_confidence",
                    "evidence confidence must be from 0 to 1",
                    f"{item_path}.confidence",
                )


def _validate_image(
    obj: dict[str, Any],
    path: str,
    manifest_path: Path | None,
    errors: list[dict[str, Any]],
) -> None:
    has_src = "src" in obj
    has_data_url = "data_url" in obj
    if has_src == has_data_url:
        _error(
            errors,
            "invalid_image_reference",
            "image requires exactly one of src or data_url",
            path,
        )
    elif has_src:
        source = obj.get("src")
        if not isinstance(source, str) or not source.strip():
            _error(errors, "invalid_image_reference", "image src must be a non-empty string", f"{path}.src")
        elif manifest_path is not None:
            source_path = Path(source).expanduser()
            if not source_path.is_absolute():
                source_path = manifest_path.resolve().parent / source_path
            if not source_path.is_file():
                _error(
                    errors,
                    "missing_image_source",
                    "referenced image file does not exist",
                    f"{path}.src",
                    resolved_path=str(source_path),
                )
    elif has_data_url:
        data_url = obj.get("data_url")
        match = DATA_IMAGE.fullmatch(data_url) if isinstance(data_url, str) else None
        if match is None:
            _error(
                errors,
                "invalid_image_data_url",
                "data_url must be a base64-encoded image data URL",
                f"{path}.data_url",
            )
        else:
            try:
                decoded = base64.b64decode(match.group(2), validate=True)
                if not decoded:
                    raise ValueError("empty payload")
            except (binascii.Error, ValueError):
                _error(
                    errors,
                    "invalid_image_data_url",
                    "data_url contains invalid or empty base64 data",
                    f"{path}.data_url",
                )
    alt = obj.get("alt")
    if not isinstance(alt, str) or len(alt.strip()) < 2:
        _error(errors, "missing_image_alt", "image alt text must be meaningful", f"{path}.alt")
    fit = obj.get("fit")
    if fit is not None and fit not in {"contain", "cover", "stretch"}:
        _error(errors, "invalid_image_fit", "image fit must be contain, cover, or stretch", f"{path}.fit")
    if obj.get("role") not in ALLOWED_IMAGE_ROLES:
        _error(
            errors,
            "invalid_image_role",
            "image role must be photo, screenshot, texture, complex_icon, or photo_background",
            f"{path}.role",
        )


def _merge_coordinates(value: Any) -> tuple[int, int, int, int] | None:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        coords = tuple(value)
    elif isinstance(value, dict):
        keys = ("start_row", "start_column", "end_row", "end_column")
        if not all(key in value for key in keys):
            return None
        coords = tuple(value[key] for key in keys)
    else:
        return None
    if any(not isinstance(coord, int) or isinstance(coord, bool) for coord in coords):
        return None
    return coords  # type: ignore[return-value]


def _validate_table(
    obj: dict[str, Any],
    path: str,
    bbox: dict[str, float] | None,
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> None:
    rows, columns = obj.get("rows"), obj.get("columns")
    if not isinstance(rows, int) or isinstance(rows, bool) or rows <= 0:
        _error(errors, "invalid_table_rows", "table rows must be a positive integer", f"{path}.rows")
    if not isinstance(columns, int) or isinstance(columns, bool) or columns <= 0:
        _error(errors, "invalid_table_columns", "table columns must be a positive integer", f"{path}.columns")

    values = obj.get("values")
    values_valid = isinstance(values, list) and isinstance(rows, int) and rows > 0 and len(values) == rows
    if values_valid and isinstance(columns, int) and columns > 0:
        values_valid = all(isinstance(row, list) and len(row) == columns for row in values)
    if not values_valid:
        _error(
            errors,
            "table_values_dimensions",
            "table values must have exactly rows x columns cells",
            f"{path}.values",
        )

    for key, expected, dimension in (
        ("column_widths", columns, "w"),
        ("row_heights", rows, "h"),
    ):
        sizes = obj.get(key)
        if (
            not isinstance(expected, int)
            or expected <= 0
            or not isinstance(sizes, list)
            or len(sizes) != expected
            or any(not _is_positive(size) for size in sizes)
        ):
            _error(
                errors,
                f"table_{key}",
                f"{key} must contain one positive number per table dimension",
                f"{path}.{key}",
            )
        elif bbox is not None:
            delta = abs(sum(float(size) for size in sizes) - bbox[dimension])
            if delta > max(1.0, bbox[dimension] * 0.002):
                _warning(
                    warnings,
                    f"table_{key}_sum",
                    f"{key} total differs from the table bbox",
                    f"{path}.{key}",
                    total=sum(sizes),
                    bbox_dimension=bbox[dimension],
                )

    merges = obj.get("merges")
    if not isinstance(merges, list):
        _error(errors, "invalid_table_merges", "table merges must be a list", f"{path}.merges")
        return
    occupied: set[tuple[int, int]] = set()
    for index, merge in enumerate(merges):
        merge_path = f"{path}.merges[{index}]"
        coords = _merge_coordinates(merge)
        if coords is None:
            _error(
                errors,
                "invalid_table_merge",
                "merge must contain zero-based start_row, start_column, end_row, end_column",
                merge_path,
            )
            continue
        start_row, start_column, end_row, end_column = coords
        if (
            not isinstance(rows, int)
            or not isinstance(columns, int)
            or start_row < 0
            or start_column < 0
            or end_row < start_row
            or end_column < start_column
            or end_row >= rows
            or end_column >= columns
        ):
            _error(
                errors,
                "table_merge_out_of_bounds",
                "merge coordinates must be an in-bounds inclusive range",
                merge_path,
                merge=list(coords),
            )
            continue
        cells = {
            (row, column)
            for row in range(start_row, end_row + 1)
            for column in range(start_column, end_column + 1)
        }
        if cells & occupied:
            _error(errors, "overlapping_table_merges", "table merge ranges overlap", merge_path)
        occupied.update(cells)


def _validate_connector(
    obj: dict[str, Any],
    path: str,
    object_ids: set[str],
    errors: list[dict[str, Any]],
) -> None:
    from_id, to_id = obj.get("from_id"), obj.get("to_id")
    has_from, has_to = "from_id" in obj, "to_id" in obj
    if has_from != has_to:
        _error(
            errors,
            "incomplete_connector_references",
            "connector must provide both from_id and to_id, or neither",
            path,
        )
    elif has_from and has_to:
        for field, target in (("from_id", from_id), ("to_id", to_id)):
            if not isinstance(target, str) or not target:
                _error(errors, "invalid_connector_target", f"{field} must be a non-empty ID", f"{path}.{field}")
            elif target not in object_ids:
                _error(
                    errors,
                    "missing_connector_target",
                    f"connector {field} does not reference an object on the same slide",
                    f"{path}.{field}",
                    referenced_id=target,
                )
        if from_id == to_id and isinstance(from_id, str):
            _error(errors, "self_connector", "connector endpoints must reference different objects", path)
        for side_field in ("from_side", "to_side"):
            if side_field not in obj:
                _error(
                    errors,
                    "missing_connector_side",
                    "bound connectors require from_side and to_side",
                    f"{path}.{side_field}",
                )
            elif obj[side_field] not in ALLOWED_CONNECTOR_SIDES:
                _error(
                    errors,
                    "invalid_connector_side",
                    "connector side must be left, right, top, or bottom",
                    f"{path}.{side_field}",
                )
    elif "bbox" not in obj:
        _error(errors, "missing_bbox", "a free connector requires bbox", f"{path}.bbox")

    kind = obj.get("kind")
    if kind is not None and kind not in ALLOWED_CONNECTOR_KINDS:
        _error(errors, "invalid_connector_kind", "unsupported connector kind", f"{path}.kind")


def _append_overlap_warnings(
    entries: list[tuple[str, dict[str, float]]],
    slide_path: str,
    warnings: list[dict[str, Any]],
) -> None:
    for first_index, (first_id, first) in enumerate(entries):
        for second_id, second in entries[first_index + 1 :]:
            left = max(first["x"], second["x"])
            top = max(first["y"], second["y"])
            right = min(first["x"] + first["w"], second["x"] + second["w"])
            bottom = min(first["y"] + first["h"], second["y"] + second["h"])
            if right <= left or bottom <= top:
                continue
            area = (right - left) * (bottom - top)
            smaller_area = min(first["w"] * first["h"], second["w"] * second["h"])
            _warning(
                warnings,
                "bbox_overlap",
                "object bounding boxes overlap; intentionality cannot be inferred",
                f"{slide_path}.objects",
                object_ids=[first_id, second_id],
                intersection={"x": left, "y": top, "w": right - left, "h": bottom - top},
                overlap_of_smaller=round(area / smaller_area, 6) if smaller_area else 0.0,
            )


def validate_manifest(
    manifest: Any,
    manifest_path: str | Path | None = None,
    *,
    strict_overlaps: bool = False,
) -> dict[str, Any]:
    """Return a machine-readable validation report for *manifest*."""

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    path_obj = Path(manifest_path) if manifest_path is not None else None
    slide_count = 0
    object_count = 0

    if not isinstance(manifest, dict):
        _error(errors, "invalid_root", "manifest root must be an object", "$")
        return {
            "valid": False,
            "errors": errors,
            "warnings": warnings,
            "summary": {"slides": 0, "objects": 0, "errors": 1, "warnings": 0},
        }

    if manifest.get("version") != "1.0":
        _error(errors, "unsupported_version", "manifest version must be 1.0", "$.version")
    if manifest.get("mode") not in ALLOWED_MODES:
        _error(errors, "invalid_mode", "mode must be balanced, fidelity, or editability", "$.mode")

    source = manifest.get("source")
    if not isinstance(source, dict):
        _error(errors, "invalid_source", "source must be an object", "$.source")
    else:
        if not isinstance(source.get("path"), str) or not source["path"].strip():
            _error(errors, "invalid_source_path", "source.path is required", "$.source.path")
        elif path_obj is not None:
            source_path = Path(source["path"]).expanduser()
            if not source_path.is_absolute():
                source_path = path_obj.resolve().parent / source_path
            if not source_path.is_file():
                _warning(
                    warnings,
                    "source_not_found",
                    "source image is not present yet; keep this unresolved until reconstruction QA",
                    "$.source.path",
                    resolved_path=str(source_path),
                )
        for dimension in ("width", "height"):
            if not _is_positive(source.get(dimension)):
                _error(
                    errors,
                    "invalid_source_dimension",
                    "source dimensions must be positive finite numbers",
                    f"$.source.{dimension}",
                )

    targets = manifest.get("quality_targets")
    if not isinstance(targets, dict):
        _error(errors, "invalid_quality_targets", "quality_targets must be an object", "$.quality_targets")
    else:
        for name in ("text_exact", "editable_area", "visual_similarity"):
            value = targets.get(name)
            if not _is_number(value) or not 0 <= value <= 1:
                _error(
                    errors,
                    "invalid_quality_target",
                    "quality targets must be from 0 to 1",
                    f"$.quality_targets.{name}",
                )

    slides = manifest.get("slides")
    if not isinstance(slides, list) or not slides:
        _error(errors, "invalid_slides", "slides must be a non-empty list", "$.slides")
        slides = []
    slide_count = len(slides)
    seen_slide_ids: set[str] = set()

    for slide_index, slide in enumerate(slides):
        slide_path = f"$.slides[{slide_index}]"
        if not isinstance(slide, dict):
            _error(errors, "invalid_slide", "each slide must be an object", slide_path)
            continue
        slide_id = slide.get("id")
        if not isinstance(slide_id, str) or not slide_id.strip():
            _error(errors, "invalid_slide_id", "slide id must be a non-empty string", f"{slide_path}.id")
        elif slide_id in seen_slide_ids:
            _error(errors, "duplicate_slide_id", "slide ids must be unique", f"{slide_path}.id", id=slide_id)
        else:
            seen_slide_ids.add(slide_id)

        width = slide.get("width")
        height = slide.get("height")
        if not _is_positive(width):
            _error(errors, "invalid_slide_dimension", "slide width must be positive", f"{slide_path}.width")
        if not _is_positive(height):
            _error(errors, "invalid_slide_dimension", "slide height must be positive", f"{slide_path}.height")
        numeric_width = float(width) if _is_positive(width) else None
        numeric_height = float(height) if _is_positive(height) else None
        if not isinstance(slide.get("background"), str) or not HEX_COLOR.fullmatch(slide["background"]):
            _error(
                errors,
                "invalid_background",
                "slide background must be a six- or eight-digit hex color",
                f"{slide_path}.background",
            )

        objects = slide.get("objects")
        if not isinstance(objects, list):
            _error(errors, "invalid_objects", "slide objects must be a list", f"{slide_path}.objects")
            continue
        object_count += len(objects)
        object_ids = {
            obj.get("id")
            for obj in objects
            if isinstance(obj, dict) and isinstance(obj.get("id"), str) and obj["id"]
        }
        seen_object_ids: set[str] = set()
        overlap_entries: list[tuple[str, dict[str, float]]] = []
        last_z: float | None = None

        for object_index, obj in enumerate(objects):
            object_path = f"{slide_path}.objects[{object_index}]"
            if not isinstance(obj, dict):
                _error(errors, "invalid_object", "each object must be an object", object_path)
                continue
            object_id = obj.get("id")
            if not isinstance(object_id, str) or not object_id.strip():
                _error(errors, "invalid_object_id", "object id must be a non-empty string", f"{object_path}.id")
                object_id = f"<invalid-{object_index}>"
            elif object_id in seen_object_ids:
                _error(
                    errors,
                    "duplicate_object_id",
                    "object ids must be unique within a slide",
                    f"{object_path}.id",
                    id=object_id,
                )
            else:
                seen_object_ids.add(object_id)

            object_type = obj.get("type")
            if object_type not in ALLOWED_OBJECT_TYPES:
                _error(
                    errors,
                    "invalid_object_type",
                    "unsupported object type",
                    f"{object_path}.type",
                    value=object_type,
                )

            z_value = obj.get("z")
            if not _is_number(z_value):
                _error(errors, "invalid_z", "z must be a finite number", f"{object_path}.z")
            else:
                numeric_z = float(z_value)
                if last_z is not None and numeric_z < last_z:
                    _warning(
                        warnings,
                        "objects_not_z_ordered",
                        "objects are not ordered by non-decreasing z; renderer must sort them",
                        f"{object_path}.z",
                        previous_z=last_z,
                        z=numeric_z,
                    )
                last_z = numeric_z

            _validate_confidence(obj.get("confidence"), f"{object_path}.confidence", errors)
            if "evidence" not in obj:
                _error(errors, "missing_evidence", "object evidence is required", f"{object_path}.evidence")
            else:
                _validate_evidence(obj["evidence"], f"{object_path}.evidence", errors)

            bound_connector = object_type == "connector" and "from_id" in obj and "to_id" in obj
            bbox: dict[str, float] | None = None
            if "bbox" in obj:
                bbox = _validate_bbox(obj["bbox"], f"{object_path}.bbox", numeric_width, numeric_height, errors)
            elif not bound_connector:
                _error(errors, "missing_bbox", "object requires bbox", f"{object_path}.bbox")
            if bbox is not None and object_type != "connector":
                overlap_entries.append((object_id, bbox))

            if object_type == "text" and not isinstance(obj.get("text"), str):
                _error(errors, "invalid_text", "text object requires a text string", f"{object_path}.text")
            elif object_type == "shape" and (
                not isinstance(obj.get("geometry"), str) or not obj["geometry"].strip()
            ):
                _error(errors, "invalid_shape_geometry", "shape requires geometry", f"{object_path}.geometry")
            elif object_type == "connector":
                _validate_connector(obj, object_path, object_ids, errors)
            elif object_type == "image":
                _validate_image(obj, object_path, path_obj, errors)
            elif object_type == "table":
                _validate_table(obj, object_path, bbox, errors, warnings)

        _append_overlap_warnings(overlap_entries, slide_path, warnings)

    if strict_overlaps:
        retained_warnings: list[dict[str, Any]] = []
        for issue in warnings:
            if issue["code"] == "bbox_overlap":
                converted = dict(issue)
                converted["severity"] = "error"
                converted["message"] = f"Strict overlap mode: {converted['message']}"
                errors.append(converted)
            else:
                retained_warnings.append(issue)
        warnings = retained_warnings

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "slides": slide_count,
            "objects": object_count,
            "errors": len(errors),
            "warnings": len(warnings),
        },
    }


def _write_report(report: dict[str, Any], output: Path | None) -> None:
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Path to manifest.json")
    parser.add_argument("--output", type=Path, help="Also write the JSON report to this path")
    parser.add_argument(
        "--strict-overlaps",
        action="store_true",
        help="Convert otherwise-reviewable overlap warnings into failures",
    )
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        report = {
            "valid": False,
            "errors": [
                {
                    "severity": "error",
                    "code": "manifest_read_error",
                    "message": str(exc),
                    "path": "$",
                }
            ],
            "warnings": [],
            "summary": {"slides": 0, "objects": 0, "errors": 1, "warnings": 0},
        }
        _write_report(report, args.output)
        return 2
    report = validate_manifest(
        manifest,
        manifest_path=args.manifest,
        strict_overlaps=args.strict_overlaps,
    )
    _write_report(report, args.output)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
