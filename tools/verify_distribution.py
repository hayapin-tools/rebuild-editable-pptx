#!/usr/bin/env python3
"""Validate the public GitHub distribution without external dependencies."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterable


REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_NAME = "rebuild-editable-pptx"
MARKETPLACE_NAME = "hayapin-public"
PLUGIN_DIR = REPO_ROOT / "plugins" / PLUGIN_NAME
SKILL_DIR = PLUGIN_DIR / "skills" / PLUGIN_NAME
PLUGIN_MANIFEST = PLUGIN_DIR / ".codex-plugin" / "plugin.json"
MARKETPLACE_MANIFEST = REPO_ROOT / ".agents" / "plugins" / "marketplace.json"

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\."
    r"(0|[1-9]\d*)\."
    r"(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
REAL_MAC_HOME_RE = re.compile("/" + r"Users/(?!<user>/|USER/|username/)[^/\s\"']+")
REAL_WINDOWS_HOME_RE = re.compile(
    r"[A-Za-z]:\\Users\\(?!<user>\\|USER\\|username\\)[^\\\s\"']+"
)
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])")
SECRET_PATTERNS = {
    "OpenAI-style API key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    "GitHub classic token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    "GitHub fine-grained token": re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
}
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".py",
    ".mjs",
    ".js",
    ".swift",
    ".toml",
}
ALLOWED_PLUGIN_SUFFIXES = {
    ".json",
    ".md",
    ".mjs",
    ".py",
    ".swift",
    ".yaml",
    ".yml",
}
IGNORED_GENERATED_PARTS = {"__pycache__", "output", ".pytest_cache"}
MAX_PLUGIN_FILE_BYTES = 1_000_000

REQUIRED_ROOT_FILES = [
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "PRIVACY.md",
    "TERMS.md",
    "SECURITY.md",
    "SUPPORT.md",
    "CONTRIBUTING.md",
    "VERSION",
    ".gitignore",
    ".github/workflows/validate.yml",
    ".github/workflows/release.yml",
    "tools/build_release.py",
    "tools/verify_distribution.py",
    "tools/verify_release.py",
]
REQUIRED_SKILL_FILES = [
    "SKILL.md",
    "agents/openai.yaml",
    "references/manifest-schema.md",
    "references/quality-gates.md",
    "references/workflow.md",
    "scripts/analyze_source.py",
    "scripts/compare_render.py",
    "scripts/extract_asset.py",
    "scripts/ocr_apple_vision.swift",
    "scripts/render_manifest.mjs",
    "scripts/run_apple_vision_ocr.py",
    "scripts/sanitize_report.py",
    "scripts/validate_manifest.py",
    "scripts/validate_pptx.py",
]


def load_json(path: Path, errors: list[str]) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"missing JSON file: {path.relative_to(REPO_ROOT)}")
        return {}
    except json.JSONDecodeError as exc:
        errors.append(f"invalid JSON in {path.relative_to(REPO_ROOT)}: {exc}")
        return {}
    if not isinstance(payload, dict):
        errors.append(f"JSON root must be an object: {path.relative_to(REPO_ROOT)}")
        return {}
    return payload


def parse_frontmatter(path: Path, errors: list[str]) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        errors.append(f"missing skill file: {path.relative_to(REPO_ROOT)}")
        return {}
    match = FRONTMATTER_RE.match(text)
    if not match:
        errors.append("SKILL.md must start with YAML frontmatter")
        return {}
    values: dict[str, str] = {}
    keys: list[str] = []
    for raw_line in match.group(1).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            errors.append(f"unsupported SKILL.md frontmatter line: {raw_line}")
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        keys.append(key)
        values[key] = value
    unexpected = sorted(set(keys) - {"name", "description"})
    if unexpected:
        errors.append(f"SKILL.md frontmatter has unsupported keys: {unexpected}")
    return values


def iter_public_files() -> Iterable[Path]:
    roots = [
        REPO_ROOT / ".agents",
        REPO_ROOT / ".github",
        REPO_ROOT / "docs",
        REPO_ROOT / "plugins",
        REPO_ROOT / "tools",
    ]
    for name in REQUIRED_ROOT_FILES:
        path = REPO_ROOT / name
        if path.is_file():
            yield path
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if any(part in {*IGNORED_GENERATED_PARTS, "dist"} for part in path.parts):
                continue
            yield path


def is_allowed_plugin_file(path: Path) -> bool:
    """Return whether a regular plugin file is explicitly safe to package."""

    if any(part in IGNORED_GENERATED_PARTS for part in path.parts):
        return False
    if path.name.startswith("~$") or path.name == ".DS_Store":
        return False
    return path.suffix.lower() in ALLOWED_PLUGIN_SUFFIXES


def validate_plugin_tree(errors: list[str]) -> None:
    if not PLUGIN_DIR.is_dir():
        errors.append("plugin directory is missing")
        return
    for path in sorted(PLUGIN_DIR.rglob("*")):
        relative = path.relative_to(REPO_ROOT)
        if path.is_symlink():
            errors.append(f"symbolic links are forbidden in the public plugin: {relative}")
            continue
        if not path.is_file() or any(part in IGNORED_GENERATED_PARTS for part in path.parts):
            continue
        if not is_allowed_plugin_file(path):
            errors.append(f"unexpected or binary plugin file is not allowlisted: {relative}")
            continue
        if path.stat().st_size > MAX_PLUGIN_FILE_BYTES:
            errors.append(
                f"plugin file exceeds {MAX_PLUGIN_FILE_BYTES} bytes and requires explicit review: {relative}"
            )


def validate_public_content(errors: list[str], warnings: list[str]) -> None:
    seen: set[Path] = set()
    for path in iter_public_files():
        relative = path.relative_to(REPO_ROOT)
        if path.is_symlink():
            errors.append(f"symbolic links are forbidden in public files: {relative}")
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if path.name.startswith("~$"):
            errors.append(f"Office lock file must not be distributed: {relative}")
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {
            "LICENSE",
            "VERSION",
            ".gitignore",
        }:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            if PLUGIN_DIR in path.parents:
                errors.append(f"plugin text file is not valid UTF-8: {relative}")
            else:
                warnings.append(f"skipped non-UTF-8 file during privacy scan: {relative}")
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            if REAL_MAC_HOME_RE.search(line):
                errors.append(f"personal macOS path in {relative}:{line_number}")
            if REAL_WINDOWS_HOME_RE.search(line):
                errors.append(f"personal Windows path in {relative}:{line_number}")
            for label, pattern in SECRET_PATTERNS.items():
                if pattern.search(line):
                    errors.append(f"{label} pattern in {relative}:{line_number}")
            for email in EMAIL_RE.findall(line):
                if not email.endswith("@users.noreply.github.com"):
                    errors.append(f"email address in public file {relative}:{line_number}")


def verify() -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    for name in REQUIRED_ROOT_FILES:
        if not (REPO_ROOT / name).is_file():
            errors.append(f"missing required root file: {name}")
    for name in REQUIRED_SKILL_FILES:
        if not (SKILL_DIR / name).is_file():
            errors.append(f"missing required skill file: {name}")

    try:
        version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        version = ""
    if not SEMVER_RE.fullmatch(version):
        errors.append(f"VERSION is not strict semantic versioning: {version!r}")

    readme_path = REPO_ROOT / "README.md"
    if readme_path.is_file():
        readme = readme_path.read_text(encoding="utf-8")
        match = re.search(r"現在は\s+`([^`]+)`", readme)
        if not match or match.group(1) != version:
            errors.append("README beta status version must match VERSION")
    changelog_path = REPO_ROOT / "CHANGELOG.md"
    if changelog_path.is_file():
        changelog = changelog_path.read_text(encoding="utf-8")
        match = re.search(r"^## \[([^]]+)]", changelog, re.MULTILINE)
        if not match or match.group(1) != version:
            errors.append("latest CHANGELOG version must match VERSION")

    plugin = load_json(PLUGIN_MANIFEST, errors)
    if plugin:
        if plugin.get("name") != PLUGIN_NAME:
            errors.append("plugin name must match its folder")
        if plugin.get("version") != version:
            errors.append("plugin version must match VERSION")
        if plugin.get("skills") != "./skills/":
            errors.append("plugin skills path must be ./skills/")
        author = plugin.get("author")
        if not isinstance(author, dict) or author.get("name") != "Hayapin":
            errors.append("plugin author.name must be Hayapin")
        interface = plugin.get("interface")
        if not isinstance(interface, dict):
            errors.append("plugin interface must be an object")
        else:
            for key in (
                "displayName",
                "shortDescription",
                "longDescription",
                "developerName",
                "category",
                "defaultPrompt",
            ):
                if not interface.get(key):
                    errors.append(f"plugin interface.{key} is required")
            prompts = interface.get("defaultPrompt", [])
            if not isinstance(prompts, list) or not 1 <= len(prompts) <= 3:
                errors.append("plugin defaultPrompt must contain 1 to 3 prompts")
            elif any(not isinstance(item, str) or len(item) > 128 for item in prompts):
                errors.append("every plugin defaultPrompt must be a string of 128 characters or fewer")
            for key in ("websiteURL", "privacyPolicyURL", "termsOfServiceURL"):
                value = interface.get(key)
                if value is not None and (
                    not isinstance(value, str) or not value.startswith("https://")
                ):
                    errors.append(f"plugin interface.{key} must be an https URL")

    marketplace = load_json(MARKETPLACE_MANIFEST, errors)
    if marketplace:
        if marketplace.get("name") != MARKETPLACE_NAME:
            errors.append(f"marketplace name must be {MARKETPLACE_NAME}")
        entries = marketplace.get("plugins")
        if not isinstance(entries, list):
            errors.append("marketplace plugins must be an array")
        else:
            matching = [item for item in entries if isinstance(item, dict) and item.get("name") == PLUGIN_NAME]
            if len(matching) != 1:
                errors.append("marketplace must contain exactly one rebuild-editable-pptx entry")
            else:
                entry = matching[0]
                source = entry.get("source")
                if source != {"source": "local", "path": "./plugins/rebuild-editable-pptx"}:
                    errors.append("marketplace source must point to ./plugins/rebuild-editable-pptx")
                policy = entry.get("policy")
                if policy != {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}:
                    errors.append("marketplace policy must be AVAILABLE and ON_INSTALL")
                if entry.get("category") != "Productivity":
                    errors.append("marketplace category must be Productivity")

    frontmatter = parse_frontmatter(SKILL_DIR / "SKILL.md", errors)
    if frontmatter:
        if frontmatter.get("name") != PLUGIN_NAME:
            errors.append("skill name must match its folder")
        if not frontmatter.get("description"):
            errors.append("skill description is required")

    openai_yaml = SKILL_DIR / "agents" / "openai.yaml"
    if openai_yaml.is_file():
        content = openai_yaml.read_text(encoding="utf-8")
        for token in ("display_name:", "short_description:", "default_prompt:"):
            if token not in content:
                errors.append(f"agents/openai.yaml is missing {token}")
        if f"${PLUGIN_NAME}" not in content:
            errors.append("agents/openai.yaml default_prompt must explicitly mention the skill")

    validate_plugin_tree(errors)
    validate_public_content(errors, warnings)
    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args()

    errors, warnings = verify()
    payload = {"passed": not errors, "errors": errors, "warnings": warnings}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if not errors else "FAIL"
        print(f"distribution validation: {status}")
        for warning in warnings:
            print(f"warning: {warning}")
        for error in errors:
            print(f"error: {error}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
