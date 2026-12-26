# NTAG 424 DNA 認証専用API

このサービスは、呼び出し元のバックエンドから e と c を受け取り、検証結果だけを返します。画面・音声・動画・セッションの機能はありません。工場がSDMと鍵を設定します。試作では同じマシン上のバックエンドから呼ぶ方針です。

## 公開テスト値で試す

Python 3.12 がある環境で、展開した ntag424_auth フォルダーから実行してください。

Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe server.py demo
```

macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
.venv/bin/python server.py demo
```

別の端末で同じフォルダーを開き、Windows では `py -3.12 demo_request.py`、macOS / Linux では `python3 demo_request.py` を実行します。起動直後に同じ認証データを続けて送るので、最初は `200 {"result":"OK"}`、次は `403 {"result":"NG"}` になります。デモだけが一時DBを使います。終了は Ctrl+C です。

## 呼び出し元との接続

タグのURLを受けるサイトの例は `https://自社ドメイン/tap?e=…&c=…` です。サイト側が e と c を取得して、認証を確定したいときに、バックエンドから下のAPIへ1回だけ送ります。サイトの /tap はこのサービスには含みません。先読みで消費しないよう、必要に応じて呼び出し元でユーザー操作を待ってください。

```http
POST /verify HTTP/1.1
Host: 127.0.0.1:8042
Content-Type: application/json

{"e":"EF963FF7828658A599F3041510671E88","c":"94EED9EE65337086"}
```

上記は [NXP AN12196 表4](https://www.nxp.com/docs/en/application-note/AN12196.pdf#page=14) の公開テスト値です。送信はサーバー間限定で、ブラウザの Origin ヘッダー、クエリ、追加フィールドには対応しません。許可条件はAPIから直接受け取った HTTP 200 かつ `{"result":"OK"}` だけです。タイムアウト、NG、想定外の応答は許可しません。再送は使用済みの可能性があるので、再度カードを読み取ってください。

## 工場から受け取るもの

- 確定したSDM設定とURL書式。試作はAES、暗号化UID＋カウンター、空のMAC入力の設定に限定します。詳細は同梱プロンプト参照。
- UID、検品時の最終読取カウンター、鍵の識別子。鍵の値と管理台帳は別にしてください。
- 安全な経路で試作ロットのMetaRead鍵と各カードのFileRead鍵。管理鍵は認証サービスに入れません。

## 実機試作の設定

コードやWeb公開領域の外に、アクセスを制限した作業場所を用意します。以下は秘密管理からマウントするファイルの構造です。山括弧の文字列は説明用です。last_counter は検品終了時の実測値に置き換えてください。秘密をチャット、コマンド引数、ソース、台帳、アクセスログに含めないでください。

```json
{
  "meta_key": "<Key 2の16進32文字>",
  "cards": [
    {"uid":"<16進14文字>","file_key":"<Key 1の16進32文字>","last_counter": 0}
  ]
}
```

試作用の固定ロット全体を登録します。実機用の秘密ファイルはプロジェクト外の通常ファイルに限定し、Linux では権限 600 または 400、Windows では実行者限定のACLを設定します。DBも非公開の永続領域に置いてください。以下は Linux の例です。パスは実際の場所に合わせてください。

```bash
.venv/bin/python server.py init --secret /private/ntag/keys.json --db /private/ntag/counters.sqlite3
.venv/bin/python server.py run  --secret /private/ntag/keys.json --db /private/ntag/counters.sqlite3
```

初回にのみ init を実行し、以降は run のみを使用します。既存DBの上書きは拒否します。カウンターを失うと過去のURLが再度通るおそれがあります。古いDBに戻したり、ほかのサーバーで独立したDBを同時に使ったりしないでください。

## 確認範囲

公開データによるローカル試験用です。実物のカード、工場の最終設定、Windowsでの実行、公開環境の運用は未確認です。インターネットへの直接公開は想定していません。同じマシン上の他のプロセスも接続できるため、信頼できる実行環境で使ってください。正しい未使用URLを第三者に先渡しした場合は認証され得ます。現在のカード所持や本人を保証する仕組みではありません。

仕様と参考資料は [NXP データシート第9.3節](https://www.nxp.com/docs/en/data-sheet/NT4H2421Gx.pdf#page=34)、同梱の NTAG424_AUTH_PROMPT.md、server.py、sdm.py、test_auth.py に記載しています。
