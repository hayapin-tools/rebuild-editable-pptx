from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import build_release  # noqa: E402
import verify_distribution  # noqa: E402


class DistributionPrivacyTests(unittest.TestCase):
    def test_plugin_tree_rejects_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = root / "plugins" / "rebuild-editable-pptx"
            plugin.mkdir(parents=True)
            target = root / "private.txt"
            target.write_text("private\n", encoding="utf-8")
            link = plugin / "leak.md"
            try:
                link.symlink_to(target)
            except OSError as exc:
                self.skipTest(f"symlinks unavailable: {exc}")

            errors: list[str] = []
            with mock.patch.object(verify_distribution, "REPO_ROOT", root), mock.patch.object(
                verify_distribution, "PLUGIN_DIR", plugin
            ):
                verify_distribution.validate_plugin_tree(errors)

            self.assertTrue(any("symbolic links" in error for error in errors), errors)

    def test_plugin_tree_rejects_unreviewed_binary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugin = root / "plugins" / "rebuild-editable-pptx"
            plugin.mkdir(parents=True)
            (plugin / "source-slide.png").write_bytes(b"not-a-public-asset")

            errors: list[str] = []
            with mock.patch.object(verify_distribution, "REPO_ROOT", root), mock.patch.object(
                verify_distribution, "PLUGIN_DIR", plugin
            ):
                verify_distribution.validate_plugin_tree(errors)

            self.assertTrue(any("not allowlisted" in error for error in errors), errors)

    def test_zip_builder_refuses_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            target = root / "private.md"
            target.write_text("private\n", encoding="utf-8")
            link = source / "leak.md"
            try:
                link.symlink_to(target)
            except OSError as exc:
                self.skipTest(f"symlinks unavailable: {exc}")

            with zipfile.ZipFile(root / "test.zip", "w") as archive:
                with self.assertRaisesRegex(RuntimeError, "symbolic links"):
                    build_release.add_tree(archive, source, build_release.PurePosixPath("bundle"))


if __name__ == "__main__":
    unittest.main()
