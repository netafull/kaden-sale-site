# 家電ポチ (ガジェット・家電セール情報サイト)

サイト名にAmazon商標を使うことはアソシエイト規約で禁止されているため、サイト名は「家電ポチ」。説明文中でAmazonに言及するのは問題ない。

セール中のガジェット・家電をAmazon Creators API から取得し、静的サイトとして自動公開するツールです。Cloud Schedulerから1時間ごとに起動され、GitHub Actionsで自動更新されます。

姉妹サイト「電書ポチ」(Kindle本セール情報サイト、kindle-sale-site)と全く同じ仕組みで動きます。認証・トークン取得・リトライ処理などの基盤コードは共通です。

2026年にAmazonが旧PA-API v5(AWS Signature V4認証)を廃止し、OAuth2認証のCreators APIに全面移行したため、本ツールもCreators API前提で実装しています。

## 仕組み

```
GitHub Actions (毎時実行)
  → scripts/fetch_deals.py   Creators APIから割引中のガジェット・家電を取得 → data/sales.json
  → scripts/generate_site.py HTML + RSS を生成 → docs/
  → GitHub Pages にデプロイ
```

外部ライブラリ不要(Python標準ライブラリのみ)。サーバー・維持費も不要です。

### kindle-sale-site (電書ポチ) との違い

- 検索方法: Kindleは`browseNodeId`(カテゴリID)で絞り込むが、家電ポチには適切なカテゴリIDが無いため`keywords`(スペース区切りのキーワード文字列)で検索する
- 関連性フィルタ: Kindleは`productGroup`が`"Ebook"`かで判定するが、家電ポチには使えないため、`config.json`の各ジャンルの`must_include_any`のいずれかがタイトルに含まれるかで判定する
- シリーズ重複排除(巻数を畳む処理)は書籍固有のロジックのため実装していない。ASINでの重複排除のみ
- セール企画の自動発見機能(「〇〇フェア」などの特集ページ)はv1では見送り。`data/sales.json`はジャンル別の単純な構造
- 著者の代わりに`byLineInfo.brand`(ブランド名)を表示する

## セットアップ

### 1. Creators APIの認証情報を用意する

**電書ポチ(kindle-sale-site)と同じCreators API認証情報を使い回せます**(Amazonアソシエイトのアカウント単位で発行される認証情報のため、ジャンルを問わず共通で使えます)。まだ用意していない場合は、[Amazonアソシエイト・セントラル](https://affiliate.amazon.co.jp/) → ツール → Creators API → アプリケーションを作成 → 認証情報を作成、で**認証情報ID(Credential ID)**と**シークレット(Credential Secret)**を取得します(アソシエイト登録済みで販売実績があることが条件)。

- シークレットは作成直後の一度しか表示されないので、その場で必ずコピーして控えてください。紛失した場合は既存の認証情報を無効化し、新規作成するしかありません
- 認証情報の「バージョン」が `3.3`(Far East: JP/IN/AU向け)であることを前提に実装しています
- **アソシエイトタグ**(例: `xxxx-22`)も控えておきます

### 2. GitHubリポジトリを作成してpush

```sh
cd kaden-sale-site
git init && git add -A && git commit -m "initial commit"
gh repo create kaden-sale-site --public --source=. --push
```

### 3. Secretsを設定

リポジトリの Settings → Secrets and variables → Actions で以下を登録:

| Name | 値 |
|---|---|
| `CREATORSAPI_CREDENTIAL_ID` | Creators APIの認証情報ID |
| `CREATORSAPI_CREDENTIAL_SECRET` | Creators APIのシークレット |
| `CREATORSAPI_PARTNER_TAG` | `natafull-22` |

```sh
gh secret set CREATORSAPI_PARTNER_TAG --body "natafull-22"
gh secret set CREATORSAPI_CREDENTIAL_ID --body "<認証情報ID>"
gh secret set CREATORSAPI_CREDENTIAL_SECRET --body "<シークレット>"
```

### 4. GitHub Pagesを有効化

Settings → Pages → Source を **GitHub Actions** に設定。

### 5. 動作確認

Actions タブ →「Update Kaden sale site」→ Run workflow で手動実行。成功すると `https://<ユーザー名>.github.io/kaden-sale-site/` で公開されます。以降は毎時7分・37分に自動更新されます。

## カスタマイズ (config.json)

- `site_title` / `site_tagline` / `site_description` / `site_url` — サイト情報。`site_url` はRSS・OGP・ウィジェットに使うので公開URLに書き換えてください
- `min_saving_percent` — 掲載する最低割引率(割引率とポイント還元率の合算値。デフォルト20%)
- `pages_per_genre` — ジャンル内キーワードごとの取得ページ数(1ページ=10件)。増やすとAPIリクエスト数も増えるので注意
- `genres` — ジャンルの配列。それぞれ以下を持つ:
  - `name` — 表示名
  - `keywords` — 検索キーワードの配列(文字列)。1ジャンルにつき複数指定すると、それぞれ検索してマージする。1キーワード内はスペース区切りでAND検索になる(例: `"MagSafe モバイルバッテリー"`)
  - `search_index` — Creators APIの`searchIndex`値(例: `Electronics`, `HomeAndKitchen`)。カテゴリに応じて選ぶ
  - `must_include_any` — タイトルにこの配列のいずれかの文字列が含まれる商品だけを掲載する関連性フィルタ(大文字小文字は区別しない)。1つも指定しないと絞り込みなしになるので注意
- `google_site_verification` / `ga_measurement_id` — 設定するとSearch Console確認タグ・Google Analyticsが出力される。未設定なら何も出力されない
- **`minSavingPercent`パラメータは使用禁止**: Creators APIのバグで、これを送ると検索結果が壊れます(件数激減・関連性の低い商品の混入・savings情報消失を電書ポチ側で実データ確認済み)。そのため割引率での絞り込みはAPIに頼らず、`scripts/fetch_deals.py`が取得後にクライアント側で行っています(`min_saving_percent`はこのクライアントフィルタの閾値)

## バリエーション自動探索 (config.json の `variation_discovery`)

構成(バリエーション)の多いApple製品がwatch_asinsの登録漏れで載らない問題への対策です。
検索結果とwatch_asinsを「種」に親ASIN(ファミリー)を覚え、毎時数ファミリーずつ
`getVariations` で全構成をスイープして、割引が出ている構成を拾います。
状態は `data/variants.json`(CIがコミット)に保存します。

- `enabled` — falseまたは未設定なら何もしない(サイトの出力・状態ファイルとも従来どおり)
- `dry_run` — trueの間はスイープと状態の更新だけを行い、掲載は変えない。「本番なら新たに載る構成」を
  `[バリエーション探索/ドライラン]` としてログに出す。本番有効化は `false` にする
- `genres` — 対象ジャンル名
- `sweep_min_interval_hours` — 同じファミリーを再スイープするまでの最短間隔(時間)。未スイープが最優先で、
  次に古い順。定常状態の巡回の速さはこれで決まる(既定6=約6時間で一巡)
- `sweep_families_per_run` — 1回の実行でスイープする最大件数(立ち上げ時・突発的な負荷の上限。既定20) /
  `max_requests_per_run` — 1回のgetVariationsリクエスト数の上限(Amazon APIの日次枠は電書ポチと共有)
- `hot_floor_ratio` — 割引+ポイントが掲載閾値のこの倍率以上の構成だけ毎時getItemsで追う(残りはスイープでのみ見る)
- `member_grace_days` — スイープで返らなくなった構成を保持する日数 / `exclude_any` — タイトルに含まれていたら
  探索由来の掲載から除く語(別商品とのセット等。除外したタイトルは毎回ログに出る)

テスト: `python3 -m unittest discover -s tests`(ネットワークには出ません)

## 状態ファイルのマージ設定(クローン後に1回)

`data/item_state.json`(商品の初検出日)はCIと手元の実行の両方が書き換えるため、
`git pull --rebase`のたびにコンフリクトします。放置するとコンフリクトマーカーが
混入したままコミットされる事故につながるため、専用のマージドライバを用意しています。

```sh
sh scripts/setup_merge_driver.sh
```

一度実行すれば、以降のコンフリクトは「first_seenは古い方、last_seenは新しい方」を
採る規則で自動解決されます(`scripts/merge_state.py`)。

## ブランド別・ジャンル別ページとセール履歴

繰り返しセールを行う主要ブランドには、固定URLのブランドページ
(`https://kaden.netaful.jp/brands/<slug>/`)を持ち、現在セール中の商品と
過去のセール履歴を載せます。ブランドの定義は `config.json` の `brand_pages`
(slug / name / match)。判定はジャンルの `known_brands` と同じく、商品の
`brand` 文字列への部分一致(大文字小文字は区別しない)で、最初に一致した
ブランドに帰属させます。現在の商品も履歴も無いブランドはページ自体を
作りません。生成は `scripts/generate_site.py` が行い、`sitemap.xml` にも
含めます。

ジャンルにも同じ形の固定URLページ
(`https://kaden.netaful.jp/genres/<slug>/`)を持ちます。定義は
`config.json` の `genre_pages`(slug / name)で、帰属は商品が検出された
ジャンル名の完全一致です。現在の商品も履歴も無いジャンルはページ自体を
作りません。トップページと各個別ページには、ジャンル別・ブランド別の
ピル型ナビを2段で出します(現在地はピルの色で示す)。トップページに
あったジャンルの絞り込みタブは、ジャンル別ページへの置き換えとして
廃止しました(全件は常時DOMに残り、カテゴリ単位の閲覧は個別ページが
担います)。

履歴は `data/item_state.json` の中に蓄積します。CI(ワークフローの
Persistステップ)がコミットするのは `item_state.json` と `variants.json`
だけで、新しい履歴ファイルを作っても毎時実行のたびに消えてしまうためです。

- 掲載中エントリには `brand` と `price`(最終観測価格)、`genre`
  (検出されたジャンル名。ジャンルページへの帰属用)も記録する
  (`merge_state.py` は first_seen / last_seen しか触らないため互換)
- 猶予期間(`STATE_GRACE_DAYS`)を超えたエントリは削除せず、`archived`
  の印を付けて保持し続ける
- archived な商品が再登場したら、旧ラウンドを `past`(上限
  `PAST_ROUNDS_MAX` 件)に畳んで新しいラウンドを始める。再登場時は
  従来どおり「新規」として通知される

テスト: `python3 -m unittest discover -s tests`(ブランドページは
`tests/test_brand_pages.py`、ジャンルページは
`tests/test_genre_pages.py`、履歴の蓄積は `tests/test_item_history.py`)

## ローカルでのテスト

キーをコマンドに直接打つとシェル履歴に残るため、`.env` ファイル(gitignore済み)を使います。

```sh
cp .env.example .env   # .env を開いて実際のキーを記入する(電書ポチと同じ値でよい)
set -a; source .env; set +a
python3 scripts/fetch_deals.py
python3 scripts/generate_site.py
open docs/index.html
```

## ブログ埋め込みウィジェット

外部ブログの記事末尾などに、以下のスニペットを貼り付けると、セール中の商品が自動更新で表示されます(`docs/widget.json` を定期的にfetchするだけなので、記事側の再編集は不要です)。

```html
<div id="kaden-widget"><a href="https://kaden.netaful.jp/">ガジェット・家電セール情報「家電ポチ」</a></div>
<script src="https://kaden.netaful.jp/widget.js" async></script>
```

- `id="kaden-widget"` の要素がJSの描画先です。JS読み込み前・失敗時は中のリンクがそのまま表示されるフォールバックになります
- 表示件数は `data-count` 属性(1〜5、省略時3)で変更できます

```html
<div id="kaden-widget" data-count="5">
  <a href="https://kaden.netaful.jp/">ガジェット・家電セール情報「家電ポチ」</a>
</div>
<script src="https://kaden.netaful.jp/widget.js" async></script>
```

動作確認用のテストページは `docs/widget-test.html`。公開物には含めない(workflow で公開前に削除し、ページ自体も noindex) (`python3 scripts/generate_site.py` 実行時に自動生成される。生成後に `open docs/widget-test.html` で確認可能)。

## 注意事項

- Creators APIには「30日間APIから売上が発生しないとアクセス停止」等、旧PA-API同様の利用条件が引き継がれています
- 生成ページには景表法・アソシエイト規約対応の注意書き(価格は取得時点のもの/アソシエイト開示/GA利用開示)を含めています
- セール「企画」単位(「〇〇セール」などの特集ページ)の一覧はv1では取得していません。必要であれば電書ポチ側の企画自動発見ロジックを移植する拡張が可能です
