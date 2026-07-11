from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "sanitize_report.py"
SPEC = importlib.util.spec_from_file_location("sanitize_report", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"Cannot load {SCRIPT}")
sanitize_report_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sanitize_report_module)


class SanitizeReportTests(unittest.TestCase):
    def test_redacts_path_fields_emails_home_paths_and_secrets(self) -> None:
        mac_home = "/" + "Users/alice"
        email = "alice" + "@example.com"
        secret = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
        payload = {
            "pptx": f"{mac_home}/Patients/Tanaka-case.pptx",
            "artifact_tool_entry": f"{mac_home}/runtime/node_modules/tool/index.js",
            "message": (
                f"failed at {mac_home}/tmp/source.png for {email} "
                f"using {secret}"
            ),
            "slides": [{"preview": "C:\\Users\\Alice\\Desktop\\preview.png"}],
        }

        sanitized = sanitize_report_module.sanitize_report(payload)
        text = json.dumps(sanitized, ensure_ascii=False)

        self.assertEqual(sanitized["pptx"], "<redacted-file>.pptx")
        self.assertEqual(sanitized["artifact_tool_entry"], "<redacted-file>.js")
        self.assertEqual(sanitized["slides"][0]["preview"], "<redacted-file>.png")
        self.assertNotIn("alice", text.lower())
        self.assertNotIn("example.com", text)
        self.assertNotIn(secret, text)
        self.assertTrue(sanitized["privacy_sanitization"]["sanitized"])

    def test_cli_refuses_to_overwrite_private_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.json"
            path.write_text("{}\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--output", str(path)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must not overwrite", result.stderr)


if __name__ == "__main__":
    unittest.main()
