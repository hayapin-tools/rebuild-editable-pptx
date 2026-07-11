#!/usr/bin/env python3
"""Crop an image asset, optionally remove a solid background, and report risk.

Background removal defaults to edge-connected pixels.  This protects enclosed
areas that happen to match the background color, such as a white glyph inside
a red ring.  The resulting alpha bounding box and edge contacts make likely
clipping visible to downstream reconstruction and QA code.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, deque
from pathlib import Path
from typing import Any, Sequence

try:
    from PIL import Image
except ImportError as exc:  # pragma: no cover - the bundled runtime has Pillow
    raise RuntimeError("extract_asset.py requires Pillow") from exc

try:
    import numpy as np
except ImportError as exc:  # pragma: no cover - the bundled runtime has NumPy
    raise RuntimeError("extract_asset.py requires NumPy") from exc

try:
    import cv2
except ImportError:  # Optional acceleration for connected components.
    cv2 = None  # type: ignore[assignment]


BBox = tuple[float, float, float, float] | list[float] | dict[str, float]


def _image_copy(source: str | Path | Image.Image) -> Image.Image:
    if isinstance(source, Image.Image):
        return source.copy()
    with Image.open(Path(source).expanduser()) as image:
        image.load()
        return image.copy()


def _bbox_values(bbox: BBox) -> tuple[float, float, float, float]:
    if isinstance(bbox, dict):
        try:
            values = (bbox["x"], bbox["y"], bbox["w"], bbox["h"])
        except KeyError as exc:
            raise ValueError("bbox dict must contain x, y, w, and h") from exc
    else:
        if len(bbox) != 4:
            raise ValueError("bbox must contain x, y, w, and h")
        values = tuple(bbox)
    try:
        x, y, width, height = (float(value) for value in values)
    except (TypeError, ValueError) as exc:
        raise ValueError("bbox values must be finite numbers") from exc
    if not all(math.isfinite(value) for value in (x, y, width, height)):
        raise ValueError("bbox values must be finite numbers")
    if width <= 0 or height <= 0:
        raise ValueError("bbox width and height must be positive")
    return x, y, width, height


def crop_with_padding(
    source: str | Path | Image.Image,
    bbox: BBox,
    *,
    padding: float = 0,
) -> tuple[Image.Image, dict[str, int], list[str]]:
    """Expand a pixel bbox by padding, clamp it, and return crop plus evidence."""

    if not math.isfinite(float(padding)) or padding < 0:
        raise ValueError("padding must be a non-negative finite number")
    image = _image_copy(source)
    x, y, width, height = _bbox_values(bbox)
    requested_left = math.floor(x - padding)
    requested_top = math.floor(y - padding)
    requested_right = math.ceil(x + width + padding)
    requested_bottom = math.ceil(y + height + padding)

    left = max(0, requested_left)
    top = max(0, requested_top)
    right = min(image.width, requested_right)
    bottom = min(image.height, requested_bottom)
    if right <= left or bottom <= top:
        raise ValueError("bbox does not intersect the source image")

    clamped_edges: list[str] = []
    if left != requested_left:
        clamped_edges.append("left")
    if top != requested_top:
        clamped_edges.append("top")
    if right != requested_right:
        clamped_edges.append("right")
    if bottom != requested_bottom:
        clamped_edges.append("bottom")
    warnings: list[str] = []
    if clamped_edges:
        warnings.append(
            "Crop padding was clamped at the source boundary: " + ", ".join(clamped_edges) + "."
        )
    crop = image.crop((left, top, right, bottom))
    return crop, {"x": left, "y": top, "w": right - left, "h": bottom - top}, warnings


def parse_color(value: str | Sequence[int]) -> tuple[int, int, int]:
    if not isinstance(value, str):
        if len(value) < 3:
            raise ValueError("background color must have three channels")
        channels = tuple(int(channel) for channel in value[:3])
    else:
        text = value.strip()
        if text.startswith("#"):
            text = text[1:]
            if len(text) == 3:
                text = "".join(character * 2 for character in text)
            if len(text) != 6:
                raise ValueError("hex colors must use #RGB or #RRGGBB")
            try:
                channels = tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))
            except ValueError as exc:
                raise ValueError(f"invalid background color: {value}") from exc
        else:
            parts = [part.strip() for part in text.split(",")]
            if len(parts) != 3:
                raise ValueError("background color must be auto, #RRGGBB, or R,G,B")
            try:
                channels = tuple(int(part) for part in parts)
            except ValueError as exc:
                raise ValueError(f"invalid background color: {value}") from exc
    if any(channel < 0 or channel > 255 for channel in channels):
        raise ValueError("background color channels must be between 0 and 255")
    return channels  # type: ignore[return-value]


def estimate_background_color(source: str | Path | Image.Image) -> tuple[int, int, int]:
    """Estimate a solid background from the most common visible border color."""

    rgba = _image_copy(source).convert("RGBA")
    pixels = rgba.load()
    border: list[tuple[int, int, int]] = []
    for x in range(rgba.width):
        for y in ({0, rgba.height - 1} if rgba.height > 1 else {0}):
            red, green, blue, alpha = pixels[x, y]
            if alpha:
                border.append((red, green, blue))
    for y in range(1, max(1, rgba.height - 1)):
        for x in ({0, rgba.width - 1} if rgba.width > 1 else {0}):
            red, green, blue, alpha = pixels[x, y]
            if alpha:
                border.append((red, green, blue))
    if not border:
        return 255, 255, 255
    return Counter(border).most_common(1)[0][0]


def _border_connected(candidate: Any) -> Any:
    """Return only candidate pixels connected to any image edge (4-neighbor)."""

    height, width = candidate.shape
    if height == 0 or width == 0 or not bool(candidate.any()):
        return np.zeros_like(candidate, dtype=bool)
    if cv2 is not None:
        _, labels = cv2.connectedComponents(candidate.astype(np.uint8), connectivity=4)
        edge_labels = np.unique(
            np.concatenate((labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]))
        )
        edge_labels = edge_labels[edge_labels != 0]
        return np.isin(labels, edge_labels) if edge_labels.size else np.zeros_like(candidate, dtype=bool)

    connected = np.zeros_like(candidate, dtype=bool)
    queue: deque[tuple[int, int]] = deque()
    for x in range(width):
        if candidate[0, x]:
            queue.append((0, x))
        if height > 1 and candidate[height - 1, x]:
            queue.append((height - 1, x))
    for y in range(1, max(1, height - 1)):
        if candidate[y, 0]:
            queue.append((y, 0))
        if width > 1 and candidate[y, width - 1]:
            queue.append((y, width - 1))
    while queue:
        y, x = queue.popleft()
        if connected[y, x] or not candidate[y, x]:
            continue
        connected[y, x] = True
        if y:
            queue.append((y - 1, x))
        if y + 1 < height:
            queue.append((y + 1, x))
        if x:
            queue.append((y, x - 1))
        if x + 1 < width:
            queue.append((y, x + 1))
    return connected


def get_alpha_bbox(
    source: str | Path | Image.Image,
    *,
    threshold: int = 1,
) -> dict[str, int] | None:
    """Return the smallest bbox containing alpha >= threshold, or None."""

    if threshold < 0 or threshold > 255:
        raise ValueError("alpha threshold must be between 0 and 255")
    alpha = np.asarray(_image_copy(source).convert("RGBA"), dtype=np.uint8)[:, :, 3]
    visible = alpha >= threshold
    if not bool(visible.any()):
        return None
    y_values, x_values = np.nonzero(visible)
    left = int(x_values.min())
    top = int(y_values.min())
    right = int(x_values.max()) + 1
    bottom = int(y_values.max()) + 1
    return {"x": left, "y": top, "w": right - left, "h": bottom - top}


def remove_solid_background(
    source: str | Path | Image.Image,
    *,
    background: str | Sequence[int] = "auto",
    tolerance: float = 20,
    feather: float = 0,
    connected_only: bool = True,
    alpha_threshold: int = 1,
) -> tuple[Image.Image, dict[str, Any]]:
    """Make background-like pixels transparent and return diagnostics.

    Color distance uses the largest per-channel RGB difference, so tolerance is
    easy to interpret: 10 means every channel must be within 10 levels.
    """

    if not math.isfinite(float(tolerance)) or tolerance < 0 or tolerance > 255:
        raise ValueError("tolerance must be between 0 and 255")
    if not math.isfinite(float(feather)) or feather < 0 or feather > 255:
        raise ValueError("feather must be between 0 and 255")
    image = _image_copy(source).convert("RGBA")
    if isinstance(background, str) and background.strip().lower() == "auto":
        background_rgb = estimate_background_color(image)
        background_mode = "auto"
    else:
        background_rgb = parse_color(background)
        background_mode = "explicit"

    pixels = np.array(image, dtype=np.uint8, copy=True)
    rgb = pixels[:, :, :3].astype(np.int16)
    target = np.asarray(background_rgb, dtype=np.int16)
    distance = np.max(np.abs(rgb - target), axis=2).astype(np.float32)
    candidate = distance <= float(tolerance + feather)
    selected = _border_connected(candidate) if connected_only else candidate
    original_alpha = pixels[:, :, 3].copy()

    if feather > 0:
        opacity = np.clip((distance - float(tolerance)) / float(feather), 0.0, 1.0)
        softened_alpha = np.rint(original_alpha.astype(np.float32) * opacity).astype(np.uint8)
        pixels[:, :, 3][selected] = softened_alpha[selected]
    else:
        pixels[:, :, 3][selected] = 0

    output = Image.fromarray(pixels, mode="RGBA")
    new_alpha = pixels[:, :, 3]
    details = {
        "applied": True,
        "mode": background_mode,
        "background_rgb": list(background_rgb),
        "background_hex": "#{:02X}{:02X}{:02X}".format(*background_rgb),
        "tolerance": float(tolerance),
        "feather": float(feather),
        "connected_only": bool(connected_only),
        "removed_pixel_count": int(np.count_nonzero((original_alpha > 0) & (new_alpha == 0))),
        "softened_pixel_count": int(
            np.count_nonzero((new_alpha > 0) & (new_alpha < original_alpha))
        ),
        "alpha_bbox": get_alpha_bbox(output, threshold=alpha_threshold),
    }
    return output, details


def _edge_contacts(alpha_bbox: dict[str, int] | None, size: tuple[int, int]) -> list[str]:
    if alpha_bbox is None:
        return []
    width, height = size
    contacts: list[str] = []
    if alpha_bbox["x"] <= 0:
        contacts.append("left")
    if alpha_bbox["y"] <= 0:
        contacts.append("top")
    if alpha_bbox["x"] + alpha_bbox["w"] >= width:
        contacts.append("right")
    if alpha_bbox["y"] + alpha_bbox["h"] >= height:
        contacts.append("bottom")
    return contacts


def extract_asset(
    source_path: str | Path,
    output_path: str | Path,
    *,
    bbox: BBox,
    padding: float = 0,
    background: str | Sequence[int] | None = None,
    tolerance: float = 20,
    feather: float = 0,
    connected_only: bool = True,
    alpha_threshold: int = 1,
) -> dict[str, Any]:
    """Extract one asset and return a JSON-safe report."""

    source = Path(source_path).expanduser().resolve()
    destination = Path(output_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Source image not found: {source.name}")
    if destination == source:
        raise ValueError("output must not overwrite the source image")
    requested_x, requested_y, requested_w, requested_h = _bbox_values(bbox)
    crop, crop_bbox, warnings = crop_with_padding(source, bbox, padding=padding)
    opaque_fallback = False

    if background is None or (isinstance(background, str) and background.strip().lower() == "none"):
        asset = crop.convert("RGBA")
        removal: dict[str, Any] = {"applied": False, "alpha_bbox": get_alpha_bbox(asset, threshold=alpha_threshold)}
    else:
        asset, removal = remove_solid_background(
            crop,
            background=background,
            tolerance=tolerance,
            feather=feather,
            connected_only=connected_only,
            alpha_threshold=alpha_threshold,
        )
        if removal["alpha_bbox"] is None and get_alpha_bbox(crop.convert("RGBA"), threshold=alpha_threshold):
            asset = crop.convert("RGBA")
            opaque_fallback = True
            removal["fallback_opaque"] = True
            removal["alpha_bbox"] = get_alpha_bbox(asset, threshold=alpha_threshold)
            warnings.append(
                "Background removal would make the asset fully transparent; kept the opaque crop instead."
            )

    alpha_bbox = get_alpha_bbox(asset, threshold=alpha_threshold)
    contacts = _edge_contacts(alpha_bbox, asset.size)
    if alpha_bbox is None:
        warnings.append("The extracted asset has no visible pixels at the requested alpha threshold.")
    elif contacts:
        warnings.append(
            "Visible content touches the crop edge ("
            + ", ".join(contacts)
            + "); increase padding or expand the bbox if clipping is unintended."
        )

    suffix = destination.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        raise ValueError("JPEG cannot preserve transparency; use a .png or .webp output path")
    destination.parent.mkdir(parents=True, exist_ok=True)
    asset.save(destination)
    return {
        "version": "1.0",
        "source": source.name,
        "output": destination.name,
        "path_scope": "basename",
        "requested_bbox": {
            "x": requested_x,
            "y": requested_y,
            "w": requested_w,
            "h": requested_h,
        },
        "padding": float(padding),
        "crop_bbox": crop_bbox,
        "output_size": {"width": asset.width, "height": asset.height},
        "background_removal": removal,
        "opaque_fallback": opaque_fallback,
        "alpha_bbox": alpha_bbox,
        "alpha_threshold": int(alpha_threshold),
        "edge_contacts": contacts,
        "warnings": warnings,
    }


# Readable aliases for agents importing this utility interactively.
alpha_bbox = get_alpha_bbox
remove_background = remove_solid_background
crop_asset = crop_with_padding


def parse_cli_bbox(values: Sequence[str | float]) -> tuple[float, float, float, float]:
    """Accept either ``X Y W H`` or the workflow-friendly ``X,Y,W,H``."""

    parts: list[str] = []
    for value in values:
        parts.extend(part.strip() for part in str(value).split(",") if part.strip())
    if len(parts) != 4:
        raise ValueError("--bbox requires X Y W H or one comma-separated X,Y,W,H value")
    try:
        bbox = tuple(float(part) for part in parts)
    except ValueError as exc:
        raise ValueError("--bbox values must be numbers") from exc
    _bbox_values(bbox)
    return bbox  # type: ignore[return-value]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crop a reusable raster asset and optionally remove a solid background."
    )
    parser.add_argument("source", nargs="?", help="Source image path")
    parser.add_argument("output", nargs="?", help="Output PNG/WebP path")
    parser.add_argument("-i", "--input", dest="input_path", help="Source image (option form)")
    parser.add_argument("-o", "--output", dest="output_path", help="Output image (option form)")
    parser.add_argument(
        "--bbox",
        nargs="+",
        metavar="X,Y,W,H",
        required=True,
        help="Crop bbox in source pixels",
    )
    parser.add_argument("--padding", type=float, default=0)
    parser.add_argument(
        "--background",
        "--remove-background",
        dest="background",
        default="none",
        help="none, auto, #RRGGBB, or R,G,B (default: none)",
    )
    parser.add_argument("--tolerance", type=float, default=20)
    parser.add_argument("--feather", type=float, default=0)
    parser.add_argument(
        "--all-matching",
        action="store_true",
        help="Remove matching pixels everywhere, including enclosed regions",
    )
    parser.add_argument("--alpha-threshold", type=int, default=1)
    parser.add_argument("--report", help="Optional path for the JSON report")
    parser.add_argument("--compact", action="store_true", help="Emit compact JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.source and args.input_path:
        parser.error("provide the source either positionally or with --input, not both")
    if args.output and args.output_path:
        parser.error("provide the output either positionally or with --output, not both")
    source_path = args.input_path or args.source
    output_path = args.output_path or args.output
    if not source_path:
        parser.error("a source image is required (positional source or --input)")
    if not output_path:
        parser.error("an output image is required (positional output or --output)")
    try:
        bbox = parse_cli_bbox(args.bbox)
        report = extract_asset(
            source_path,
            output_path,
            bbox=bbox,
            padding=args.padding,
            background=args.background,
            tolerance=args.tolerance,
            feather=args.feather,
            connected_only=not args.all_matching,
            alpha_threshold=args.alpha_threshold,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    payload = json.dumps(
        report,
        ensure_ascii=False,
        indent=None if args.compact else 2,
        separators=(",", ":") if args.compact else None,
    )
    if args.report:
        report_path = Path(args.report).expanduser()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
