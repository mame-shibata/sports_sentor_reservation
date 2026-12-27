# 名古屋市施設予約・空き状況通知ツール

名古屋市の施設予約システムを対象に、空き状況の取得、条件に合う枠の予約、Discord通知を行うPythonスクリプト群です。HTTPリクエスト方式とSelenium方式の両方を含みます。`reservation_manager/manager.py` は、HTTPリクエスト方式の主要6プログラムをブラウザから操作する管理画面と、毎月16日・17日の切替処理を提供します。

> **重要:** 予約系スクリプトは、実行すると実際の予約リクエストを送信する場合があります。最初にコードと対象日・対象施設・アカウント設定を確認し、意図しない予約を作成しないようにしてください。本ソフトウェアは名古屋市の公式ソフトウェアではありません。利用するサービスの利用条件・予約ルールを確認し、自分が利用権限を持つアカウントだけを設定してください。

## 1. ファイル構成

```text
reservation-manager/
├── 16reserve.py
├── 16reserve_selenium.py
├── notice.py
├── notice_reserve.py
├── notice_selenium.py
├── one-time_reserve.py
├── one-time_reserve_selenium.py
├── reserve.py
├── reserve_select.py
├── reserve_selenium.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
└── reservation_manager/
    └── manager.py
```

実行時に生成される `reservation_dates.json`、`reservation_manager/scheduler_state.json`、`reservation_manager/logs/`、`.env` はGit管理対象外です。

## 2. 各スクリプトの役割

| ファイル | 方式 | 概要 |
|---|---|---|
| `16reserve.py` | Requests | 2か月先の1日を対象に空き状況を確認し、条件に合う枠を予約する定期実行版。 |
| `16reserve_selenium.py` | Selenium | `16reserve.py` と同系統の処理をブラウザ操作で行う旧方式版。 |
| `notice.py` | Requests / Discord | 複数施設の空き状況を監視し、条件に合う空き枠をDiscordへ通知する。予約は行わない。Discord Botのメッセージ整理機能も含む。 |
| `notice_reserve.py` | Requests | `notice.py` の空き通知と `reserve_select.py` の指定日予約判定を統合した版。日付未選択なら通知専用、日付選択ありなら予約＋通知として動作する。 |
| `notice_selenium.py` | Selenium | ブラウザ操作で空き状況を確認してDiscordへ通知する旧方式版。 |
| `one-time_reserve.py` | Requests | おおむね1週間先を検索開始日として空き状況を確認し、条件に合う枠を一度だけ処理して終了する。 |
| `one-time_reserve_selenium.py` | Selenium | `one-time_reserve.py` と同系統の処理をブラウザ操作で行う旧方式版。 |
| `reserve.py` | Requests | おおむね1週間先を検索開始日にして空き状況を繰り返し確認し、条件に合う枠を予約する定期実行版。 |
| `reserve_select.py` | Requests | 指定した日付のみを対象に空き状況を監視し、条件に合う枠を予約する。平日は18時以降、土日祝日は終日を対象に、3時間以上連続して2台以上空いている枠を判定する。 |
| `reserve_selenium.py` | Selenium | `reserve.py` と同系統の処理をブラウザ操作で行う旧方式版。 |
| `reservation_manager/manager.py` | Web管理画面 | Requests方式の6プログラムを起動・停止し、状態とエラーログを表示する。月次の自動切替も行う。Selenium版は管理対象外。 |

Requests版とSelenium版は別プログラムです。同じ予約処理を両方式で同時に実行しないでください。Selenium版は既存コードを保管している互換・旧方式用であり、管理画面からは起動されません。

## 3. 動作環境

- Linuxを推奨します。
- Python 3.10以上。
- インターネット接続。
- Discord通知を使う場合はDiscord Webhook URL。
- `notice.py` のBot機能を使う場合はDiscord Bot Tokenと通知先チャンネルID。
- Selenium版を使う場合はChromeまたはChromiumと、対応するChromeDriver。Selenium Managerによる自動取得を使う場合は初回にネットワーク接続が必要になることがあります。

## 4. インストール

リポジトリを取得し、仮想環境を作成します。

```bash
git clone <このリポジトリのURL> reservation-manager
cd reservation-manager
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## 5. 認証情報・Discord設定

`.env.example` を `.env` にコピーして編集します。

```bash
cp .env.example .env
nano .env
chmod 600 .env
```

設定項目:

| 環境変数 | 用途 |
|---|---|
| `NAGOYA_ID1` | 予約システムの1つ目のログインID |
| `NAGOYA_ID2` | 2つ目のログインID。2つ目のアカウントを使わない場合は空欄可。 |
| `NAGOYA_PASS` | 予約システムのパスワード |
| `DISCORD_WEBHOOK_URL` | 予約結果・空き状況通知用のWebhook URL |
| `DISCORD_BOT_TOKEN` | `notice.py` のBot機能用トークン |
| `DISCORD_CHANNEL_ID` | Botがメッセージ整理を行うチャンネルID |
| `CHROME_BINARY` | Seleniumで使用するChrome/Chromium実行ファイルの絶対パス。省略時はSeleniumの既定動作に任せる。 |
| `CHROMEDRIVER_PATH` | ChromeDriverの絶対パス。省略時はSelenium Managerを使用する。 |
| `CHROME_PROFILE_DIR` | Seleniumのユーザーデータ保存先。省略時はホームディレクトリ配下にスクリプト別のプロファイルを作成する。 |
| `RESERVATION_HOST` | 管理画面の待受アドレス。既定値は `0.0.0.0`。ローカルPCだけで使う場合は `127.0.0.1` を指定する。 |
| `RESERVATION_PORT` | 管理画面のポート。既定値は `8765`。 |
| `RESERVATION_PYTHON` | 子スクリプト起動に使用するPython。省略時はリポジトリ内 `.venv/bin/python`。 |

`.env` は秘密情報を含むため、GitHubへ追加しないでください。`.gitignore` で除外しています。ログイン情報やDiscordトークンを過去に公開リポジトリへ登録したことがある場合は、該当サービス側でパスワードやトークンを再発行してください。

`DISCORD_WEBHOOK_URL` は通知を行うスクリプトで使用します。`DISCORD_BOT_TOKEN` と `DISCORD_CHANNEL_ID` は `notice.py` のBotによるメッセージ整理機能に必要です。Botを使わない場合でも、Webhook通知を利用するスクリプトにはWebhook URLを設定してください。

## 6. 個別スクリプトの実行

手動実行時は `.env` の値を現在のシェルへ読み込んでください。

```bash
source .venv/bin/activate
set -a
source ./.env
set +a
python reserve.py
```

代表的な実行例:

```bash
python 16reserve.py
python notice.py
python notice_reserve.py
python one-time_reserve.py
python reserve.py
python reserve_select.py
```

`reserve_select.py` は対象日を `MMDD` 形式で空白区切り入力します。例えば `0210 0211` のように指定します。`notice_reserve.py` も同様に日付を指定します。日付を指定せずに通知専用で使う場合は、プログラムの入力案内に従って空入力にします。

予約系プログラムを起動すると、実際の予約処理が行われる場合があります。特に `16reserve.py`、`reserve.py`、`reserve_select.py` は継続監視を行うため、不要になったら停止してください。

## 7. Web管理画面

管理画面はリポジトリ内の `reservation_manager/manager.py` から起動します。

```bash
source .venv/bin/activate
python reservation_manager/manager.py
```

同じPCからは次のURLを開きます。

```text
http://127.0.0.1:8765/
```

`RESERVATION_HOST=0.0.0.0` の場合は、同じLAN内の別端末からも `http://<管理PCのLAN内IP>:8765/` で接続できます。Tailscaleを利用する場合は、管理PCのTailscale IPを使います。IPアドレスはネットワーク環境によって異なります。

管理画面では次の操作ができます。

- Requests方式の6プログラム（`reserve_select.py`、`16reserve.py`、`notice_reserve.py`、`notice.py`、`one-time_reserve.py`、`reserve.py`）の起動・停止。
- プロセス状態の確認。表示は約5秒ごとに更新。
- 各プログラムの標準エラー出力ログの確認。
- `reserve_select.py` と `notice_reserve.py` で共用する日付のカレンダー選択・保存。

`notice_reserve.py` は、カレンダーで日付を選ばずに「通知専用で起動」を選ぶと通知専用で動作し、日付を選択して「起動」を選ぶと指定日予約＋通知として動作します。`reserve_select.py` は保存済み日付が1日以上必要です。

管理画面は認証機能を持ちません。接続できる人はプログラムを起動・停止できるため、インターネットへ直接公開しないでください。信頼できるLANまたはアクセス制限したTailscale環境だけで使用してください。ローカルPCだけで利用する場合は `.env` の `RESERVATION_HOST=127.0.0.1` を推奨します。

停止する場合は、管理画面を起動したターミナルで `Ctrl+C` を押します。月次スケジューラも管理画面プロセスの稼働中だけ動きます。

## 8. 毎月16日・17日の自動切替

管理画面の起動中、Asia/Tokyo（日本時間）で5秒ごとに日付を確認します。

- **毎月16日:** 管理対象の6プログラムを停止し、`16reserve.py` を起動します。
- **毎月17日:** `16reserve.py` が実行中なら停止し、保存済みの日付がある場合に `reserve_select.py` を起動します。

実行済みの年月は `reservation_manager/scheduler_state.json` に保存され、同じ月の切替を重複実行しないようにします。エラーは `reservation_manager/logs/scheduler.log` に記録されます。現行実装では、切替処理の失敗後に同じ月の自動再試行は行いません。ログを確認し、必要なら管理画面から手動で起動してください。

## 9. ログ・実行状態

- スクリプトの標準エラー出力: `reservation_manager/logs/<スクリプト名>.log`
- 月次スケジューラのエラー: `reservation_manager/logs/scheduler.log`
- 保存日付: `reservation_dates.json`
- 月次切替状態: `reservation_manager/scheduler_state.json`

スクリプトの起動時に対応するエラーログは上書きされます。実行状態・日付・ログはローカル端末内に保持され、Gitへ登録されません。

## 10. Selenium版について

Selenium版4本は個別に実行します。Chrome/ChromiumとChromeDriverのバージョン互換性を確認してください。パスを固定する場合は `.env` に `CHROME_BINARY` と `CHROMEDRIVER_PATH` を指定します。ChromeDriverを `PATH` に配置してSelenium Managerを使用する方法もあります。

Selenium版はブラウザのユーザーデータディレクトリを利用します。通常のブラウザプロファイルと共有せず、専用プロファイルを使用してください。旧コードとの互換性を残すため、Requests版と挙動が完全に同一とは限りません。実運用前に対象日・対象施設を確認し、単独で動作を検証してください。

## 11. トラブルシューティング

- **`ModuleNotFoundError`**: 仮想環境を有効化し、`python -m pip install -r requirements.txt` を再実行します。
- **認証エラー**: `.env` の `NAGOYA_ID1` / `NAGOYA_ID2` / `NAGOYA_PASS` を確認します。シェルから直接実行する場合は `.env` を読み込んだか確認します。
- **Discord通知が届かない**: `DISCORD_WEBHOOK_URL`、Webhookの有効性、Bot機能なら `DISCORD_BOT_TOKEN` と `DISCORD_CHANNEL_ID` を確認します。
- **Seleniumがブラウザを起動できない**: `CHROME_BINARY` と `CHROMEDRIVER_PATH`、実行権限、ChromeとDriverのバージョンを確認します。
- **管理画面から起動できない**: `.venv/bin/python` が存在するか、スクリプトがリポジトリ直下にあるか、`.env` の設定が正しいかを確認します。
- **17日の自動切替で `reserve_select.py` が起動しない**: カレンダーで日付を1日以上保存しているか、スケジューラログにエラーがないか確認します。

## 12. 注意事項・制限

- 本プロジェクトは予約サイトのHTML構造や通信仕様に依存します。サイト側の変更により動作しなくなる可能性があります。
- ネットワーク障害、サイト側の応答遅延、セッション失効、予約状況の変化などにより、予約が成立しない場合があります。
- Requests版とSelenium版を同時起動すると、同一アカウント・同一対象の処理が重複する可能性があります。
- 管理画面にはログイン認証がないため、外部公開しないでください。
- 自動予約の実行結果は予約サイト側で必ず確認してください。

[executed on device: shibata-HP-Pavilion-Sleekbook-14-PC (fa82f9d6-14e5-41e0-b3b3-31920e5d2c7b)]