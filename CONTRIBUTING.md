# Contributing

不具合報告、改善提案、テスト画像を使わない再現ケース、ドキュメント修正を歓迎します。

## 開発環境

Python 3へ次のパッケージを用意します。

```bash
python3 -m pip install pillow numpy opencv-python-headless
```

Tesseract OCRを検証する場合は、OSに合った方法でTesseractと `jpn`、`eng` の言語データを追加してください。

## 検証

```bash
python3 -m unittest discover \
  -s plugins/rebuild-editable-pptx/skills/rebuild-editable-pptx/tests \
  -p 'test_*.py' -v

python3 tools/verify_distribution.py
python3 tools/build_release.py
python3 tools/verify_release.py
```

Codexのシステムスキルが利用できるローカル環境では、追加で次を実行します。

```bash
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  plugins/rebuild-editable-pptx/skills/rebuild-editable-pptx

python3 ~/.codex/skills/.system/plugin-creator/scripts/validate_plugin.py \
  plugins/rebuild-editable-pptx
```

## Pull Request

- 1つのPull Requestでは、目的を1つに絞ってください。
- 入力画像や生成PPTXに個人情報、機密情報、著作権上公開できない素材を含めないでください。
- スキルの挙動を変更した場合は、関連するテストとCHANGELOGを更新してください。
- 視覚品質の改善は、評価条件、元の問題、改善後の指標を説明してください。
- `SKILL.md` は簡潔に保ち、詳細は `references/` へ分けてください。

## バージョン更新

`VERSION`、プラグインの `plugin.json`、`CHANGELOG.md` のバージョンを一致させます。`tools/verify_distribution.py` が不一致を検出します。
