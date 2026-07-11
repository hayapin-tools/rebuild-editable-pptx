# Rebuild Editable PPTX GitHub Distribution Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 既存の `rebuild-editable-pptx` を、GitHubから単体スキルとCodexプラグインの両方で安全に導入できる公開用リポジトリへ仕上げる。

**Architecture:** リポジトリをCodexマーケットプレイスのルートとし、`plugins/rebuild-editable-pptx/` にプラグイン本体、その配下の `skills/rebuild-editable-pptx/` に既存スキルを1コピーだけ置く。公開ドキュメント、検証ツール、決定的なZIP生成、GitHub Actionsをリポジトリのルートに置き、同じソースからスキル版とプラグイン版を作る。

**Tech Stack:** Codex skills and plugins, JSON/YAML, Python 3 standard library, GitHub Actions, ZIP/SHA-256

---

### Task 1: Scaffold the repository marketplace and plugin

**Files:**
- Create: `.agents/plugins/marketplace.json`
- Create: `plugins/rebuild-editable-pptx/.codex-plugin/plugin.json`
- Move: `rebuild-editable-pptx/` to `plugins/rebuild-editable-pptx/skills/rebuild-editable-pptx/`

**Step 1:** Run the official `plugin-creator` scaffold with a repo-local marketplace.

**Step 2:** Move the existing skill into the plugin's `skills/` directory without changing its runtime behavior.

**Step 3:** Fill the plugin manifest with version `0.1.0-beta.1`, publisher metadata, Japanese UI copy, starter prompts, and local documentation links that can later be replaced with the final GitHub URL.

### Task 2: Add public documentation and policy files

**Files:**
- Create: `README.md`
- Create: `LICENSE`
- Create: `CHANGELOG.md`
- Create: `SECURITY.md`
- Create: `SUPPORT.md`
- Create: `PRIVACY.md`
- Create: `TERMS.md`
- Create: `CONTRIBUTING.md`
- Create: `docs/youtube-description-template.md`

**Step 1:** Explain one-command plugin installation, Codex prompt installation, manual installation, invocation, requirements, and removal.

**Step 2:** State the local-processing default, external OCR consent rule, beta limitations, and non-guarantee of pixel-perfect reconstruction.

**Step 3:** Add a copy-ready Japanese YouTube description with a stable landing-page placeholder and GitHub links.

### Task 3: Add deterministic release and verification tooling

**Files:**
- Create: `tools/verify_distribution.py`
- Create: `tools/build_release.py`
- Create: `.github/workflows/validate.yml`
- Create: `.gitignore`
- Create: `VERSION`

**Step 1:** Verify plugin/marketplace names and paths, semantic version consistency, skill metadata, required documentation, and absence of local absolute paths or forbidden artifacts.

**Step 2:** Build deterministic standalone-skill and complete-plugin ZIP files plus `SHA256SUMS.txt` under `dist/`.

**Step 3:** Run unit tests, skill validation, plugin validation, distribution validation, and release generation in CI.

### Task 4: Validate the finished distribution

**Files:**
- Test: `plugins/rebuild-editable-pptx/skills/rebuild-editable-pptx/tests/`
- Test: `dist/`

**Step 1:** Run all existing Python unit tests.

**Step 2:** Run `quick_validate.py` for the bundled skill and `validate_plugin.py` for the plugin.

**Step 3:** Build the ZIP files, extract them to a clean temporary directory, and verify their expected roots and required files.

**Step 4:** Search tracked distribution files for personal absolute paths, secrets, Office lock files, generated PPTX files, and local outputs.

### Task 5: Record the result

**Files:**
- Update: `docs/worklog/2026-07-11-rebuild-editable-pptx.md`
- Update: `Hayapin_Company_OS/00_Inbox/2026-07-11.md` when write permission is available

**Step 1:** Record the repository layout, verification commands, release artifact names, known limitations, and the remaining external publication action.

**Step 2:** Keep GitHub repository creation and push separate because they change public external state.
