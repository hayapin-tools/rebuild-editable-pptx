#!/usr/bin/env python3
"""Compile and run the bundled Apple Vision OCR helper on macOS.

The wrapper tries the active SDK first, then installed versioned SDKs. This is
useful when Command Line Tools were updated out of step with the active SDK.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--languages", default="ja-JP,en-US")
    parser.add_argument("--custom-words", default="")
    parser.add_argument("--fast", action="store_true")
    return parser.parse_args()


def sdk_candidates() -> list[Path | None]:
    candidates: list[Path | None] = [None]
    sdk_root = Path("/Library/Developer/CommandLineTools/SDKs")
    if sdk_root.is_dir():
        versioned = sorted(
            (
                path
                for path in sdk_root.glob("MacOSX*.sdk")
                if not path.is_symlink() and path.name != "MacOSX.sdk"
            ),
            key=lambda path: path.name,
            reverse=True,
        )
        candidates.extend(versioned)
    return candidates


def cache_key(script: Path, sdk: Path | None) -> str:
    digest = hashlib.sha256()
    digest.update(script.read_bytes())
    digest.update(str(sdk or "active").encode())
    digest.update(platform.machine().encode())
    return digest.hexdigest()[:16]


def compile_helper(script: Path) -> Path:
    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise RuntimeError("swiftc is not installed")

    cache_root = Path(tempfile.gettempdir()) / "rebuild-editable-pptx-vision"
    module_cache = cache_root / "module-cache"
    cache_root.mkdir(parents=True, exist_ok=True)
    module_cache.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []

    architecture = platform.machine()
    target = f"{architecture}-apple-macosx13.0"

    for sdk in sdk_candidates():
        binary = cache_root / f"ocr-apple-vision-{cache_key(script, sdk)}"
        if binary.exists() and os.access(binary, os.X_OK):
            return binary

        command = [swiftc]
        if sdk is not None:
            command.extend(["-sdk", str(sdk), "-target", target])
        command.extend(["-O", str(script), "-o", str(binary)])
        environment = os.environ.copy()
        environment["CLANG_MODULE_CACHE_PATH"] = str(module_cache)
        result = subprocess.run(
            command,
            text=True,
            capture_output=True,
            env=environment,
            check=False,
        )
        if result.returncode == 0:
            binary.chmod(0o755)
            return binary
        summary = result.stderr.strip().splitlines()
        failures.append(f"{sdk or 'active SDK'}: {summary[-1] if summary else 'compile failed'}")

    raise RuntimeError("Apple Vision helper could not compile; " + " | ".join(failures))


def main() -> int:
    if sys.platform != "darwin":
        print("Apple Vision OCR is available only on macOS", file=sys.stderr)
        return 2

    args = parse_args()
    script = Path(__file__).with_name("ocr_apple_vision.swift")
    if not args.input.is_file():
        print(f"Input image not found: {args.input.name}", file=sys.stderr)
        return 2

    try:
        binary = compile_helper(script)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1

    command = [
        str(binary),
        "--input",
        str(args.input.resolve()),
        "--languages",
        args.languages,
    ]
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        command.extend(["--output", str(args.output.resolve())])
    if args.custom_words:
        command.extend(["--custom-words", args.custom_words])
    if args.fast:
        command.append("--fast")
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
