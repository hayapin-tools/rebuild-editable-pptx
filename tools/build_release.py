#!/usr/bin/env python3
"""Build deterministic standalone-skill and Codex-plugin release archives."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath

from verify_distribution import (
    IGNORED_GENERATED_PARTS,
    PLUGIN_DIR,
    PLUGIN_NAME,
    REPO_ROOT,
    SKILL_DIR,
    is_allowed_plugin_file,
    verify,
)


DIST_DIR = REPO_ROOT / "dist"
FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
SKIP_PARTS = IGNORED_GENERATED_PARTS
SKIP_NAMES = {".DS_Store"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def include_file(path: Path) -> bool:
    if path.is_symlink():
        return False
    if path.name in SKIP_NAMES or path.name.startswith("~$"):
        return False
    if path.suffix.lower() in SKIP_SUFFIXES:
        return False
    return not any(part in SKIP_PARTS for part in path.parts) and is_allowed_plugin_file(path)


def zip_info(archive_name: str, executable: bool = False) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(archive_name, date_time=FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    mode = 0o100755 if executable else 0o100644
    info.external_attr = mode << 16
    info.create_system = 3
    return info


def add_tree(
    archive: zipfile.ZipFile,
    source_root: Path,
    archive_root: PurePosixPath,
) -> None:
    for path in sorted(source_root.rglob("*")):
        if path.is_symlink():
            raise RuntimeError(f"symbolic links are forbidden in release inputs: {path}")
        if not path.is_file() or not include_file(path):
            continue
        resolved = path.resolve(strict=True)
        try:
            resolved.relative_to(source_root.resolve(strict=True))
        except ValueError as exc:
            raise RuntimeError(f"release input escapes its source root: {path}") from exc
        relative = PurePosixPath(path.relative_to(source_root).as_posix())
        archive_name = str(archive_root / relative)
        executable = "scripts" in relative.parts and path.suffix in {".py", ".mjs", ".swift"}
        archive.writestr(zip_info(archive_name, executable), path.read_bytes())


def build_zip(path: Path, source_root: Path, required_entry: str) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        add_tree(archive, source_root, PurePosixPath(PLUGIN_NAME))
        archive.writestr(zip_info("LICENSE"), (REPO_ROOT / "LICENSE").read_bytes())
    verify_zip(path, required_entry)


def verify_zip(path: Path, required_entry: str) -> None:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if archive.testzip() is not None:
            raise RuntimeError(f"corrupt archive member in {path.name}")
        if required_entry not in names:
            raise RuntimeError(f"{path.name} is missing {required_entry}")
        if "LICENSE" not in names:
            raise RuntimeError(f"{path.name} is missing LICENSE")
        for name in names:
            pure = PurePosixPath(name)
            if pure.is_absolute() or ".." in pure.parts:
                raise RuntimeError(f"unsafe archive path in {path.name}: {name}")
            if any(part in SKIP_PARTS for part in pure.parts):
                raise RuntimeError(f"temporary directory in {path.name}: {name}")
            if pure.name.startswith("~$"):
                raise RuntimeError(f"Office lock file in {path.name}: {name}")


def main() -> int:
    errors, warnings = verify()
    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        print("release build stopped because distribution validation failed", file=sys.stderr)
        return 1
    for warning in warnings:
        print(f"warning: {warning}")

    version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True)

    skill_zip = DIST_DIR / f"{PLUGIN_NAME}-skill-{version}.zip"
    plugin_zip = DIST_DIR / f"{PLUGIN_NAME}-plugin-{version}.zip"
    build_zip(skill_zip, SKILL_DIR, f"{PLUGIN_NAME}/SKILL.md")
    build_zip(plugin_zip, PLUGIN_DIR, f"{PLUGIN_NAME}/.codex-plugin/plugin.json")

    artifacts = []
    for path, kind in ((skill_zip, "skill"), (plugin_zip, "plugin")):
        artifacts.append(
            {
                "file": path.name,
                "kind": kind,
                "sha256": sha256(path),
                "bytes": path.stat().st_size,
            }
        )

    manifest_path = DIST_DIR / "release-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "name": PLUGIN_NAME,
                "version": version,
                "artifacts": artifacts,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    checksum_paths = [skill_zip, plugin_zip, manifest_path]
    checksum_path = DIST_DIR / "SHA256SUMS.txt"
    checksum_path.write_text(
        "".join(f"{sha256(path)}  {path.name}\n" for path in checksum_paths),
        encoding="utf-8",
    )

    print(f"release build: PASS ({version})")
    for path in [*checksum_paths, checksum_path]:
        print(f"{path.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
