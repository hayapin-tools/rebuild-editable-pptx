#!/usr/bin/env python3
"""Compare a source image with a rendered slide and write visual-QA JSON."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps

try:  # OpenCV improves edge and connected-component quality, but is optional.
    import cv2  # type: ignore
except ImportError:  # pragma: no cover - exercised on minimal installations.
    cv2 = None


VISUAL_THRESHOLDS = {"balanced": 0.95, "fidelity": 0.97, "editability": 0.92}


def _load_rgb(path: Path) -> tuple[np.ndarray, tuple[int, int]]:
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)
        original_size = image.size
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        rgb = Image.alpha_composite(background, rgba).convert("RGB")
        return np.asarray(rgb, dtype=np.uint8), original_size


def _blur(values: np.ndarray, sigma: float = 1.5) -> np.ndarray:
    values = values.astype(np.float32, copy=False)
    if cv2 is not None:
        return cv2.GaussianBlur(values, (11, 11), sigmaX=sigma, borderType=cv2.BORDER_REFLECT)
    image = Image.fromarray(values, mode="F")
    return np.asarray(image.filter(ImageFilter.GaussianBlur(radius=sigma)), dtype=np.float32)


def _luminance(rgb: np.ndarray) -> np.ndarray:
    values = rgb.astype(np.float32) / 255.0
    return 0.2126 * values[:, :, 0] + 0.7152 * values[:, :, 1] + 0.0722 * values[:, :, 2]


def luminance_structural_similarity(reference: np.ndarray, candidate: np.ndarray) -> float:
    """Calculate a local luminance SSIM equivalent without scikit-image."""

    if np.array_equal(reference, candidate):
        return 1.0
    first = _luminance(reference)
    second = _luminance(candidate)
    mean_first = _blur(first)
    mean_second = _blur(second)
    mean_first_sq = mean_first * mean_first
    mean_second_sq = mean_second * mean_second
    mean_product = mean_first * mean_second
    variance_first = np.maximum(0.0, _blur(first * first) - mean_first_sq)
    variance_second = np.maximum(0.0, _blur(second * second) - mean_second_sq)
    covariance = _blur(first * second) - mean_product
    c1 = 0.01**2
    c2 = 0.03**2
    numerator = (2 * mean_product + c1) * (2 * covariance + c2)
    denominator = (mean_first_sq + mean_second_sq + c1) * (
        variance_first + variance_second + c2
    )
    score = float(np.mean(np.divide(numerator, denominator, out=np.ones_like(numerator), where=denominator != 0)))
    return float(np.clip(score, 0.0, 1.0))


def _edge_map(rgb: np.ndarray) -> np.ndarray:
    grayscale = np.clip(_luminance(rgb) * 255.0, 0, 255).astype(np.uint8)
    if cv2 is not None:
        return cv2.Canny(grayscale, threshold1=80, threshold2=160, L2gradient=True) > 0
    values = grayscale.astype(np.float32)
    gradient_x = np.zeros_like(values)
    gradient_y = np.zeros_like(values)
    gradient_x[:, 1:-1] = values[:, 2:] - values[:, :-2]
    gradient_y[1:-1, :] = values[2:, :] - values[:-2, :]
    magnitude = np.hypot(gradient_x, gradient_y)
    return magnitude >= 48.0


def _dilate(mask: np.ndarray, tolerance: int) -> np.ndarray:
    if tolerance <= 0:
        return mask
    if cv2 is not None:
        size = tolerance * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        return cv2.dilate(mask.astype(np.uint8), kernel, iterations=1) > 0
    height, width = mask.shape
    padded = np.pad(mask, tolerance, mode="constant")
    result = np.zeros_like(mask)
    for y_offset in range(size := tolerance * 2 + 1):
        for x_offset in range(size):
            result |= padded[y_offset : y_offset + height, x_offset : x_offset + width]
    return result


def _edge_metrics(
    reference_edges: np.ndarray,
    candidate_edges: np.ndarray,
    tolerance: int,
) -> tuple[float, float, float]:
    reference_count = int(np.count_nonzero(reference_edges))
    candidate_count = int(np.count_nonzero(candidate_edges))
    if reference_count == 0 and candidate_count == 0:
        return 1.0, 1.0, 1.0
    reference_nearby = _dilate(reference_edges, tolerance)
    candidate_nearby = _dilate(candidate_edges, tolerance)
    precision = (
        float(np.count_nonzero(candidate_edges & reference_nearby)) / candidate_count
        if candidate_count
        else 1.0
    )
    recall = (
        float(np.count_nonzero(reference_edges & candidate_nearby)) / reference_count
        if reference_count
        else 1.0
    )
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def _fallback_components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Return x, y, width, height, area for 8-connected mask components."""

    height, width = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    components: list[tuple[int, int, int, int, int]] = []
    for initial_y, initial_x in zip(*np.nonzero(mask & ~visited), strict=True):
        if visited[initial_y, initial_x]:
            continue
        stack = [(int(initial_y), int(initial_x))]
        visited[initial_y, initial_x] = True
        min_x = max_x = int(initial_x)
        min_y = max_y = int(initial_y)
        area = 0
        while stack:
            y, x = stack.pop()
            area += 1
            min_x, max_x = min(min_x, x), max(max_x, x)
            min_y, max_y = min(min_y, y), max(max_y, y)
            for next_y in range(max(0, y - 1), min(height, y + 2)):
                for next_x in range(max(0, x - 1), min(width, x + 2)):
                    if mask[next_y, next_x] and not visited[next_y, next_x]:
                        visited[next_y, next_x] = True
                        stack.append((next_y, next_x))
        components.append((min_x, min_y, max_x - min_x + 1, max_y - min_y + 1, area))
    return components


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    if not np.any(mask):
        return []
    if cv2 is None:
        return _fallback_components(mask)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8
    )
    return [
        (
            int(stats[index, cv2.CC_STAT_LEFT]),
            int(stats[index, cv2.CC_STAT_TOP]),
            int(stats[index, cv2.CC_STAT_WIDTH]),
            int(stats[index, cv2.CC_STAT_HEIGHT]),
            int(stats[index, cv2.CC_STAT_AREA]),
        )
        for index in range(1, count)
    ]


def _difference_regions(
    changed: np.ndarray,
    absolute_difference: np.ndarray,
    reference_edges: np.ndarray,
    candidate_edges: np.ndarray,
    *,
    min_region_area: int,
    max_regions: int,
) -> list[dict[str, Any]]:
    height, width = changed.shape
    edge_mismatch = np.logical_xor(reference_edges, candidate_edges)
    regions: list[dict[str, Any]] = []
    for x, y, region_width, region_height, area in _components(changed):
        if area < min_region_area:
            continue
        region_mask = changed[y : y + region_height, x : x + region_width]
        region_difference = absolute_difference[y : y + region_height, x : x + region_width]
        changed_values = region_difference[region_mask]
        bbox_area = region_width * region_height
        edge_error = float(
            np.count_nonzero(edge_mismatch[y : y + region_height, x : x + region_width])
        ) / bbox_area
        regions.append(
            {
                "x": x,
                "y": y,
                "w": region_width,
                "h": region_height,
                "area": area,
                "bbox_area": bbox_area,
                "affected_ratio": area / (width * height),
                "mean_rgb_error": float(np.mean(changed_values)) / 255.0 if changed_values.size else 0.0,
                "max_rgb_error": float(np.max(changed_values)) / 255.0 if changed_values.size else 0.0,
                "edge_error": edge_error,
                "rank_score": area * (1.0 + edge_error),
            }
        )
    regions.sort(key=lambda item: (item["rank_score"], item["area"]), reverse=True)
    for index, region in enumerate(regions[:max_regions], start=1):
        region["rank"] = index
        for key in ("affected_ratio", "mean_rgb_error", "max_rgb_error", "edge_error", "rank_score"):
            region[key] = round(float(region[key]), 6)
    return regions[:max_regions]


def _write_heatmap(absolute_difference: np.ndarray, changed: np.ndarray, output: Path) -> None:
    intensity = np.max(absolute_difference, axis=2).astype(np.float32) / 255.0
    heatmap = np.zeros((*intensity.shape, 4), dtype=np.uint8)
    heatmap[:, :, 0] = np.clip(intensity * 255.0, 0, 255).astype(np.uint8)
    heatmap[:, :, 1] = np.clip((intensity - 0.5) * 2.0 * 255.0, 0, 255).astype(np.uint8)
    heatmap[:, :, 3] = np.where(changed, np.clip(64 + intensity * 191, 0, 255), 0).astype(np.uint8)
    output.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(heatmap, mode="RGBA").save(output, format="PNG")


def _rounded(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(float(value), 6)


def compare_images(
    reference_path: str | Path,
    candidate_path: str | Path,
    *,
    heatmap_path: str | Path | None = None,
    mode: str = "balanced",
    threshold: float | None = None,
    change_threshold: int = 8,
    edge_tolerance: int = 1,
    min_region_area: int = 4,
    max_regions: int = 20,
) -> dict[str, Any]:
    """Compare two images, resizing the candidate to the reference dimensions."""

    if mode not in VISUAL_THRESHOLDS:
        raise ValueError(f"unsupported mode: {mode}")
    if not 0 <= change_threshold <= 255:
        raise ValueError("change_threshold must be from 0 to 255")
    if edge_tolerance < 0 or min_region_area < 1 or max_regions < 1:
        raise ValueError("edge_tolerance must be non-negative; region limits must be positive")
    reference_path = Path(reference_path)
    candidate_path = Path(candidate_path)
    reference, reference_size = _load_rgb(reference_path)
    candidate, candidate_size = _load_rgb(candidate_path)
    candidate_resized = candidate_size != reference_size
    if candidate_resized:
        resized = Image.fromarray(candidate, mode="RGB").resize(reference_size, Image.Resampling.LANCZOS)
        candidate = np.asarray(resized, dtype=np.uint8)

    structural = luminance_structural_similarity(reference, candidate)
    reference_edges = _edge_map(reference)
    candidate_edges = _edge_map(candidate)
    edge_precision, edge_recall, edge_f1 = _edge_metrics(
        reference_edges, candidate_edges, edge_tolerance
    )
    absolute_difference = np.abs(reference.astype(np.int16) - candidate.astype(np.int16)).astype(np.uint8)
    normalized_rgb_error = float(np.mean(absolute_difference)) / 255.0
    color_similarity = 1.0 - normalized_rgb_error
    changed = np.max(absolute_difference, axis=2) > change_threshold
    changed_ratio = float(np.count_nonzero(changed)) / changed.size
    weighted_score = 0.50 * structural + 0.30 * edge_f1 + 0.20 * color_similarity

    if heatmap_path is None:
        heatmap = candidate_path.with_name(f"{candidate_path.stem}.diff-heatmap.png")
    else:
        heatmap = Path(heatmap_path)
    _write_heatmap(absolute_difference, changed, heatmap)
    gate_threshold = VISUAL_THRESHOLDS[mode] if threshold is None else float(threshold)
    if not 0 <= gate_threshold <= 1:
        raise ValueError("threshold must be from 0 to 1")

    metrics = {
        "structural_similarity": _rounded(structural),
        "edge_precision": _rounded(edge_precision),
        "edge_recall": _rounded(edge_recall),
        "edge_f1": _rounded(edge_f1),
        "normalized_rgb_error": _rounded(normalized_rgb_error),
        "color_similarity": _rounded(color_similarity),
        "changed_pixel_ratio": _rounded(changed_ratio),
    }
    return {
        "reference": reference_path.name,
        "candidate": candidate_path.name,
        "path_scope": "basename",
        "reference_dimensions": {"width": reference_size[0], "height": reference_size[1]},
        "candidate_original_dimensions": {"width": candidate_size[0], "height": candidate_size[1]},
        "candidate_resized": candidate_resized,
        "comparison_dimensions": {"width": reference_size[0], "height": reference_size[1]},
        "metrics": metrics,
        "weighted_score": _rounded(weighted_score),
        "weighted_formula": "0.50 * structural_similarity + 0.30 * edge_f1 + 0.20 * color_similarity",
        "mode": mode,
        "threshold": gate_threshold,
        "passed": weighted_score >= gate_threshold,
        "change_threshold_rgb": change_threshold,
        "edge_tolerance_pixels": edge_tolerance,
        "difference_regions": _difference_regions(
            changed,
            absolute_difference,
            reference_edges,
            candidate_edges,
            min_region_area=min_region_area,
            max_regions=max_regions,
        ),
        "heatmap": heatmap.name,
        "engine": {"opencv": cv2 is not None, "structural": "local-luminance-ssim"},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Untouched source/reference image")
    parser.add_argument("candidate", type=Path, help="Rendered slide image")
    parser.add_argument("--heatmap", type=Path, help="Output heatmap PNG path")
    parser.add_argument("--output", type=Path, help="Output JSON report path")
    parser.add_argument("--mode", choices=sorted(VISUAL_THRESHOLDS), default="balanced")
    parser.add_argument("--threshold", type=float, help="Override the mode visual threshold")
    parser.add_argument("--change-threshold", type=int, default=8)
    parser.add_argument("--edge-tolerance", type=int, default=1)
    parser.add_argument("--min-region-area", type=int, default=4)
    parser.add_argument("--max-regions", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        report = compare_images(
            args.reference,
            args.candidate,
            heatmap_path=args.heatmap,
            mode=args.mode,
            threshold=args.threshold,
            change_threshold=args.change_threshold,
            edge_tolerance=args.edge_tolerance,
            min_region_area=args.min_region_area,
            max_regions=args.max_regions,
        )
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"compare_render: {exc}\n")
        return 2
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
