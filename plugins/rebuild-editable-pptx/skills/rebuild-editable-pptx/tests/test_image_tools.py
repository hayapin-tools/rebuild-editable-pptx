from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analyze_source = load_script("analyze_source")
extract_asset = load_script("extract_asset")


class AnalyzeSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def test_image_metadata_and_dominant_colors(self):
        path = self.root / "colors.png"
        image = Image.new("RGB", (20, 10), "#FF0000")
        ImageDraw.Draw(image).rectangle((15, 0, 19, 9), fill="#0000FF")
        image.save(path)

        metadata = analyze_source.get_image_metadata(path)
        colors = analyze_source.get_dominant_colors(path, count=2, sample_limit=10_000)

        self.assertEqual(metadata["width"], 20)
        self.assertEqual(metadata["height"], 10)
        self.assertEqual(metadata["mode"], "RGB")
        self.assertEqual(metadata["format"], "PNG")
        self.assertFalse(metadata["has_alpha"])
        self.assertEqual(colors[0]["hex"], "#FF0000")
        self.assertAlmostEqual(colors[0]["ratio"], 0.75, places=2)
        self.assertEqual(colors[1]["hex"], "#0000FF")
        self.assertAlmostEqual(colors[1]["ratio"], 0.25, places=2)

    def test_parse_tesseract_tsv_keeps_bbox_text_and_confidence(self):
        tsv = "\n".join(
            [
                "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
                "5\t1\t1\t1\t1\t1\t12\t34\t56\t20\t96.5000\t看護",
                "5\t1\t1\t1\t1\t2\t70\t34\t42\t20\t72.2500\tCare",
                "4\t1\t1\t1\t2\t0\t0\t0\t0\t0\t-1\t",
            ]
        )

        tokens = analyze_source.parse_tesseract_tsv(tsv, min_confidence=80)

        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0]["id"], "ocr-0001")
        self.assertEqual(tokens[0]["text"], "看護")
        self.assertEqual(tokens[0]["bbox"], {"x": 12, "y": 34, "w": 56, "h": 20})
        self.assertAlmostEqual(tokens[0]["raw_confidence"], 96.5)
        self.assertAlmostEqual(tokens[0]["confidence"], 0.965)

    @unittest.skipUnless(getattr(analyze_source, "cv2", None) is not None, "OpenCV unavailable")
    def test_detect_geometry_finds_rectangle_circle_and_line_candidates(self):
        path = self.root / "geometry.png"
        image = Image.new("RGB", (320, 220), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 20, 130, 100), outline="black", width=4)
        draw.ellipse((190, 35, 260, 105), outline="black", width=4)
        draw.line((30, 180, 285, 180), fill="black", width=4)
        image.save(path)

        result = analyze_source.detect_geometry(path, min_area=100)

        self.assertTrue(
            any(abs(item["bbox"]["x"] - 20) <= 8 and abs(item["bbox"]["y"] - 20) <= 8 for item in result["rectangles"]),
            result,
        )
        self.assertTrue(
            any(abs(item["center"]["x"] - 225) <= 8 and abs(item["center"]["y"] - 70) <= 8 for item in result["circles"]),
            result,
        )
        self.assertTrue(
            any(abs(item["start"]["y"] - item["end"]["y"]) <= 5 and item["length"] >= 200 for item in result["lines"]),
            result,
        )

    def test_analyze_source_degrades_with_warnings(self):
        path = self.root / "plain.png"
        Image.new("RGB", (16, 12), "white").save(path)

        with mock.patch.object(analyze_source, "cv2", None):
            result = analyze_source.analyze_source(
                path,
                tesseract_cmd="definitely-not-a-real-tesseract-command",
            )

        self.assertFalse(result["ocr"]["available"])
        self.assertEqual(result["geometry"], {"rectangles": [], "circles": [], "lines": []})
        warning_text = " ".join(result["warnings"]).lower()
        self.assertIn("tesseract", warning_text)
        self.assertIn("opencv", warning_text)
        json.dumps(result, ensure_ascii=False)

    def test_analyze_source_cli_writes_json(self):
        source = self.root / "cli-source.png"
        output = self.root / "analysis.json"
        Image.new("RGB", (14, 9), "#FAFAFA").save(source)

        completed = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "analyze_source.py"),
                "--input",
                str(source),
                "--languages",
                "jpn+eng",
                "--no-ocr",
                "--no-geometry",
                "--output",
                str(output),
            ],
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["source"]["width"], 14)
        self.assertEqual(payload["source"]["height"], 9)
        self.assertEqual(payload["source"]["path"], "cli-source.png")
        self.assertEqual(payload["source"]["path_scope"], "basename")
        self.assertNotIn(str(self.root), json.dumps(payload, ensure_ascii=False))

    def test_analyze_source_cli_refuses_to_overwrite_source(self):
        source = self.root / "keep-source.png"
        Image.new("RGB", (11, 7), "white").save(source)

        completed = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "analyze_source.py"),
                "--input",
                str(source),
                "--output",
                str(source),
                "--no-ocr",
                "--no-geometry",
            ],
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(completed.returncode, 2)
        with Image.open(source) as preserved:
            self.assertEqual(preserved.size, (11, 7))


class ExtractAssetTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def test_crop_with_padding_expands_and_clamps_bbox(self):
        image = Image.new("RGB", (20, 20), "white")

        crop, crop_bbox, warnings = extract_asset.crop_with_padding(
            image,
            (5, 5, 10, 10),
            padding=3,
        )

        self.assertEqual(crop.size, (16, 16))
        self.assertEqual(crop_bbox, {"x": 2, "y": 2, "w": 16, "h": 16})
        self.assertEqual(warnings, [])

        edge_crop, edge_bbox, edge_warnings = extract_asset.crop_with_padding(
            image,
            (0, 0, 5, 5),
            padding=4,
        )
        self.assertEqual(edge_crop.size, (9, 9))
        self.assertEqual(edge_bbox, {"x": 0, "y": 0, "w": 9, "h": 9})
        self.assertTrue(any("clamp" in warning.lower() for warning in edge_warnings))

    def test_remove_solid_background_preserves_enclosed_matching_color(self):
        image = Image.new("RGBA", (20, 20), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((4, 4, 15, 15), outline="#D02020", width=2)

        result, details = extract_asset.remove_solid_background(
            image,
            background="auto",
            tolerance=5,
            feather=0,
        )

        self.assertEqual(result.getpixel((0, 0))[3], 0)
        self.assertEqual(result.getpixel((4, 4))[3], 255)
        self.assertEqual(result.getpixel((10, 10))[3], 255)
        self.assertEqual(details["background_hex"], "#FFFFFF")
        self.assertEqual(details["alpha_bbox"], {"x": 4, "y": 4, "w": 12, "h": 12})

    def test_remove_solid_background_can_feather_edges(self):
        image = Image.new("RGBA", (3, 1), (255, 255, 255, 255))
        image.putpixel((1, 0), (245, 245, 245, 255))
        image.putpixel((2, 0), (210, 210, 210, 255))

        result, _ = extract_asset.remove_solid_background(
            image,
            background="#FFFFFF",
            tolerance=0,
            feather=20,
            connected_only=False,
        )

        self.assertEqual(result.getpixel((0, 0))[3], 0)
        self.assertTrue(100 <= result.getpixel((1, 0))[3] <= 155)
        self.assertEqual(result.getpixel((2, 0))[3], 255)

    def test_extract_asset_writes_png_and_reports_possible_clipping(self):
        source = self.root / "source.png"
        output = self.root / "asset.png"
        image = Image.new("RGB", (24, 24), "white")
        ImageDraw.Draw(image).rectangle((8, 7, 17, 16), fill="#1769AA")
        image.save(source)

        report = extract_asset.extract_asset(
            source,
            output,
            bbox=(8, 7, 5, 10),
            padding=0,
            background="auto",
            tolerance=5,
        )

        self.assertTrue(output.exists())
        self.assertEqual(report["alpha_bbox"], {"x": 0, "y": 0, "w": 5, "h": 10})
        self.assertIn("left", report["edge_contacts"])
        self.assertIn("right", report["edge_contacts"])
        self.assertTrue(any("touch" in warning.lower() for warning in report["warnings"]))
        self.assertEqual(report["source"], "source.png")
        self.assertEqual(report["output"], "asset.png")
        self.assertNotIn(str(self.root), json.dumps(report, ensure_ascii=False))

    def test_extract_asset_cli_writes_asset_and_report(self):
        source = self.root / "cli-source.png"
        output = self.root / "cli-asset.png"
        report_path = self.root / "cli-report.json"
        image = Image.new("RGB", (30, 20), "white")
        ImageDraw.Draw(image).rectangle((8, 5, 21, 14), fill="#1877B8")
        image.save(source)

        completed = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "extract_asset.py"),
                "--input",
                str(source),
                "--output",
                str(output),
                "--bbox",
                "5,2,20,16",
                "--remove-background",
                "auto",
                "--tolerance",
                "5",
                "--report",
                str(report_path),
            ],
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(output.exists())
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["alpha_bbox"], {"x": 3, "y": 3, "w": 14, "h": 10})
        self.assertEqual(report["edge_contacts"], [])
        self.assertEqual(report["source"], "cli-source.png")
        self.assertEqual(report["output"], "cli-asset.png")
        self.assertNotIn(str(self.root), json.dumps(report, ensure_ascii=False))

    def test_extract_asset_refuses_to_overwrite_source(self):
        source = self.root / "keep-source.png"
        Image.new("RGB", (20, 20), "white").save(source)

        with self.assertRaisesRegex(ValueError, "source"):
            extract_asset.extract_asset(
                source,
                source,
                bbox=(2, 2, 10, 10),
            )

        with Image.open(source) as preserved:
            self.assertEqual(preserved.size, (20, 20))


if __name__ == "__main__":
    unittest.main()
