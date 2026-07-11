# Rebuild Editable PPTX Design

## Goal

スライド画像を、見えている文字・図形・線・表をできる限り個別編集できる PowerPoint に再構築する Codex スキルを作る。写真や複雑な質感だけを個別画像として保持し、全画面画像を貼るだけの出力は禁止する。

## Success definition

- 読み取れる日本語と英数字をネイティブテキストとして保持する。
- カード、罫線、矢印、基本図形、表を PowerPoint の編集可能オブジェクトとして保持する。
- 写真、端末画面、複雑なアイコンは独立した透過画像として保持する。
- 元画像と再レンダリング画像を数値と差分画像で比較する。
- PPTX 内部の OOXML を検査し、編集可能性を見た目とは別に確認する。
- 認識できない箇所を推測で埋めず、QA レポートへ残す。

## Architecture

処理を「認識」「中間表現」「生成」「検証」に分ける。認識結果を直接 PPTX コードへ埋め込まず、座標・種類・スタイル・信頼度・根拠を持つ `manifest.json` に保存する。生成器は manifest だけを入力として `@oai/artifact-tool` で PPTX を組み立てる。生成後は元画像との視覚差分と PPTX 内部構造の両方を検査し、誤差の大きいオブジェクトだけを修正する。

```text
source image
  -> OCR and geometry evidence
  -> manifest.json
  -> extracted raster assets
  -> editable PPTX
  -> render + visual diff
  -> OOXML editability audit
  -> targeted manifest correction
```

## Components

1. `analyze_source.py`
   - 画像寸法、色、OCR、矩形・線・円候補を JSON 化する。
   - Tesseract と OpenCV がない環境では機能を段階的に縮退する。
2. `extract_asset.py`
   - 複雑なアイコンや写真を指定領域から切り出す。
   - 単色背景を透過し、境界の欠けと余白を検査する。
3. `validate_manifest.py`
   - 座標、ID、z-order、型、参照先、表構造を検査する。
4. `render_manifest.mjs`
   - manifest を `@oai/artifact-tool` のネイティブテキスト、図形、線、画像、表へ変換する。
5. `compare_render.py`
   - 元画像と再レンダリング画像を同寸へ揃え、SSIM、エッジ一致、色差、差分領域を出す。
6. `validate_pptx.py`
   - OOXML の `p:sp`、`p:cxnSp`、`p:pic`、`p:graphicFrame`、`a:t` を検査する。
   - 全画面画像貼り逃げ、欠落文字、要素数不一致を検出する。

## Modes

- `balanced`: 標準。見た目と編集可能性を両立する。
- `fidelity`: 複雑部品を個別画像として残し、視覚一致を優先する。
- `editability`: 単純なアイコンやグラフも図形へ分解し、編集可能面積を優先する。

## Quality gates

- 高信頼 OCR 文字列一致率: 100%
- 写真を除く編集可能面積: 95% 以上
- balanced の重み付き視覚一致: 0.95 以上
- fidelity の重み付き視覚一致: 0.97 以上
- 意図しない重なり・キャンバス外要素: 0 件
- 高信頼要素の欠落: 0 件
- 修正ループ: 最大 4 回。未達時は QA レポート付きで停止する。

## Error handling

- OCR が低信頼なら文字を創作せず `needs_review` にする。
- 透過切り抜きで欠損が出たら、不透明な個別クロップへ戻す。
- ネイティブ図形化で見た目が崩れる場合は SVG、次に個別 PNG へ段階的に戻す。
- 表構造が曖昧ならセル単位の図形とテキストへ落とし、全表画像にはしない。
- 全画面画像は比較用の参照にだけ使い、最終編集スライドには置かない。

## Validation strategy

既知の manifest から作る合成スライドを一度 PNG 化し、その PNG を入力として再構築する。これにより元の文字、図形、線、表、画像の正解を保持したまま、視覚一致と OOXML 編集可能性を検査できる。別エージェントには期待値を教えず、画像とスキルだけを渡して前向き検証する。
