from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw


SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from compare_render import compare_images  # noqa: E402
from validate_pptx import inspect_pptx  # noqa: E402


PRESENTATION_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldSz cx="9144000" cy="5143500" type="screen16x9"/>
</p:presentation>
"""


def _slide_xml(text: str | None = None, picture_coverage: float | None = None) -> str:
    text_shape = ""
    if text is not None:
        text_shape = f"""
        <p:sp>
          <p:nvSpPr><p:cNvPr id="2" name="title"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
          <p:spPr><a:xfrm><a:off x="400000" y="300000"/><a:ext cx="5000000" cy="800000"/></a:xfrm></p:spPr>
          <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody>
        </p:sp>
        """
    picture = ""
    if picture_coverage is not None:
        width = int(9144000 * picture_coverage)
        picture = f"""
        <p:pic>
          <p:nvPicPr><p:cNvPr id="3" name="flat-image"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>
          <p:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
          <p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{width}" cy="5143500"/></a:xfrm></p:spPr>
        </p:pic>
        """
    return f"""\
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld><p:spTree>
    <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
    <p:grpSpPr/>
    {picture}
    {text_shape}
  </p:spTree></p:cSld>
</p:sld>
"""


def _write_pptx(path: Path, *, text: str | None = None, picture_coverage: float | None = None) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ppt/presentation.xml", PRESENTATION_XML)
        archive.writestr("ppt/slides/slide1.xml", _slide_xml(text, picture_coverage))


def _manifest(text: str = "画像から編集可能なPowerPointへ", confidence: float = 1.0) -> dict:
    return {
        "version": "1.0",
        "mode": "balanced",
        "source": {"path": "source.png", "width": 1280, "height": 720},
        "quality_targets": {
            "text_exact": 1.0,
            "editable_area": 0.95,
            "visual_similarity": 0.95,
        },
        "slides": [
            {
                "id": "slide-01",
                "width": 1280,
                "height": 720,
                "background": "#FFFFFF",
                "objects": [
                    {
                        "id": "title",
                        "type": "text",
                        "z": 1,
                        "bbox": {"x": 10, "y": 10, "w": 600, "h": 100},
                        "text": text,
                        "confidence": {"overall": confidence, "text": confidence},
                        "evidence": [],
                    }
                ],
            }
        ],
    }


class CompareRenderTests(unittest.TestCase):
    def test_identical_images_score_one_and_write_heatmap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reference = tmp_path / "reference.png"
            candidate = tmp_path / "candidate.png"
            heatmap = tmp_path / "heatmap.png"
            image = Image.new("RGB", (64, 40), "white")
            ImageDraw.Draw(image).rectangle((8, 8, 54, 30), outline="black", width=2)
            image.save(reference)
            image.save(candidate)

            report = compare_images(reference, candidate, heatmap_path=heatmap)

            self.assertAlmostEqual(1.0, report["metrics"]["structural_similarity"], places=6)
            self.assertAlmostEqual(1.0, report["metrics"]["edge_f1"], places=6)
            self.assertAlmostEqual(1.0, report["metrics"]["color_similarity"], places=6)
            self.assertAlmostEqual(1.0, report["weighted_score"], places=6)
            self.assertEqual(0.0, report["metrics"]["changed_pixel_ratio"])
            self.assertEqual([], report["difference_regions"])
            self.assertTrue(heatmap.is_file())
            self.assertEqual(report["reference"], "reference.png")
            self.assertEqual(report["candidate"], "candidate.png")
            self.assertEqual(report["heatmap"], "heatmap.png")
            self.assertNotIn(str(tmp_path), json.dumps(report, ensure_ascii=False))

    def test_resize_and_difference_regions_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reference = tmp_path / "reference.png"
            candidate = tmp_path / "candidate.png"
            heatmap = tmp_path / "heatmap.png"
            Image.new("RGB", (80, 50), "white").save(reference)
            changed = Image.new("RGB", (40, 25), "white")
            ImageDraw.Draw(changed).rectangle((10, 5, 20, 15), fill="red")
            changed.save(candidate)

            report = compare_images(
                reference,
                candidate,
                heatmap_path=heatmap,
                min_region_area=1,
            )

            self.assertTrue(report["candidate_resized"])
            self.assertGreater(report["metrics"]["changed_pixel_ratio"], 0)
            self.assertLess(report["weighted_score"], 1)
            self.assertTrue(report["difference_regions"])
            region = report["difference_regions"][0]
            self.assertGreater(region["area"], 0)
            self.assertGreater(region["edge_error"], 0)


class ValidatePptxTests(unittest.TestCase):
    def test_native_text_and_manifest_name_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pptx = Path(tmp) / "native.pptx"
            expected = "画像から編集可能なPowerPointへ"
            _write_pptx(pptx, text=expected)

            report = inspect_pptx(pptx, manifest=_manifest(expected))

            self.assertTrue(report["passed"], report)
            self.assertEqual("native.pptx", report["pptx"])
            self.assertEqual("basename", report["path_scope"])
            self.assertEqual(1, report["counts"]["shapes"])
            self.assertEqual(1, report["counts"]["text_runs"])
            self.assertEqual([], report["text_gate"]["missing_high_confidence"])
            self.assertEqual([], report["manifest_reconciliation"]["missing_object_names"])
            self.assertAlmostEqual(1.0, report["editability_gate"]["editable_area"])

    def test_full_slide_picture_is_a_hard_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pptx = Path(tmp) / "flat.pptx"
            _write_pptx(pptx, picture_coverage=0.95)

            report = inspect_pptx(pptx, manifest={**_manifest(), "slides": [{**_manifest()["slides"][0], "objects": []}]})

            self.assertFalse(report["passed"])
            self.assertEqual(1, report["counts"]["pictures"])
            self.assertTrue(report["editability_gate"]["full_slide_pictures"])
            self.assertIn(
                "full_slide_picture",
                {item["code"] for item in report["errors"]},
            )

    def test_declared_photo_background_is_allowed_and_excluded_from_editable_area(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pptx = Path(tmp) / "photo-background.pptx"
            _write_pptx(pptx, picture_coverage=1.0)
            manifest = _manifest()
            manifest["slides"][0]["objects"] = [
                {
                    "id": "flat-image",
                    "type": "image",
                    "z": 0,
                    "bbox": {"x": 0, "y": 0, "w": 1280, "h": 720},
                    "role": "photo_background",
                    "src": "background.jpg",
                    "alt": "full-frame source photo",
                    "confidence": {"overall": 1.0},
                    "evidence": [],
                }
            ]

            report = inspect_pptx(pptx, manifest=manifest)

            self.assertTrue(report["passed"], report)
            self.assertTrue(report["editability_gate"]["full_slide_pictures"][0]["allowed"])
            self.assertEqual("photo_background", report["editability_gate"]["full_slide_pictures"][0]["allow_reason"])
            self.assertAlmostEqual(1.0, report["editability_gate"]["editable_area"])

    def test_missing_high_confidence_text_fails_but_low_confidence_needs_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pptx = Path(tmp) / "empty.pptx"
            _write_pptx(pptx)

            high = inspect_pptx(pptx, manifest=_manifest(confidence=1.0))
            low = inspect_pptx(pptx, manifest=_manifest(confidence=0.4))

            self.assertFalse(high["passed"])
            self.assertTrue(high["text_gate"]["missing_high_confidence"])
            self.assertEqual([], low["text_gate"]["missing_high_confidence"])
            self.assertTrue(low["text_gate"]["needs_review"])


if __name__ == "__main__":
    unittest.main()
