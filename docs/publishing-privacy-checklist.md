# 公開時のプライバシーチェック

このリポジトリは「Hayapin」名義で公開し、個人の氏名、メールアドレス、Macのユーザー名、ローカルファイルを配布物へ入れない前提です。

## GitHubアカウント

- 匿名性を優先する場合は、公開専用の `hayapin-tools` ブランド用GitHubアカウントを作り、そのアカウントからpush、Release作成、Issue対応を行う
- Organizationだけを作っても、個人アカウントでReleaseやIssueを操作すると、その操作名が表示される場合があるため注意する
- 必要ならブランド用アカウントが所有するOrganizationを追加する
- GitHubプロフィールのPublic emailを空欄にする
- Organizationのメンバー表示を非公開にする
- プロフィール画像や説明文へ個人情報を書かない
- GitHubのアカウント復旧用メールや請求情報は公開プロフィールに表示されないことを確認する

GitHubでは、リポジトリ所有者のOrganization名、リポジトリ名、公開したコミット作者名は閲覧者に表示されます。このリポジトリでは公開名を `Hayapin` に統一します。

## コミット情報

このリポジトリだけに、公開用の作者情報を設定します。

```bash
git config --local user.name Hayapin
git config --local user.email hayapin-tools@users.noreply.github.com
```

公開前に確認します。

```bash
git log --format='%h %an <%ae>'
```

個人の氏名や実メールアドレスが1件でも表示された場合は、その履歴を公開しないでください。

## ファイル

次のファイルや情報は公開しません。

- 元のスライド画像
- 生成したPPTXとQAレポート
- Officeの `~$` から始まる一時ファイル
- `.env`、APIキー、アクセストークン
- `/Users/<user>/` のプレースホルダーではない実ユーザー名付きパス
- 患者情報、顧客情報、社外秘情報

公開前に次を実行します。

```bash
python3 tools/verify_distribution.py
git status --short
git diff --check
```

`tools/verify_distribution.py` は、公開用ファイル内の実ユーザー名付きホームパス、一般的な秘密情報形式、実メールアドレス、Office一時ファイルを検出した場合に失敗します。

## GitHubリポジトリ設定

- Private vulnerability reportingを有効にする
- Secret scanningを利用できる場合は有効にする
- 不要なActionsの書き込み権限を与えない
- Releaseへは `dist/` の4ファイルだけを添付する
- GitHub Issueへ機密画像を投稿しないようREADMEとSUPPORTへ明記する

## 公開直前の最終確認

1. 別のブラウザまたはログアウト状態でOrganizationプロフィールを見る
2. リポジトリのコミット作者、README、Releasesを確認する
3. ZIPを展開して、個人情報や元画像がないことを確認する
4. 公開リンクから第三者と同じ手順でインストールする
