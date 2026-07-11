# YouTube概要欄テンプレート

動画公開時は、冒頭3行へ入手先と対象製品を置きます。YouTubeで折りたたまれてもリンクが見える構成です。

```text
▼画像を編集可能なPowerPointにするCodexスキル
導入方法・最新版はこちら
https://github.com/hayapin-tools/rebuild-editable-pptx

この動画では、PNG・JPEG・スクリーンショットになったスライドを、
文字や図形をPowerPoint上で再編集できる状態へ作り直す方法を紹介しています。

【最も簡単な導入方法】
Codexのターミナルで次の2行を実行してください。

codex plugin marketplace add hayapin-tools/rebuild-editable-pptx --ref main
codex plugin add rebuild-editable-pptx@hayapin-public

導入後、Codexで新しいタスクを開きます。

【使い方】
1. Codexにスライド画像を添付
2. 次の文章を入力

$rebuild-editable-pptx
この画像の見た目を保ちながら、編集可能なPowerPointにしてください。

【ZIPで入れたい方】
最新版ダウンロード
https://github.com/hayapin-tools/rebuild-editable-pptx/releases/latest

【注意事項】
・現在はベータ版です
・元のPowerPointデータそのものを復元するものではありません
・複雑な写真やイラストは、一部が画像として残る場合があります
・OCRやレイアウトは必ず元画像と照合してください
・機密資料を扱う場合は、所属組織とOpenAIのデータ管理設定をご確認ください

ソースコード・更新履歴
https://github.com/hayapin-tools/rebuild-editable-pptx

ライセンス：MIT License
```

## 動画内で伝える短い説明

次の表現を推奨します。

> 画像をそのまま貼るのではなく、文字や基本図形を可能な範囲でPowerPointの編集可能な部品として作り直します。写真や複雑なイラストは、見た目を壊さないよう必要な部分だけ画像として残します。

「元画像と完全に同じ」「すべて100%編集可能」とは表現しないでください。
