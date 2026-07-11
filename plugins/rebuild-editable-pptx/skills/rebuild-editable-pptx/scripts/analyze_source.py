#!/usr/bin/env python3
"""Collect deterministic image, OCR, color, and geometry evidence as JSON.

The module is intentionally usable both as a command-line program and as a
small library.  Pillow is the only required image reader.  OpenCV and the
Tesseract executable are optional: callers receive empty evidence plus an
explicit warning when either capability is unavailable.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    from PIL import Image
except ImportError as exc:  # pragma: no cover - the bundled runtime has Pillow
    raise RuntimeError("analyze_source.py requires Pillow") from exc

try:
    import numpy as np
except ImportError:  # pragma: no cover - exercised only on minimal runtimes
    np = None  # type: ignore[assignment]

try:
    import cv2
except ImportError:  # OpenCV is an optional accelerator/capability.
    cv2 = None  # type: ignore[assignment]


EMPTY_GEOMETRY = {"rectangles": [], "circles": [], "lines": []}


def _image_copy(source: str | Path | Image.Image) -> Image.Image:
    if isinstance(source, Image.Image):
        return source.copy()
    path = Path(source).expanduser()
    with Image.open(path) as image:
        image.load()
        return image.copy()


def get_image_metadata(path: str | Path) -> dict[str, Any]:
    """Return JSON-safe metadata without mutating or re-encoding the source."""

    source = Path(path).expanduser()
    with Image.open(source) as image:
        image.load()
        dpi_value = image.info.get("dpi")
        dpi = None
        if isinstance(dpi_value, Sequence) and len(dpi_value) >= 2:
            try:
                dpi = [round(float(dpi_value[0]), 4), round(float(dpi_value[1]), 4)]
            except (TypeError, ValueError):
                dpi = None
        has_alpha = image.mode in {"RGBA", "LA", "PA"} or "transparency" in image.info
        return {
            "width": int(image.width),
            "height": int(image.height),
            "mode": image.mode,
            "format": image.format,
            "has_alpha": bool(has_alpha),
            "dpi": dpi,
            "icc_profile": bool(image.info.get("icc_profile")),
            "exif": bool(image.getexif()),
            "file_size": source.stat().st_size,
        }


def _resize_for_sampling(image: Image.Image, sample_limit: int) -> Image.Image:
    if sample_limit <= 0:
        raise ValueError("sample_limit must be positive")
    pixels = image.width * image.height
    if pixels <= sample_limit:
        return image
    scale = math.sqrt(sample_limit / pixels)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    resampling = getattr(Image, "Resampling", Image).BOX
    return image.resize(size, resampling)


def get_dominant_colors(
    source: str | Path | Image.Image,
    *,
    count: int = 8,
    sample_limit: int = 65_536,
) -> list[dict[str, Any]]:
    """Return dominant visible RGB colors in descending sampled pixel count."""

    if count < 1 or count > 256:
        raise ValueError("count must be between 1 and 256")
    rgba = _resize_for_sampling(_image_copy(source).convert("RGBA"), sample_limit)
    pixel_data = (
        rgba.get_flattened_data()
        if hasattr(rgba, "get_flattened_data")
        else rgba.getdata()  # pragma: no cover - compatibility with older Pillow
    )
    visible_rgb = [(r, g, b) for r, g, b, a in pixel_data if a > 0]
    if not visible_rgb:
        return []

    strip = Image.new("RGB", (len(visible_rgb), 1))
    strip.putdata(visible_rgb)
    quantize = getattr(Image, "Quantize", Image)
    quantized = strip.quantize(colors=count, method=quantize.MEDIANCUT)
    palette = quantized.getpalette() or []
    color_counts = quantized.getcolors(maxcolors=256) or []
    total = len(visible_rgb)
    result: list[dict[str, Any]] = []
    for sampled_count, palette_index in color_counts:
        offset = palette_index * 3
        rgb = tuple(int(value) for value in palette[offset : offset + 3])
        if len(rgb) != 3:
            continue
        result.append(
            {
                "hex": "#{:02X}{:02X}{:02X}".format(*rgb),
                "rgb": list(rgb),
                "count": int(sampled_count),
                "ratio": round(sampled_count / total, 6),
            }
        )
    result.sort(key=lambda item: (-item["count"], item["hex"]))
    return result


def _integer(row: dict[str, str], key: str, default: int = 0) -> int:
    try:
        return int(float(row.get(key, str(default)) or default))
    except (TypeError, ValueError):
        return default


def parse_tesseract_tsv(
    tsv: str | bytes,
    *,
    min_confidence: float = 0.0,
) -> list[dict[str, Any]]:
    """Parse word rows from Tesseract TSV.

    ``raw_confidence`` and the compatibility alias ``conf`` retain the native
    0-100 score. ``confidence`` is clamped to 0-1 for direct manifest use.
    """

    if isinstance(tsv, bytes):
        tsv = tsv.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(tsv.lstrip("\ufeff")), delimiter="\t")
    tokens: list[dict[str, Any]] = []
    for row in reader:
        text = (row.get("text") or "").strip()
        if not text:
            continue
        try:
            raw_confidence = float(row.get("conf", "-1") or -1)
        except (TypeError, ValueError):
            raw_confidence = -1.0
        if raw_confidence < min_confidence:
            continue
        width = _integer(row, "width")
        height = _integer(row, "height")
        if width <= 0 or height <= 0:
            continue
        token = {
            "id": f"ocr-{len(tokens) + 1:04d}",
            "text": text,
            "bbox": {
                "x": _integer(row, "left"),
                "y": _integer(row, "top"),
                "w": width,
                "h": height,
            },
            "confidence": round(max(0.0, min(1.0, raw_confidence / 100.0)), 6),
            "raw_confidence": raw_confidence,
            "conf": raw_confidence,
            "page": _integer(row, "page_num", 1),
            "block": _integer(row, "block_num"),
            "paragraph": _integer(row, "par_num"),
            "line": _integer(row, "line_num"),
            "word": _integer(row, "word_num"),
        }
        tokens.append(token)
    return tokens


def _resolve_executable(command: str | Path) -> str | None:
    value = str(command)
    if Path(value).expanduser().is_file():
        return str(Path(value).expanduser())
    return shutil.which(value)


def run_tesseract(
    image_path: str | Path,
    *,
    lang: str = "jpn+eng",
    psm: int = 11,
    min_confidence: float = 0.0,
    tesseract_cmd: str | Path = "tesseract",
) -> tuple[dict[str, Any], list[str]]:
    """Run Tesseract TSV output without invoking a shell."""

    warnings: list[str] = []
    ocr: dict[str, Any] = {
        "available": False,
        "engine": "tesseract",
        "languages": lang,
        "psm": int(psm),
        "tokens": [],
        "text": "",
    }
    executable = _resolve_executable(tesseract_cmd)
    if executable is None:
        warnings.append(f"Tesseract executable not found ({tesseract_cmd}); OCR was skipped.")
        return ocr, warnings

    command = [
        executable,
        str(Path(image_path).expanduser()),
        "stdout",
        "-l",
        lang,
        "--psm",
        str(psm),
        "tsv",
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        warnings.append(f"Tesseract could not start; OCR was skipped: {exc}")
        return ocr, warnings
    if completed.returncode != 0:
        detail = completed.stderr.strip().splitlines()
        message = detail[-1] if detail else f"exit code {completed.returncode}"
        warnings.append(f"Tesseract OCR failed and was skipped: {message}")
        return ocr, warnings

    tokens = parse_tesseract_tsv(completed.stdout, min_confidence=min_confidence)
    ocr.update(
        {
            "available": True,
            "executable": executable,
            "tokens": tokens,
            "text": " ".join(token["text"] for token in tokens),
        }
    )
    return ocr, warnings


def _bbox_iou(first: dict[str, int], second: dict[str, int]) -> float:
    x0 = max(first["x"], second["x"])
    y0 = max(first["y"], second["y"])
    x1 = min(first["x"] + first["w"], second["x"] + second["w"])
    y1 = min(first["y"] + first["h"], second["y"] + second["h"])
    intersection = max(0, x1 - x0) * max(0, y1 - y0)
    union = first["w"] * first["h"] + second["w"] * second["h"] - intersection
    return intersection / union if union else 0.0


def _dedupe_by_bbox(items: Iterable[dict[str, Any]], threshold: float = 0.72) -> list[dict[str, Any]]:
    ordered = sorted(items, key=lambda item: (-item["bbox"]["w"] * item["bbox"]["h"], -item["confidence"]))
    kept: list[dict[str, Any]] = []
    for candidate in ordered:
        if any(_bbox_iou(candidate["bbox"], previous["bbox"]) >= threshold for previous in kept):
            continue
        kept.append(candidate)
    return kept


def _rectangle_candidates(contours: Iterable[Any], image_area: int, min_area: float) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for contour in contours:
        area = abs(float(cv2.contourArea(contour)))
        if area < min_area or area >= image_area * 0.98:
            continue
        perimeter = float(cv2.arcLength(contour, True))
        if perimeter <= 0:
            continue
        polygon = cv2.approxPolyDP(contour, 0.025 * perimeter, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        x, y, width, height = (int(value) for value in cv2.boundingRect(polygon))
        if width < 4 or height < 4:
            continue
        rectangularity = min(1.0, area / max(1.0, width * height))
        if rectangularity < 0.62:
            continue
        points = [point[0].astype(float) for point in polygon]
        max_cosine = 0.0
        for index in range(4):
            previous = points[index - 1] - points[index]
            following = points[(index + 1) % 4] - points[index]
            denominator = float(np.linalg.norm(previous) * np.linalg.norm(following))
            if denominator:
                max_cosine = max(max_cosine, abs(float(np.dot(previous, following) / denominator)))
        angle_score = max(0.0, 1.0 - max_cosine)
        confidence = round(min(0.99, 0.55 * rectangularity + 0.45 * angle_score), 4)
        candidates.append(
            {
                "bbox": {"x": x, "y": y, "w": width, "h": height},
                "polygon": [{"x": int(point[0]), "y": int(point[1])} for point in polygon[:, 0]],
                "area": round(area, 2),
                "confidence": confidence,
            }
        )
    return _dedupe_by_bbox(candidates)


def _circle_candidates(
    contours: Iterable[Any],
    gray: Any,
    image_area: int,
    min_area: float,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for contour in contours:
        area = abs(float(cv2.contourArea(contour)))
        perimeter = float(cv2.arcLength(contour, True))
        if area < min_area or area >= image_area * 0.98 or perimeter <= 0:
            continue
        x, y, width, height = (int(value) for value in cv2.boundingRect(contour))
        aspect = min(width, height) / max(width, height) if max(width, height) else 0.0
        circularity = min(1.0, 4.0 * math.pi * area / (perimeter * perimeter))
        polygon = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        if aspect < 0.72 or circularity < 0.72 or len(polygon) < 6:
            continue
        (center_x, center_y), radius = cv2.minEnclosingCircle(contour)
        confidence = round(min(0.99, 0.55 * circularity + 0.45 * aspect), 4)
        candidates.append(
            {
                "center": {"x": round(float(center_x), 2), "y": round(float(center_y), 2)},
                "radius": round(float(radius), 2),
                "bbox": {"x": x, "y": y, "w": width, "h": height},
                "circularity": round(circularity, 4),
                "confidence": confidence,
            }
        )

    blurred = cv2.GaussianBlur(gray, (7, 7), 1.5)
    min_dimension = min(gray.shape[:2])
    hough = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(10, min_dimension // 20),
        param1=100,
        param2=24,
        minRadius=4,
        maxRadius=max(5, min_dimension // 2),
    )
    if hough is not None:
        for center_x, center_y, radius in hough[0]:
            x = max(0, round(float(center_x - radius)))
            y = max(0, round(float(center_y - radius)))
            width = min(gray.shape[1] - x, max(1, round(float(radius * 2))))
            height = min(gray.shape[0] - y, max(1, round(float(radius * 2))))
            candidates.append(
                {
                    "center": {"x": round(float(center_x), 2), "y": round(float(center_y), 2)},
                    "radius": round(float(radius), 2),
                    "bbox": {"x": x, "y": y, "w": width, "h": height},
                    "circularity": None,
                    "confidence": 0.78,
                }
            )
    return _dedupe_by_bbox(candidates, threshold=0.62)


def _line_candidates(edges: Any) -> list[dict[str, Any]]:
    height, width = edges.shape[:2]
    min_dimension = min(width, height)
    hough = cv2.HoughLinesP(
        edges,
        1,
        math.pi / 180,
        threshold=max(18, round(min_dimension * 0.08)),
        minLineLength=max(12, round(min_dimension * 0.06)),
        maxLineGap=max(3, round(min_dimension * 0.02)),
    )
    if hough is None:
        return []
    diagonal = math.hypot(width, height)
    candidates: list[dict[str, Any]] = []
    for item in hough[:, 0]:
        x1, y1, x2, y2 = (int(value) for value in item)
        if (x2, y2) < (x1, y1):
            x1, y1, x2, y2 = x2, y2, x1, y1
        length = math.hypot(x2 - x1, y2 - y1)
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
        candidate = {
            "start": {"x": x1, "y": y1},
            "end": {"x": x2, "y": y2},
            "bbox": {
                "x": min(x1, x2),
                "y": min(y1, y2),
                "w": abs(x2 - x1),
                "h": abs(y2 - y1),
            },
            "length": round(length, 2),
            "angle": round(angle, 2),
            "confidence": round(min(0.99, 0.55 + 0.44 * length / max(diagonal, 1.0)), 4),
        }
        duplicate = False
        for previous in candidates:
            angle_delta = abs(candidate["angle"] - previous["angle"])
            midpoint = (
                (candidate["start"]["x"] + candidate["end"]["x"]) / 2,
                (candidate["start"]["y"] + candidate["end"]["y"]) / 2,
            )
            previous_midpoint = (
                (previous["start"]["x"] + previous["end"]["x"]) / 2,
                (previous["start"]["y"] + previous["end"]["y"]) / 2,
            )
            if angle_delta <= 3 and math.dist(midpoint, previous_midpoint) <= 5:
                duplicate = True
                break
        if not duplicate:
            candidates.append(candidate)
    candidates.sort(key=lambda item: (-item["length"], item["start"]["y"], item["start"]["x"]))
    return candidates[:500]


def detect_geometry(
    source: str | Path | Image.Image,
    *,
    min_area: float | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Detect conservative rectangle, circle, and straight-line candidates."""

    if cv2 is None or np is None:
        return {key: [] for key in EMPTY_GEOMETRY}
    rgb = np.asarray(_image_copy(source).convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 50, 150)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), dtype=np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    image_area = int(gray.shape[0] * gray.shape[1])
    effective_min_area = float(min_area if min_area is not None else max(36.0, image_area * 0.00015))
    rectangles = _rectangle_candidates(contours, image_area, effective_min_area)
    circles = _circle_candidates(contours, gray, image_area, effective_min_area)
    lines = _line_candidates(edges)
    for prefix, items in (("rect", rectangles), ("circle", circles), ("line", lines)):
        for index, item in enumerate(items, start=1):
            item["id"] = f"{prefix}-{index:04d}"
    return {"rectangles": rectangles, "circles": circles, "lines": lines}


def analyze_source(
    image_path: str | Path,
    *,
    color_count: int = 8,
    color_sample_limit: int = 65_536,
    use_ocr: bool = True,
    lang: str = "jpn+eng",
    psm: int = 11,
    min_ocr_confidence: float = 0.0,
    tesseract_cmd: str | Path = "tesseract",
    use_geometry: bool = True,
    min_geometry_area: float | None = None,
) -> dict[str, Any]:
    """Analyze one source image and return a JSON-serializable evidence bundle."""

    source = Path(image_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Source image not found: {source.name}")
    metadata = get_image_metadata(source)
    warnings: list[str] = []
    colors = get_dominant_colors(source, count=color_count, sample_limit=color_sample_limit)

    if use_ocr:
        ocr, ocr_warnings = run_tesseract(
            source,
            lang=lang,
            psm=psm,
            min_confidence=min_ocr_confidence,
            tesseract_cmd=tesseract_cmd,
        )
        warnings.extend(ocr_warnings)
    else:
        ocr = {
            "available": False,
            "requested": False,
            "engine": "tesseract",
            "languages": lang,
            "psm": int(psm),
            "tokens": [],
            "text": "",
        }

    geometry = {key: [] for key in EMPTY_GEOMETRY}
    if use_geometry:
        if cv2 is None or np is None:
            warnings.append("OpenCV or NumPy is unavailable; geometry detection was skipped.")
        else:
            try:
                geometry = detect_geometry(source, min_area=min_geometry_area)
            except Exception as exc:  # Keep metadata/OCR usable on malformed inputs/backends.
                warnings.append(f"OpenCV geometry detection failed and was skipped: {exc}")

    return {
        "version": "1.0",
        "source": {"path": source.name, "path_scope": "basename", **metadata},
        "metadata": metadata,
        "dominant_colors": colors,
        "ocr": ocr,
        "geometry": geometry,
        "warnings": warnings,
    }


# Short aliases keep the library convenient without weakening the descriptive
# names used throughout this file.
image_metadata = get_image_metadata
dominant_colors = get_dominant_colors
parse_ocr_tsv = parse_tesseract_tsv
detect_geometry_candidates = detect_geometry


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analyze a slide image and emit OCR, color, and geometry evidence as JSON."
    )
    parser.add_argument("image", nargs="?", help="Source PNG/JPEG/WebP/TIFF image")
    parser.add_argument("-i", "--input", dest="input_path", help="Source image (option form)")
    parser.add_argument("-o", "--output", help="JSON output path; omit or use '-' for stdout")
    parser.add_argument("--colors", type=int, default=8, help="Number of dominant colors (default: 8)")
    parser.add_argument("--color-sample-limit", type=int, default=65_536)
    parser.add_argument(
        "--lang",
        "--languages",
        dest="lang",
        default="jpn+eng",
        help="Tesseract language expression",
    )
    parser.add_argument("--psm", type=int, default=11, help="Tesseract page segmentation mode")
    parser.add_argument("--min-ocr-confidence", type=float, default=0.0)
    parser.add_argument("--tesseract", default="tesseract", help="Tesseract executable or absolute path")
    parser.add_argument("--no-ocr", action="store_true", help="Skip OCR")
    parser.add_argument("--no-geometry", action="store_true", help="Skip OpenCV geometry detection")
    parser.add_argument("--min-geometry-area", type=float)
    parser.add_argument("--compact", action="store_true", help="Emit compact JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.image and args.input_path:
        parser.error("provide the source image either positionally or with --input, not both")
    image_path = args.input_path or args.image
    if not image_path:
        parser.error("a source image is required (positional image or --input)")
    if args.output and args.output != "-":
        source_resolved = Path(image_path).expanduser().resolve()
        output_resolved = Path(args.output).expanduser().resolve()
        if output_resolved == source_resolved:
            print("error: JSON output must not overwrite the source image", file=sys.stderr)
            return 2
    try:
        result = analyze_source(
            image_path,
            color_count=args.colors,
            color_sample_limit=args.color_sample_limit,
            use_ocr=not args.no_ocr,
            lang=args.lang,
            psm=args.psm,
            min_ocr_confidence=args.min_ocr_confidence,
            tesseract_cmd=args.tesseract,
            use_geometry=not args.no_geometry,
            min_geometry_area=args.min_geometry_area,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    payload = json.dumps(
        result,
        ensure_ascii=False,
        indent=None if args.compact else 2,
        separators=(",", ":") if args.compact else None,
    )
    if not args.output or args.output == "-":
        print(payload)
    else:
        destination = Path(args.output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(payload + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
