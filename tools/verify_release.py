#!/usr/bin/env python3
"""Independently verify generated release archives, hashes, and safe contents."""

from __future__ import annotations

import argparse
import hashlib
import json
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath

from verify_distribution import (
    EMAIL_RE,
    REAL_MAC_HOME_RE,
    REAL_WINDOWS_HOME_RE,
    SECRET_PATTERNS,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = REPO_ROOT / "dist"
PLUGIN_NAME = "rebuild-editable-pptx"
TEXT_SUFFIXES = {".json", ".md", ".mjs", ".py", ".swift", ".yaml", ".yml"}
FORBIDDEN_PARTS = {".git", "__pycache__", ".pytest_cache", "output"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_checksums(path: Path, errors: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        errors.append("missing SHA256SUMS.txt")
        return result
    for line_number, line in enumerate(lines, start=1):
        parts = line.split("  ", 1)
        if len(parts) != 2 or len(parts[0]) != 64:
            errors.append(f"invalid SHA256SUMS.txt line {line_number}")
            continue
        digest, name = parts
        if name in result:
            errors.append(f"duplicate checksum entry: {name}")
        result[name] = digest
    return result


def scan_text(name: str, text: str, errors: list[str]) -> None:
    for line_number, line in enumerate(text.splitlines(), start=1):
        if REAL_MAC_HOME_RE.search(line):
            errors.append(f"personal macOS path in {name}:{line_number}")
        if REAL_WINDOWS_HOME_RE.search(line):
            errors.append(f"personal Windows path in {name}:{line_number}")
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(line):
                errors.append(f"{label} pattern in {name}:{line_number}")
        for email in EMAIL_RE.findall(line):
            if not email.endswith("@users.noreply.github.com"):
                errors.append(f"email address in {name}:{line_number}")


def verify_zip(path: Path, required_entry: str, errors: list[str]) -> None:
    try:
        archive = zipfile.ZipFile(path)
    except (FileNotFoundError, zipfile.BadZipFile) as exc:
        errors.append(f"cannot open {path.name}: {exc}")
        return
    with archive:
        corrupt = archive.testzip()
        if corrupt:
            errors.append(f"CRC failure in {path.name}: {corrupt}")
        names = archive.namelist()
        if required_entry not in names:
            errors.append(f"{path.name} is missing {required_entry}")
        if "LICENSE" not in names:
            errors.append(f"{path.name} is missing LICENSE")
        for info in archive.infolist():
            name = info.filename
            pure = PurePosixPath(name)
            mode = info.external_attr >> 16
            if pure.is_absolute() or ".." in pure.parts:
                errors.append(f"unsafe path in {path.name}: {name}")
                continue
            if stat.S_ISLNK(mode):
                errors.append(f"symlink member in {path.name}: {name}")
                continue
            if any(part in FORBIDDEN_PARTS for part in pure.parts) or pure.name.startswith("~$"):
                errors.append(f"forbidden member in {path.name}: {name}")
                continue
            if name != "LICENSE" and not name.startswith(f"{PLUGIN_NAME}/"):
                errors.append(f"member outside expected archive root in {path.name}: {name}")
            if info.is_dir():
                continue
            if pure.suffix.lower() in TEXT_SUFFIXES or pure.name == "LICENSE":
                try:
                    text = archive.read(info).decode("utf-8")
                except UnicodeDecodeError:
                    errors.append(f"non-UTF-8 text member in {path.name}: {name}")
                    continue
                scan_text(f"{path.name}:{name}", text, errors)
            else:
                errors.append(f"unexpected binary member in {path.name}: {name}")


def verify_dist(dist_dir: Path = DIST_DIR) -> list[str]:
    errors: list[str] = []
    try:
        version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        errors.append("missing VERSION")
        return errors

    expected_zips = {
        f"{PLUGIN_NAME}-skill-{version}.zip": f"{PLUGIN_NAME}/SKILL.md",
        f"{PLUGIN_NAME}-plugin-{version}.zip": f"{PLUGIN_NAME}/.codex-plugin/plugin.json",
    }
    expected_files = {*expected_zips, "release-manifest.json", "SHA256SUMS.txt"}
    actual_files = {path.name for path in dist_dir.iterdir() if path.is_file()} if dist_dir.is_dir() else set()
    if actual_files != expected_files:
        errors.append(
            f"dist file set mismatch: expected {sorted(expected_files)}, got {sorted(actual_files)}"
        )

    manifest_path = dist_dir / "release-manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append("missing release-manifest.json")
        manifest = {}
    except json.JSONDecodeError as exc:
        errors.append(f"invalid release-manifest.json: {exc}")
        manifest = {}
    if manifest.get("name") != PLUGIN_NAME or manifest.get("version") != version:
        errors.append("release manifest name/version mismatch")
    artifacts = manifest.get("artifacts")
    artifact_map = {
        item.get("file"): item
        for item in artifacts
        if isinstance(item, dict) and isinstance(item.get("file"), str)
    } if isinstance(artifacts, list) else {}
    if set(artifact_map) != set(expected_zips):
        errors.append("release manifest artifact set mismatch")

    for name, required_entry in expected_zips.items():
        path = dist_dir / name
        if path.is_file():
            digest = sha256(path)
            item = artifact_map.get(name, {})
            if item.get("sha256") != digest:
                errors.append(f"release manifest hash mismatch: {name}")
            if item.get("bytes") != path.stat().st_size:
                errors.append(f"release manifest size mismatch: {name}")
        verify_zip(path, required_entry, errors)

    checksums = parse_checksums(dist_dir / "SHA256SUMS.txt", errors)
    checksum_targets = [*expected_zips, "release-manifest.json"]
    if set(checksums) != set(checksum_targets):
        errors.append("SHA256SUMS.txt file set mismatch")
    for name in checksum_targets:
        path = dist_dir / name
        if path.is_file() and checksums.get(name) != sha256(path):
            errors.append(f"SHA256SUMS.txt hash mismatch: {name}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args()
    errors = verify_dist()
    payload = {"passed": not errors, "errors": errors}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"release verification: {'PASS' if not errors else 'FAIL'}")
        for error in errors:
            print(f"error: {error}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
