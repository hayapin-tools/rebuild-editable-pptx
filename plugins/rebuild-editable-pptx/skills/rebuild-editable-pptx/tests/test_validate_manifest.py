from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from validate_manifest import validate_manifest  # noqa: E402


class ValidateManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        fixture = SKILL_ROOT / "tests" / "fixtures" / "sample-manifest.json"
        cls.sample = json.loads(fixture.read_text(encoding="utf-8"))

    def test_sample_manifest_is_valid_and_overlaps_are_warnings(self) -> None:
        report = validate_manifest(copy.deepcopy(self.sample), manifest_path=None)

        self.assertTrue(report["valid"], report)
        self.assertEqual([], report["errors"])
        overlap_warnings = [
            item for item in report["warnings"] if item["code"] == "bbox_overlap"
        ]
        self.assertTrue(overlap_warnings)
        self.assertTrue(all(item["severity"] == "warning" for item in overlap_warnings))

    def test_common_object_fields_are_rejected_when_invalid(self) -> None:
        manifest = copy.deepcopy(self.sample)
        objects = manifest["slides"][0]["objects"]
        objects[1]["id"] = objects[0]["id"]
        objects[2]["type"] = "unknown"
        objects[3]["bbox"]["x"] = -1
        objects[4]["confidence"]["overall"] = 1.1

        report = validate_manifest(manifest)
        codes = {item["code"] for item in report["errors"]}

        self.assertFalse(report["valid"])
        self.assertIn("duplicate_object_id", codes)
        self.assertIn("invalid_object_type", codes)
        self.assertIn("bbox_out_of_bounds", codes)
        self.assertIn("invalid_confidence", codes)

    def test_connector_references_must_exist_and_be_complete(self) -> None:
        manifest = copy.deepcopy(self.sample)
        connector = manifest["slides"][0]["objects"][0]
        connector["to_id"] = "missing-card"
        connector.pop("from_side")

        report = validate_manifest(manifest)
        codes = {item["code"] for item in report["errors"]}

        self.assertIn("missing_connector_target", codes)
        self.assertIn("missing_connector_side", codes)

        connector.pop("from_id")
        connector.pop("to_id")
        connector.pop("to_side")
        report = validate_manifest(manifest)
        self.assertIn(
            "missing_bbox",
            {item["code"] for item in report["errors"]},
        )

    def test_table_dimensions_and_merge_ranges_are_checked(self) -> None:
        manifest = copy.deepcopy(self.sample)
        table = next(
            item for item in manifest["slides"][0]["objects"] if item["type"] == "table"
        )
        table["values"] = [["only one cell"]]
        table["column_widths"] = [744]
        table["row_heights"] = [150]
        table["merges"] = [[0, 0, 9, 1]]

        report = validate_manifest(manifest)
        codes = {item["code"] for item in report["errors"]}

        self.assertIn("table_values_dimensions", codes)
        self.assertIn("table_column_widths", codes)
        self.assertIn("table_row_heights", codes)
        self.assertIn("table_merge_out_of_bounds", codes)

    def test_image_reference_alt_and_data_url_are_checked(self) -> None:
        manifest = copy.deepcopy(self.sample)
        image = next(
            item for item in manifest["slides"][0]["objects"] if item["type"] == "image"
        )

        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            image.pop("data_url")
            image["src"] = "assets/not-found.png"
            image["alt"] = "   "
            report = validate_manifest(manifest, manifest_path=manifest_path)

        codes = {item["code"] for item in report["errors"]}
        self.assertIn("missing_image_source", codes)
        self.assertIn("missing_image_alt", codes)

        image.pop("src")
        image["alt"] = "icon"
        image["data_url"] = "data:image/png;base64,not-base64!"
        report = validate_manifest(manifest)
        self.assertIn(
            "invalid_image_data_url",
            {item["code"] for item in report["errors"]},
        )

        image.pop("role")
        report = validate_manifest(manifest)
        self.assertIn(
            "invalid_image_role",
            {item["code"] for item in report["errors"]},
        )


if __name__ == "__main__":
    unittest.main()
