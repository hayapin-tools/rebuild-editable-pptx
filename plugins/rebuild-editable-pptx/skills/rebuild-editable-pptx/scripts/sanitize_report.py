#!/usr/bin/env python3
"""Create a share-safe copy of a JSON QA or analysis report."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path, PureWindowsPath
from typing import Any


PATH_KEYS = {
    "artifact_tool_entry",
    "candidate",
    "heatmap",
    "input",
    "inspect",
    "layout",
    "manifest",
    "output",
    "path",
    "pptx",
    "preview",
    "reference",
    "source",
}
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])")
HOME_PATH_RE = re.compile(
    r"(?:/" + r"Users/[^/\s\"']+|/home/[^/\s\"']+)(?:/[^\s\"']*)?"
)
WINDOWS_HOME_RE = re.compile(
    r"[A-Za-z]:\\Users\\[^\\\s\"']+(?:\\[^\s\"']*)?",
    re.IGNORECASE,
)
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
]


def _safe_file_placeholder(value: str) -> str:
    if re.match(r"^[A-Za-z]:\\", value):
        suffix = PureWindowsPath(value).suffix
    else:
        suffix = Path(value).suffix
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,10}", suffix):
        suffix = ""
    return f"<redacted-file>{suffix.lower()}"


def _sanitize_string(value: str, *, key: str | None = None) -> str:
    if key in PATH_KEYS:
        return _safe_file_placeholder(value)
    sanitized = HOME_PATH_RE.sub("<local-path>", value)
    sanitized = WINDOWS_HOME_RE.sub("<local-path>", sanitized)
    sanitized = EMAIL_RE.sub("<redacted-email>", sanitized)
    for pattern in SECRET_PATTERNS:
        sanitized = pattern.sub("<redacted-secret>", sanitized)
    return sanitized


def sanitize_report(value: Any, *, key: str | None = None) -> Any:
    """Recursively redact common local paths, emails, keys, and path fields."""

    if isinstance(value, dict):
        sanitized = {
            str(child_key): sanitize_report(child_value, key=str(child_key))
            for child_key, child_value in value.items()
        }
        if key is None:
            sanitized["privacy_sanitization"] = {
                "sanitized": True,
                "path_fields": "redacted",
                "emails_and_common_secret_patterns": "redacted",
                "content_review_required": True,
            }
        return sanitized
    if isinstance(value, list):
        return [sanitize_report(item, key=key) for item in value]
    if isinstance(value, str):
        return _sanitize_string(value, key=key)
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Private JSON report")
    parser.add_argument("--output", required=True, type=Path, help="Share-safe JSON copy")
    args = parser.parse_args(argv)

    source = args.input.expanduser().resolve()
    destination = args.output.expanduser().resolve()
    if source == destination:
        parser.error("--output must not overwrite the private source report")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"error: input report not found: {source.name}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"error: input report is not valid JSON: {exc}", file=sys.stderr)
        return 2

    sanitized = sanitize_report(payload)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(destination.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
