from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "run_apple_vision_ocr.py"


@unittest.skipUnless(sys.platform == "darwin", "Apple Vision is macOS-only")
class AppleVisionOcrTest(unittest.TestCase):
    def test_recognizes_large_text_and_reports_pixel_bbox(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            image_path = tmp / "source.png"
            output_path = tmp / "ocr.json"
            image = Image.new("RGB", (800, 240), "white")
            draw = ImageDraw.Draw(image)
            font = ImageFont.truetype(
                "/System/Library/Fonts/Supplemental/Arial.ttf", 72
            )
            draw.text((60, 70), "EDITABLE 123", fill="black", font=font)
            image.save(image_path)

            result = subprocess.run(
                [
                    sys.executable,
                    str(WRAPPER),
                    "--input",
                    str(image_path),
                    "--output",
                    str(output_path),
                    "--languages",
                    "en-US",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            if result.returncode != 0 and (
                "GenericObjCError" in result.stderr
                or "CVPixelBuffer" in result.stderr
                or "kern.hv_vmm_present" in result.stderr
            ):
                self.skipTest("Apple Vision is blocked by the current process sandbox")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(output_path.read_text(encoding="utf-8"))
            recognized = " ".join(region["text"] for region in report["regions"])
            self.assertIn("EDITABLE", recognized.upper())
            self.assertIn("123", recognized)
            self.assertEqual(report["width"], 800)
            self.assertEqual(report["height"], 240)
            self.assertEqual(report["input"], "source.png")
            self.assertEqual(report["path_scope"], "basename")
            self.assertNotIn(str(tmp), json.dumps(report, ensure_ascii=False))
            self.assertTrue(all(region["bbox"]["w"] > 0 for region in report["regions"]))


if __name__ == "__main__":
    unittest.main()
