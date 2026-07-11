# 2026-07-11 rebuild-editable-pptx

## やった

- `rebuild-editable-pptx` スキルを初期化し、画像解析、アセット抽出、manifest検証、artifact-tool PPTX生成、視覚差分、OOXML編集可能性QAを実装。
- Tesseract/OpenCVの画像処理と、macOS Apple Vision OCRの任意経路を追加。
- サンプルmanifestから1280×720のPPTXを生成し、文字・図形・コネクタ・表・画像を個別要素として確認。

## 決めた

- 最終生成は `@oai/artifact-tool` 固定。全画面画像、Unicodeアイコン代用、manifest ID欠落、unexpected_textをハード失敗にする。
- `balanced`、`fidelity`、`editability` の3モードと、視覚/編集可能性の別ゲートを採用。

## つまずき

- Apple Visionは通常のCodexサンドボックス内ではCVPixelBuffer作成が拒否されるため、許可付き実機実行へ縮退。許可付きでは日本語「看護 PowerPoint 123」を信頼度1.0で認識。
- LibreOfficeは前向き検証時にAbort trapとなったが、artifact-toolのPNGレンダー、OOXML、overflow検査は合格。

## 確認

- Python unittest 24件は合格（Apple Visionのサンドボックス依存テスト1件はskip）。
- サンプルの視覚比較はweighted score 1.0、OCR一致率1.0、編集可能面積1.0、overflowなし。
- 前向き検証で別エージェントの✓文字代用を `unexpected_text` として検出し、ad-hoc生成・ID欠落・glyph代用を最終ゲートへ追加。修正版の追加検証は一時停止したが、生成物は残していない。

## GitHub配布版

### やった

- リポジトリ内マーケットプレイス `hayapin-public`、skills-onlyプラグイン、単体スキルの二重配布構成へ整理。
- README、MIT License、CHANGELOG、プライバシー、利用条件、サポート、セキュリティ、YouTube概要欄テンプレートを追加。
- 通常CIと、`v<version>` タグからZIP・SHA-256をGitHub Releaseへ添付するworkflowを追加。
- 決定的なスキルZIP／プラグインZIP生成と、公開前の個人情報・秘密情報・バージョン・必須ファイル検査を追加。

### プライバシー対応

- Git作者情報をリポジトリ限定で `Hayapin <hayapin-tools@users.noreply.github.com>` に設定。
- 画像解析、アセット抽出、視覚比較、PPTX検査、Apple Vision OCRのJSONは絶対パスではなくbasenameのみを出力。
- 公開共有用に `sanitize_report.py` を追加し、パス、メール、一般的な秘密情報形式を伏字にする。元レポートは上書きしない。
- Release入力でsymlink、未承認バイナリ、Office一時ファイル、1MB超の未審査ファイルを拒否。symlink経由のリポジトリ外ファイル混入を回帰テスト化。
- 中間ファイルの内容、保存場所、保持、削除、公開Issueへ貼る前の確認をPRIVACY、SUPPORT、Issueテンプレートへ明記。

### 確認

- スキルテスト26件合格、Apple Vision実行テスト1件はサンドボックス制限でskip。配布・symlinkテスト3件合格。
- 公式 `quick_validate.py` と `validate_plugin.py` は合格。Swift helperはfrontend parse合格。
- 一時 `CODEX_HOME` でローカルmarketplace追加、プラグイン導入、一覧表示に成功。
- 2回生成したスキルZIP、プラグインZIP、release manifestのSHA-256が一致。

### 次

- 公開専用GitHubアカウント `hayapin-tools` を作成・ログインしてから、クリーンな初回コミットを公開し、`v0.1.0-beta.1` タグでReleaseを作成する。
- 個人アカウントからpushやRelease操作を行うと操作名が見える場合があるため、公開専用アカウント以外からは公開しない。
