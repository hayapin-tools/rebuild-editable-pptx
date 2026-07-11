#!/usr/bin/env python3
"""Inspect PPTX OOXML for native editability and exact manifest text."""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from xml.etree import ElementTree as ET


NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
TAG_TEXT = f"{{{NS['a']}}}t"
TAG_BREAK = f"{{{NS['a']}}}br"
TABLE_URI = "http://schemas.openxmlformats.org/drawingml/2006/table"
CHART_URI = "http://schemas.openxmlformats.org/drawingml/2006/chart"
EDITABLE_THRESHOLDS = {"balanced": 0.95, "fidelity": 0.90, "editability": 0.98}
FULL_SLIDE_PICTURE_THRESHOLD = 0.90
SLIDE_NUMBER = re.compile(r"slide(\d+)\.xml$")


def _issue(code: str, message: str, *, severity: str, **details: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"severity": severity, "code": code, "message": message}
    result.update(details)
    return result


def _slide_sort_key(path: str) -> tuple[int, str]:
    match = SLIDE_NUMBER.search(path)
    return (int(match.group(1)), path) if match else (10**9, path)


def _resolve_relationship_target(base: str, target: str) -> str:
    base_parts = list(PurePosixPath(base).parent.parts)
    for part in PurePosixPath(target).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if base_parts:
                base_parts.pop()
        else:
            base_parts.append(part)
    return "/".join(base_parts)


def _ordered_slide_paths(archive: zipfile.ZipFile, presentation: ET.Element) -> list[str]:
    fallback = sorted(
        (
            name
            for name in archive.namelist()
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        ),
        key=_slide_sort_key,
    )
    rels_name = "ppt/_rels/presentation.xml.rels"
    if rels_name not in archive.namelist():
        return fallback
    try:
        rels = ET.fromstring(archive.read(rels_name))
    except ET.ParseError:
        return fallback
    targets = {
        item.get("Id"): _resolve_relationship_target("ppt/presentation.xml", item.get("Target", ""))
        for item in rels.findall("pr:Relationship", NS)
    }
    relationship_attr = f"{{{NS['r']}}}id"
    ordered = [
        targets.get(item.get(relationship_attr))
        for item in presentation.findall(".//p:sldIdLst/p:sldId", NS)
    ]
    result = [path for path in ordered if path in fallback]
    return result if len(result) == len(fallback) else fallback


def _paragraph_text(paragraph: ET.Element) -> str:
    parts: list[str] = []
    for element in paragraph.iter():
        if element.tag == TAG_TEXT:
            parts.append(element.text or "")
        elif element.tag == TAG_BREAK:
            parts.append("\n")
    return "".join(parts)


def _text_from_container(container: ET.Element) -> str:
    paragraphs = container.findall(".//a:p", NS)
    return "\n".join(_paragraph_text(paragraph) for paragraph in paragraphs)


def _text_units(slide: ET.Element) -> list[str]:
    units: list[str] = []
    for shape in slide.findall(".//p:sp", NS) + slide.findall(".//p:cxnSp", NS):
        text_body = shape.find("p:txBody", NS)
        if text_body is not None:
            value = _text_from_container(text_body)
            if value:
                units.append(value)
    for cell in slide.findall(".//a:tbl/a:tr/a:tc", NS):
        value = _text_from_container(cell)
        if value:
            units.append(value)
    return units


def _element_names(slide: ET.Element) -> list[dict[str, str]]:
    specs = (
        ("shape", ".//p:sp", "p:nvSpPr/p:cNvPr"),
        ("connector", ".//p:cxnSp", "p:nvCxnSpPr/p:cNvPr"),
        ("picture", ".//p:pic", "p:nvPicPr/p:cNvPr"),
        ("graphic_frame", ".//p:graphicFrame", "p:nvGraphicFramePr/p:cNvPr"),
    )
    names: list[dict[str, str]] = []
    for element_type, query, name_query in specs:
        for element in slide.findall(query, NS):
            properties = element.find(name_query, NS)
            if properties is None:
                continue
            name = properties.get("name", "")
            description = properties.get("descr", "")
            title = properties.get("title", "")
            names.append(
                {
                    "type": element_type,
                    "name": name,
                    "description": description,
                    "title": title,
                }
            )
    return names


def _xfrm_rectangle(element: ET.Element) -> tuple[float, float, float, float] | None:
    transform = element.find("p:spPr/a:xfrm", NS)
    if transform is None:
        transform = element.find("a:xfrm", NS)
    if transform is None:
        return None
    offset = transform.find("a:off", NS)
    extent = transform.find("a:ext", NS)
    if offset is None or extent is None:
        return None
    try:
        x = float(offset.get("x", "0"))
        y = float(offset.get("y", "0"))
        width = float(extent.get("cx", "0"))
        height = float(extent.get("cy", "0"))
    except ValueError:
        return None
    if width <= 0 or height <= 0 or not all(math.isfinite(value) for value in (x, y, width, height)):
        return None
    return x, y, width, height


def _clip_rectangle(
    rectangle: tuple[float, float, float, float],
    width: float,
    height: float,
) -> tuple[float, float, float, float] | None:
    x, y, rect_width, rect_height = rectangle
    left, top = max(0.0, x), max(0.0, y)
    right, bottom = min(width, x + rect_width), min(height, y + rect_height)
    if right <= left or bottom <= top:
        return None
    return left, top, right - left, bottom - top


def _union_area(rectangles: Iterable[tuple[float, float, float, float]]) -> float:
    rectangles = [rectangle for rectangle in rectangles if rectangle[2] > 0 and rectangle[3] > 0]
    if not rectangles:
        return 0.0
    x_values = sorted({x for rectangle in rectangles for x in (rectangle[0], rectangle[0] + rectangle[2])})
    area = 0.0
    for left, right in zip(x_values, x_values[1:]):
        if right <= left:
            continue
        intervals = sorted(
            (y, y + height)
            for x, y, width, height in rectangles
            if x < right and x + width > left
        )
        covered = 0.0
        if intervals:
            start, end = intervals[0]
            for next_start, next_end in intervals[1:]:
                if next_start > end:
                    covered += end - start
                    start, end = next_start, next_end
                else:
                    end = max(end, next_end)
            covered += end - start
        area += (right - left) * covered
    return area


def _intersection_area(
    first: Iterable[tuple[float, float, float, float]],
    second: Iterable[tuple[float, float, float, float]],
) -> float:
    intersections: list[tuple[float, float, float, float]] = []
    for first_rect in first:
        first_left, first_top, first_width, first_height = first_rect
        for second_rect in second:
            second_left, second_top, second_width, second_height = second_rect
            left = max(first_left, second_left)
            top = max(first_top, second_top)
            right = min(first_left + first_width, second_left + second_width)
            bottom = min(first_top + first_height, second_top + second_height)
            if right > left and bottom > top:
                intersections.append((left, top, right - left, bottom - top))
    return _union_area(intersections)


def _manifest_raster_rectangles(
    slide: dict[str, Any] | None,
    slide_width: float,
    slide_height: float,
) -> tuple[list[tuple[float, float, float, float]], list[tuple[float, float, float, float]]]:
    if not isinstance(slide, dict):
        return [], []
    manifest_width = slide.get("width")
    manifest_height = slide.get("height")
    if not isinstance(manifest_width, (int, float)) or manifest_width <= 0:
        return [], []
    if not isinstance(manifest_height, (int, float)) or manifest_height <= 0:
        return [], []
    scale_x, scale_y = slide_width / manifest_width, slide_height / manifest_height
    raster: list[tuple[float, float, float, float]] = []
    backgrounds: list[tuple[float, float, float, float]] = []
    for obj in slide.get("objects", []):
        if not isinstance(obj, dict) or obj.get("type") != "image":
            continue
        bbox = obj.get("bbox")
        if not isinstance(bbox, dict):
            continue
        try:
            rectangle = (
                float(bbox["x"]) * scale_x,
                float(bbox["y"]) * scale_y,
                float(bbox["w"]) * scale_x,
                float(bbox["h"]) * scale_y,
            )
        except (KeyError, TypeError, ValueError):
            continue
        clipped = _clip_rectangle(rectangle, slide_width, slide_height)
        if clipped is not None:
            raster.append(clipped)
            if obj.get("role") == "photo_background":
                backgrounds.append(clipped)
    return raster, backgrounds


def _manifest_text_entries(manifest: dict[str, Any] | None, threshold: float) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not isinstance(manifest, dict):
        return entries
    for slide_index, slide in enumerate(manifest.get("slides", [])):
        if not isinstance(slide, dict):
            continue
        for obj in slide.get("objects", []):
            if not isinstance(obj, dict):
                continue
            confidence = obj.get("confidence") if isinstance(obj.get("confidence"), dict) else {}
            score = confidence.get("text", confidence.get("overall", 0.0))
            if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(score):
                score = 0.0
            values: list[str] = []
            if obj.get("type") == "text" and isinstance(obj.get("text"), str):
                values = [obj["text"]]
            elif obj.get("type") == "table" and isinstance(obj.get("values"), list):
                values = [str(value) for row in obj["values"] if isinstance(row, list) for value in row if value != ""]
            for value in values:
                if not value:
                    continue
                entries.append(
                    {
                        "slide_index": slide_index,
                        "object_id": obj.get("id"),
                        "text": value,
                        "confidence": float(score),
                        "high_confidence": score >= threshold,
                    }
                )
    return entries


def _reconcile_text(
    manifest: dict[str, Any] | None,
    actual_by_slide: list[list[str]],
    threshold: float,
) -> dict[str, Any]:
    entries = _manifest_text_entries(manifest, threshold)
    missing_high: list[dict[str, Any]] = []
    needs_review: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    altered: list[dict[str, Any]] = []
    matched_high = 0
    expected_high = sum(1 for item in entries if item["high_confidence"])

    slide_indexes = set(range(len(actual_by_slide))) | {item["slide_index"] for item in entries}
    for slide_index in sorted(slide_indexes):
        expected_slide = [item for item in entries if item["slide_index"] == slide_index]
        actual = Counter(actual_by_slide[slide_index] if slide_index < len(actual_by_slide) else [])
        unmatched_high: list[dict[str, Any]] = []
        unmatched_low: list[dict[str, Any]] = []
        for item in expected_slide:
            if actual[item["text"]] > 0:
                actual[item["text"]] -= 1
                if item["high_confidence"]:
                    matched_high += 1
            elif item["high_confidence"]:
                unmatched_high.append(item)
            else:
                unmatched_low.append(item)
        remaining_actual = list(actual.elements())

        # A changed low-confidence OCR result is review material, not a hard added-text failure.
        consumed: set[int] = set()
        for low_item in unmatched_low:
            best_index = -1
            best_ratio = 0.0
            for index, value in enumerate(remaining_actual):
                if index in consumed:
                    continue
                ratio = difflib.SequenceMatcher(None, low_item["text"], value).ratio()
                if ratio > best_ratio:
                    best_index, best_ratio = index, ratio
            review = dict(low_item)
            review["reason"] = "missing_low_confidence"
            if best_index >= 0 and best_ratio >= 0.5:
                review["actual"] = remaining_actual[best_index]
                review["similarity"] = round(best_ratio, 6)
                consumed.add(best_index)
            needs_review.append(review)

        for high_item in unmatched_high:
            candidate_index = -1
            candidate_ratio = 0.0
            for index, value in enumerate(remaining_actual):
                if index in consumed:
                    continue
                ratio = difflib.SequenceMatcher(None, high_item["text"], value).ratio()
                if ratio > candidate_ratio:
                    candidate_index, candidate_ratio = index, ratio
            missing_high.append(high_item)
            if candidate_index >= 0 and candidate_ratio >= 0.5:
                altered.append(
                    {
                        "slide_index": slide_index,
                        "object_id": high_item.get("object_id"),
                        "expected": high_item["text"],
                        "actual": remaining_actual[candidate_index],
                        "similarity": round(candidate_ratio, 6),
                    }
                )
                consumed.add(candidate_index)

        for index, value in enumerate(remaining_actual):
            if index not in consumed:
                added.append({"slide_index": slide_index, "text": value})

    exact_ratio = matched_high / expected_high if expected_high else 1.0
    return {
        "passed": not missing_high and not added,
        "high_confidence_threshold": threshold,
        "expected_high_confidence": expected_high,
        "matched_high_confidence": matched_high,
        "exact_match_ratio": round(exact_ratio, 6),
        "missing_high_confidence": missing_high,
        "added_text": added,
        "possible_altered_text": altered,
        "needs_review": needs_review,
        "actual_text_by_slide": actual_by_slide,
    }


def _reconcile_names(
    manifest: dict[str, Any] | None,
    names_by_slide: list[list[dict[str, str]]],
) -> dict[str, Any]:
    matched: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    if not isinstance(manifest, dict):
        return {"matched_object_names": matched, "missing_object_names": missing, "available": False}
    for slide_index, slide in enumerate(manifest.get("slides", [])):
        if not isinstance(slide, dict):
            continue
        aliases = set()
        if slide_index < len(names_by_slide):
            for item in names_by_slide[slide_index]:
                aliases.update(value for value in (item["name"], item["description"], item["title"]) if value)
        for obj in slide.get("objects", []):
            if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
                continue
            entry = {"slide_index": slide_index, "object_id": obj["id"], "type": obj.get("type")}
            (matched if obj["id"] in aliases else missing).append(entry)
    return {"matched_object_names": matched, "missing_object_names": missing, "available": True}


def _empty_failure(pptx_path: Path, error: Exception | str) -> dict[str, Any]:
    message = str(error)
    issue = _issue("pptx_read_error", message, severity="error")
    return {
        "pptx": pptx_path.name,
        "path_scope": "basename",
        "passed": False,
        "errors": [issue],
        "warnings": [],
        "counts": {"slides": 0, "shapes": 0, "connectors": 0, "pictures": 0, "graphic_frames": 0, "tables": 0, "charts": 0, "text_runs": 0},
        "slides": [],
        "text_gate": {"passed": False, "missing_high_confidence": [], "added_text": [], "needs_review": []},
        "editability_gate": {"passed": False, "editable_area": 0.0, "full_slide_pictures": []},
        "manifest_reconciliation": {"matched_object_names": [], "missing_object_names": [], "available": False},
    }


def inspect_pptx(
    pptx_path: str | Path,
    *,
    manifest: dict[str, Any] | None = None,
    manifest_path: str | Path | None = None,
    high_confidence_threshold: float = 0.90,
) -> dict[str, Any]:
    """Inspect a PPTX and return the complete editability QA report."""

    pptx_path = Path(pptx_path)
    if manifest is None and manifest_path is not None:
        try:
            manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            return _empty_failure(pptx_path, f"manifest: {exc}")
    if not 0 <= high_confidence_threshold <= 1:
        return _empty_failure(pptx_path, "high_confidence_threshold must be from 0 to 1")

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(pptx_path) as archive:
            presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
            size = presentation.find("p:sldSz", NS)
            if size is None:
                raise ValueError("ppt/presentation.xml has no p:sldSz")
            slide_width = float(size.get("cx", "0"))
            slide_height = float(size.get("cy", "0"))
            if slide_width <= 0 or slide_height <= 0:
                raise ValueError("invalid slide dimensions in p:sldSz")
            slide_paths = _ordered_slide_paths(archive, presentation)
            if not slide_paths:
                raise ValueError("PPTX contains no slides")

            slides_report: list[dict[str, Any]] = []
            actual_text_by_slide: list[list[str]] = []
            names_by_slide: list[list[dict[str, str]]] = []
            all_full_slide_pictures: list[dict[str, Any]] = []
            total_non_declared_area = 0.0
            total_unexpected_raster_area = 0.0
            total_counts = Counter()
            manifest_slides = manifest.get("slides", []) if isinstance(manifest, dict) else []

            for slide_index, slide_path in enumerate(slide_paths):
                slide = ET.fromstring(archive.read(slide_path))
                shapes = slide.findall(".//p:sp", NS)
                connectors = slide.findall(".//p:cxnSp", NS)
                pictures = slide.findall(".//p:pic", NS)
                graphic_frames = slide.findall(".//p:graphicFrame", NS)
                text_runs = slide.findall(".//a:t", NS)
                tables = 0
                charts = 0
                for frame in graphic_frames:
                    graphic_data = frame.find(".//a:graphicData", NS)
                    uri = graphic_data.get("uri") if graphic_data is not None else ""
                    tables += uri == TABLE_URI
                    charts += uri == CHART_URI or ("chart" in uri.lower() if uri else False)
                counts = {
                    "shapes": len(shapes),
                    "connectors": len(connectors),
                    "pictures": len(pictures),
                    "graphic_frames": len(graphic_frames),
                    "tables": tables,
                    "charts": charts,
                    "text_runs": len(text_runs),
                }
                total_counts.update(counts)
                actual_text = _text_units(slide)
                element_names = _element_names(slide)
                actual_text_by_slide.append(actual_text)
                names_by_slide.append(element_names)

                picture_rectangles: list[tuple[float, float, float, float]] = []
                picture_details: list[dict[str, Any]] = []
                for picture_index, picture in enumerate(pictures):
                    rectangle = _xfrm_rectangle(picture)
                    if rectangle is None:
                        warnings.append(
                            _issue(
                                "picture_geometry_unavailable",
                                "picture area could not be estimated",
                                severity="warning",
                                slide_index=slide_index,
                                picture_index=picture_index,
                            )
                        )
                        continue
                    clipped = _clip_rectangle(rectangle, slide_width, slide_height)
                    if clipped is None:
                        continue
                    picture_rectangles.append(clipped)
                    properties = picture.find("p:nvPicPr/p:cNvPr", NS)
                    coverage = clipped[2] * clipped[3] / (slide_width * slide_height)
                    picture_details.append(
                        {
                            "picture_index": picture_index,
                            "name": properties.get("name", "") if properties is not None else "",
                            "coverage": round(coverage, 6),
                            "bbox_emu": {
                                "x": round(clipped[0]),
                                "y": round(clipped[1]),
                                "w": round(clipped[2]),
                                "h": round(clipped[3]),
                            },
                        }
                    )

                manifest_slide = manifest_slides[slide_index] if slide_index < len(manifest_slides) else None
                declared_raster, photo_backgrounds = _manifest_raster_rectangles(
                    manifest_slide, slide_width, slide_height
                )
                slide_area = slide_width * slide_height
                picture_union = _union_area(picture_rectangles)
                declared_union = _union_area(declared_raster)
                declared_intersection = _intersection_area(picture_rectangles, declared_raster)
                unexpected_raster = max(0.0, picture_union - declared_intersection)
                non_declared_area = max(0.0, slide_area - declared_union)
                slide_editable = (
                    1.0 - min(1.0, unexpected_raster / non_declared_area)
                    if non_declared_area > 0
                    else 1.0
                )
                total_non_declared_area += non_declared_area
                total_unexpected_raster_area += min(unexpected_raster, non_declared_area)
                reference_only = bool(manifest_slide.get("reference_only")) if isinstance(manifest_slide, dict) else False
                background_declared = any(
                    rectangle[2] * rectangle[3] / slide_area >= FULL_SLIDE_PICTURE_THRESHOLD
                    for rectangle in photo_backgrounds
                )
                for detail in picture_details:
                    if detail["coverage"] < FULL_SLIDE_PICTURE_THRESHOLD:
                        continue
                    allowed = reference_only or background_declared
                    finding = {
                        "slide_index": slide_index,
                        "slide_id": manifest_slide.get("id") if isinstance(manifest_slide, dict) else None,
                        "picture_index": detail["picture_index"],
                        "name": detail["name"],
                        "coverage": detail["coverage"],
                        "allowed": allowed,
                        "allow_reason": "reference_only" if reference_only else ("photo_background" if background_declared else None),
                    }
                    all_full_slide_pictures.append(finding)
                    if not allowed:
                        errors.append(
                            _issue(
                                "full_slide_picture",
                                "a picture covers at least 90% of the slide without photo_background declaration",
                                severity="error",
                                **finding,
                            )
                        )

                slides_report.append(
                    {
                        "slide_index": slide_index,
                        "slide_number": slide_index + 1,
                        "xml_path": slide_path,
                        "counts": counts,
                        "element_names": element_names,
                        "text_units": actual_text,
                        "pictures": picture_details,
                        "picture_area_sum": round(
                            sum(item[2] * item[3] for item in picture_rectangles) / slide_area, 6
                        ),
                        "picture_area_union": round(picture_union / slide_area, 6),
                        "declared_raster_area": round(declared_union / slide_area, 6),
                        "unexpected_raster_area": round(unexpected_raster / slide_area, 6),
                        "editable_area": round(slide_editable, 6),
                        "reference_only": reference_only,
                        "photo_background_declared": background_declared,
                    }
                )
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        return _empty_failure(pptx_path, exc)

    if isinstance(manifest, dict) and len(manifest.get("slides", [])) != len(slides_report):
        errors.append(
            _issue(
                "slide_count_mismatch",
                "manifest and PPTX slide counts differ",
                severity="error",
                manifest_slides=len(manifest.get("slides", [])),
                pptx_slides=len(slides_report),
            )
        )

    text_gate = _reconcile_text(manifest, actual_text_by_slide, high_confidence_threshold)
    if text_gate["missing_high_confidence"]:
        errors.append(
            _issue(
                "missing_high_confidence_text",
                "one or more high-confidence manifest strings are absent or altered",
                severity="error",
                count=len(text_gate["missing_high_confidence"]),
            )
        )
    if text_gate["added_text"]:
        errors.append(
            _issue(
                "unexpected_text",
                "PPTX contains text not declared by the manifest",
                severity="error",
                count=len(text_gate["added_text"]),
            )
        )

    reconciliation = _reconcile_names(manifest, names_by_slide)
    if reconciliation["missing_object_names"]:
        errors.append(
            _issue(
                "manifest_object_names_missing",
                "some manifest IDs were not found in OOXML object names",
                severity="error",
                count=len(reconciliation["missing_object_names"]),
            )
        )

    mode = manifest.get("mode", "balanced") if isinstance(manifest, dict) else "balanced"
    if mode not in EDITABLE_THRESHOLDS:
        mode = "balanced"
    threshold = EDITABLE_THRESHOLDS[mode]
    quality_targets = manifest.get("quality_targets") if isinstance(manifest, dict) else None
    if isinstance(quality_targets, dict):
        target = quality_targets.get("editable_area")
        if isinstance(target, (int, float)) and not isinstance(target, bool) and 0 <= target <= 1:
            threshold = float(target)
    editable_area = (
        1.0 - min(1.0, total_unexpected_raster_area / total_non_declared_area)
        if total_non_declared_area > 0
        else 1.0
    )
    editability_passed = editable_area >= threshold and all(
        finding["allowed"] for finding in all_full_slide_pictures
    )
    if editable_area < threshold:
        errors.append(
            _issue(
                "editable_area_below_threshold",
                "estimated non-declared-raster editable area is below the required threshold",
                severity="error",
                editable_area=round(editable_area, 6),
                threshold=threshold,
            )
        )

    counts = {"slides": len(slides_report)}
    counts.update(
        {
            key: int(total_counts[key])
            for key in ("shapes", "connectors", "pictures", "graphic_frames", "tables", "charts", "text_runs")
        }
    )
    counts["native_elements"] = counts["shapes"] + counts["connectors"] + counts["graphic_frames"]
    return {
        "pptx": pptx_path.name,
        "path_scope": "basename",
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "counts": counts,
        "slide_dimensions_emu": {"width": round(slide_width), "height": round(slide_height)},
        "slides": slides_report,
        "text_gate": text_gate,
        "editability_gate": {
            "passed": editability_passed,
            "mode": mode,
            "threshold": threshold,
            "editable_area": round(editable_area, 6),
            "calculation": "declared manifest image regions are excluded; unexpected PPTX picture area reduces the score",
            "full_slide_picture_threshold": FULL_SLIDE_PICTURE_THRESHOLD,
            "full_slide_pictures": all_full_slide_pictures,
        },
        "manifest_reconciliation": reconciliation,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pptx", type=Path, help="PPTX file to inspect")
    parser.add_argument("--manifest", type=Path, help="Reconstruction manifest.json")
    parser.add_argument(
        "--output",
        type=Path,
        help="qa-report.json path (default: next to the PPTX)",
    )
    parser.add_argument("--high-confidence-threshold", type=float, default=0.90)
    args = parser.parse_args(argv)
    report = inspect_pptx(
        args.pptx,
        manifest_path=args.manifest,
        high_confidence_threshold=args.high_confidence_threshold,
    )
    output = args.output or args.pptx.with_name("qa-report.json")
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload, encoding="utf-8")
    except OSError as exc:
        sys.stderr.write(f"validate_pptx: could not write {output}: {exc}\n")
        return 2
    sys.stdout.write(payload)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
