# 編集可能PPTX再構築 for Codex

画像やスクリーンショットになったスライドを、見た目を保ちながらPowerPointで再編集できる形へ再構築するCodexスキルです。

文字、基本図形、矢印、線、表は可能な限りPowerPointの編集可能オブジェクトに戻します。写真、複雑なイラスト、質感などは、必要な部分だけを独立した画像として残します。

> 現在は `0.1.0-beta.1` です。元のPowerPointデータを復元するものではなく、完成画像から見えている構造を新しく作り直します。

## 主な特徴

- 日本語を含む画像から、編集可能な `.pptx` を再構築
- 全画面画像を貼るだけの出力を禁止
- 文字、図形、線、表と、複雑な画像素材を分離
- OCRだけに頼らず、元画像の直接確認を要求
- 元画像との視覚差分と、PPTX内部の編集可能性を別々に検証
- 見た目優先、標準、編集可能性優先の3モード
- 入力画像を外部OCRへ送る前に利用者の確認を要求

## 必要なもの

- スキルまたはプラグインに対応したCodexデスクトップアプリ、Codex CLI、またはIDE拡張
- Python 3とPillow、NumPy
- 日本語OCRを使う場合はTesseractの `jpn` と `eng` 言語データを推奨
- OpenCVは推奨ですが、なくても縮退動作します
- macOSではApple Vision OCRを追加の確認経路として利用できます
- 最終確認にはMicrosoft PowerPointを推奨します

Codexに同梱されている最新のPresentations機能と `@oai/artifact-tool` を使用してPPTXを生成します。

## 導入方法A：Codexプラグインとして入れる

この方法が最もおすすめです。ターミナルで次を実行します。

```bash
codex plugin marketplace add hayapin-tools/rebuild-editable-pptx --ref main
codex plugin add rebuild-editable-pptx@hayapin-public
```

インストール後、Codexで新しいタスクを開いてください。

Codexデスクトップアプリでは、マーケットプレイス追加後に「Plugins」を開き、「Hayapin Public」から「編集可能PPTX再構築」を選んでインストールすることもできます。

## 導入方法B：スキルだけをCodexに入れてもらう

Codexに次の文章を貼り付けます。

```text
$skill-installer を使って、次のGitHub URLにある
rebuild-editable-pptxスキルをインストールしてください。

https://github.com/hayapin-tools/rebuild-editable-pptx/tree/main/plugins/rebuild-editable-pptx/skills/rebuild-editable-pptx
```

導入後は新しいタスクを開いてください。

## 導入方法C：ZIPを手動で入れる

1. [最新版のReleases](https://github.com/hayapin-tools/rebuild-editable-pptx/releases/latest)を開きます。
2. `rebuild-editable-pptx-skill-<バージョン>.zip` をダウンロードします。
3. ZIPを解凍します。
4. `rebuild-editable-pptx` フォルダを `~/.codex/skills/` に入れます。
5. Codexで新しいタスクを開きます。

最終的に次の位置に `SKILL.md` があれば導入完了です。

```text
~/.codex/skills/rebuild-editable-pptx/SKILL.md
```

## 使い方

Codexにスライド画像を添付し、次のように入力します。

```text
$rebuild-editable-pptx
この画像の見た目を保ちながら、編集可能なPowerPointにしてください。
```

複数画像もまとめて指定できます。

```text
$rebuild-editable-pptx
添付した画像をファイル名順に並べ、1つの編集可能なPowerPointにしてください。
```

編集可能性を優先する場合は次のように指定します。

```text
$rebuild-editable-pptx
編集可能性優先モードで、図形や表をできる限り個別オブジェクトにしてください。
```

## 3つのモード

| モード | 向いている用途 |
| --- | --- |
| `balanced` | 見た目と編集可能性を両立した標準モード |
| `fidelity` | 複雑な部分を個別画像として残し、見た目を優先 |
| `editability` | 単純な図や表も細かく分解し、編集可能性を優先 |

指定がなければ `balanced` が選ばれます。

## できること・できないこと

できること：

- 読み取れる文字をPowerPointのテキストへ戻す
- カード、帯、矢印、線、円、簡単な表を編集可能にする
- 写真や複雑なアイコンを独立した画像素材として配置する
- 元画像との差分と編集可能性をQAレポートで確認する

できないこと：

- 元データに存在した非表示要素やアニメーションを復元する
- 読めない文字や隠れたグラフ数値を正確に推測する
- 元画像と完全に同一のフォントやオブジェクト構造を保証する
- すべての写真や複雑なイラストをベクター図形へ変換する

## 更新と削除

マーケットプレイスを更新する場合：

```bash
codex plugin marketplace upgrade hayapin-public
codex plugin add rebuild-editable-pptx@hayapin-public
```

更新後、Codexで新しいタスクを開いてください。マーケットプレイスの更新だけでは、導入済みプラグイン本体は更新されません。

プラグインを削除する場合：

```bash
codex plugin remove rebuild-editable-pptx@hayapin-public
```

このリポジトリのマーケットプレイス登録も完全に削除する場合：

```bash
codex plugin marketplace remove hayapin-public
```

単体スキルを手動で削除する場合は、`~/.codex/skills/rebuild-editable-pptx/` を削除してください。

## 安全性とプライバシー

このリポジトリ自体はサーバー、利用状況の送信、アクセス解析を持ちません。入力ファイルは利用者のCodex環境とOpenAIアカウントの設定に従って処理されます。詳しくは[プライバシー方針](PRIVACY.md)をご確認ください。

機密資料や個人情報を含む画像を扱う場合は、所属組織の規則とOpenAIのデータ取り扱い設定を確認してください。

公開者が個人の氏名、メール、Macのユーザー名をGitHubへ残さないための確認項目は、[公開時のプライバシーチェック](docs/publishing-privacy-checklist.md)にまとめています。

## 開発・検証

```bash
python3 -m unittest discover \
  -s plugins/rebuild-editable-pptx/skills/rebuild-editable-pptx/tests \
  -p 'test_*.py' -v

python3 tools/verify_distribution.py
python3 tools/build_release.py
python3 tools/verify_release.py
```

詳しくは[CONTRIBUTING.md](CONTRIBUTING.md)をご確認ください。

## サポート

- 不具合や要望：[GitHub Issues](https://github.com/hayapin-tools/rebuild-editable-pptx/issues)
- セキュリティ上の問題：[SECURITY.md](SECURITY.md)
- 一般的な使い方：[SUPPORT.md](SUPPORT.md)

## ライセンス

[MIT License](LICENSE)で公開します。商用利用、改変、再配布が可能ですが、著作権表示とライセンス文を残してください。
