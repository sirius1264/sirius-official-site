# Sirius Official Site

静的なアーティストサイト。`index.html`(トップ) / `music.html`(全曲一覧) / `music/*.html`(曲ごとのページ) /
`css/style.css` / `js/main.js` のみで動作します。

## サイト構成

- `index.html`: トップページ。Hero(SNS/配信サービスのフォロー導線つき) → New Single → Music(最新曲ティーザー) → Goods → Profile+Contact
- `music.html`: 全曲一覧ページ
- `music/<ハッシュ>.html`: 曲ごとのランディングページ。ジャケット・Apple Music/Spotify/YouTube Music/LINE MUSIC/Amazon Musicへの
  直リンク・「その他の配信サービスはこちら」(TuneCoreのスマートリンクへ)を掲載。Google Analyticsタグ入りなので、
  Meta広告などのランディングページ先としてそのまま使えます。各サービスへの直リンクは曲ごとの linkco.re ページに
  静的に埋め込まれている TuneCore のリダイレクトURL(`tunecore.co.jp/to/{サービス}/{ID}`)を読み取って取得しており、
  一度取得すると `data/tracks.json` の各曲の `serviceLinks` に保存されます(再取得はしません)。
  配信開始前でリンクがまだ無い曲は、次回以降の自動同期で自動的に取得されます。

## Meta広告の計測(配信先ボタンのクリック)

対象の曲ページで配信先ボタンが押されたとき、条件を満たす場合だけ Meta Pixel(Sirius Pixel)へ
`StreamingServiceClick`(値は `song_id` と `service` のみ)を1件送る仕組みです。2026-11-30 から送信ONです。

- 送信のON/OFF: `js/meta-click.js` の `CONFIG.enabled`(`false` の間は Meta のスクリプトを読み込まず、何も送りません)
- 対象の曲: 配信先ボタンがある全曲のページ(新曲も自動で対象になります)。計測用の目印・告知文・スクリプトは
  `scripts/sync_tunecore.py` が曲ページの生成時に出力します。特定の曲を外したい場合は、同スクリプトの
  `META_CLICK_EXCLUDED` にその曲のハッシュを入れて `python scripts/sync_tunecore.py --regenerate` で作り直してください
- 送信される条件(すべて必要): 送信ON / 公開サイト上 / 曲ページ / URLに広告用パラメータ
  `utm_source=meta` と `utm_medium=paid_social` がある / ブラウザのタイムゾーンが日本 /
  `privacy.html` の停止ボタンで停止していない
- `privacy.html`: 外部送信の説明ページ(Meta・Google アナリティクス・Metricool)と、Metaへの送信の停止ボタン。
  送信する内容やタグを変えたときは、このページの記載と最終更新日も合わせて直してください
- Google アナリティクスの専用イベント: 配信先ボタンが押されると、Meta の条件とは無関係に全訪問者について
  `streaming_service_click`(値は `song_id` と `service`)を送ります。広告別・曲別・配信先別の集計に使います
- コンバージョンAPI(サーバー経由の送信): `js/meta-click.js` の `CONFIG.capiEndpoint` に中継先のURLを入れている間だけ、
  Pixel と同じイベントID(`event_id`)を中継先へ送ります。中継先は Cloudflare Workers で、プログラムと Meta の
  アクセストークンはこのリポジトリには置いていません(公開リポジトリのため)。`capiEndpoint` を空文字にすると
  サーバー経由の送信だけ止まります。Pixel 本体が読み込めなかったブラウザ(広告ブロックなど)からは送りません
- 有効化の手順: 広告のURLパラメータが上記のままか確認 → `CONFIG.enabled` を `true` にして公開 →
  Meta「テストイベント」で受信を確認 → 実際に送られた項目が `privacy.html` の記載と合っているか照合

## 新曲の自動反映について

`scripts/sync_tunecore.py` が TuneCore のアーティストページ ( https://www.tunecore.co.jp/artists?id=666152 ) を
チェックし、`data/tracks.json` にない新曲があれば

1. ジャケット画像を `images/jackets/` にダウンロード
2. `data/tracks.json` に追記
3. `index.html` の最新曲ティーザー・「New Single」表示・カウントダウンを更新
4. `music.html` の全曲一覧を更新
5. `music/<ハッシュ>.html` を新規生成

を行います。`.github/workflows/sync.yml` により毎日 00:05 JST に自動実行され、変更があれば
自動でコミット・push されます(GitHub Pages を有効化しておけば、push だけで公開サイトにも反映されます)。

- 手動で今すぐ実行したい場合: GitHub の Actions タブ → 「Sync TuneCore」→ Run workflow
- ローカルで試す場合: `python scripts/sync_tunecore.py`
- テンプレートを直した後などに、TuneCoreへ問い合わせずローカルの `data/tracks.json` から
  `index.html` / `music.html` / 曲ページを全部作り直したい場合: `python scripts/sync_tunecore.py --regenerate`
- 実行間隔を変えたい場合: `.github/workflows/sync.yml` の `cron` を編集
- TuneCoreには載っているが**サイトには出したくない曲**がある場合(例: 過去の古い曲など)は、
  `data/tracks.json` から該当曲を消すだけでは次回の自動実行で復活してしまいます。
  `data/excluded_tracks.json` にその曲の linkco.re のハッシュ(URLの末尾、例 `https://linkco.re/XXXXXXXX` の `XXXXXXXX` 部分)
  を追記してください。以後、自動同期はその曲を無視します。

TuneCore に公式APIは無いため、ページに埋め込まれたデータを解析する非公式な方法です。
TuneCore側のサイト実装が変わると動かなくなる可能性があります。

### 曲名・配信日・ジャケットの取得方法

ページ内の `<script id="__NEXT_DATA__">` のJSONを読み取り(`scrape_from_next_data`)、
**リリース1件のオブジェクトの中にある値だけ**(`nameJa` / `releaseDate` / `linkcore` / `image`)を
その曲の情報として使います。文字位置の近さで推測する方式は、新曲の登録直後(曲名やジャケットが
まだTuneCore側に載っていない時期)に、隣の曲・アーティスト名・アーティスト写真を取り違える不具合を
繰り返したため、JSONが読めない場合の予備(`scrape_current_tracks_regex`)にのみ残しています。

- 曲名・配信日・ジャケットのどれかがまだ載っていない曲は、警告を出してスキップし、翌日以降の同期で取り込みます
- ジャケットは「その曲自身のリリースID(`/r<ID>/`)の画像」で、かつ正方形のものだけ採用します
  (`release_artwork_url` / `fetch_artwork`)。アーティスト写真などは採用されません
- 配信日が直近14日以内〜配信予定の曲は、毎回ジャケットを取り直し、保存済みの画像と違えば差し替えます
  (`refresh_recent_jackets`)。登録直後は暫定の画像で、後から本物に変わる場合に自動で追従するためです
