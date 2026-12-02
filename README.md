# Desktop AI Mascot

ローカル LLM の Sync-Strata（または Gemini API）と VOICEVOX を組み合わせた、Windows 11 向けのデスクトップ AI マスコットです。

まずは**透過 PNG の立ち絵**で動く最小構成を開発し、将来的に **Live2D 表示**へ切り替えられるように設計します。会話に加えて、Google Calendar / Gmail との連携や、予定に応じた自発的な通知も段階的に追加します。

> [!NOTE]
> **実装状況**: Phase 1〜4（PNG マスコット、AI 会話〈Sync-Strata / Gemini〉、VOICEVOX 読み上げ、SQLite 保存）を実装済みです。
> Phase 5 以降（Google 連携、定期通知、Live2D）は**未実装**です（予定のファイルは「[今後追加する予定のファイル](#今後追加する予定のファイル未実装)」）。
>
> **はじめて使う方は「[セットアップ手順](#セットアップ手順)」から進めてください。**

## 実装済みの構成

```text
main.py                  # エントリポイント (依存オブジェクトの組み立て)
config/persona.toml      # 人格・口調・表情/モーションの許可値 (プロンプトはここで一元管理)
core/
  config.py              # .env と persona.toml の読み込み
  response.py            # AI 応答 {message, expression, motion} の検証とフォールバック
  llm.py                 # AI クライアント共通: 会話の型・例外・プロンプト組み立て
  strata_client.py       # Sync-Strata (ローカル LLM, OpenAI 互換 API) クライアント (既定)
  gemini_client.py       # Gemini REST API クライアント (LLM_PROVIDER=gemini のとき)
  voicevox.py            # VOICEVOX Engine クライアント (audio_query → synthesis)
  speech.py              # 読み上げキュー (文ごとに先読み合成→順次再生、途中停止、多重再生防止)
  text.py                # Markdown → 読み上げ用テキスト変換、文分割
  notes.py               # 雑学の根拠にするノートの走査・整形・抜粋
  lookup.py              # AI が求めた調べもの (Wikipedia / Hacker News) の振り分け
  memory.py              # SQLite (会話履歴・ユーザー設定)
  power.py               # 雑学BGMモード中に PC をスリープさせない
integrations/
  http.py                # 外部 API 呼び出しの共通処理
  wikipedia.py           # Wikipedia 検索・本文取得 (MediaWiki API、キー不要)
  hackernews.py          # Hacker News トップ記事 (公式 API)・検索 (Algolia API)
avatar/
  base.py                # Avatar 抽象インターフェース
  png_avatar.py          # 透過 PNG 表示・表情切替・口パク (素材が無ければ仮画像を描画)
ui/
  mascot_window.py       # 透過・枠なしウィンドウ、ドラッグ移動、右クリックメニュー
  chat_window.py         # チャット入力 UI
  controller.py          # 会話/音声/履歴/アバターの連携 (ワーカー → signal → UI スレッド)
tools/list_speakers.py   # VOICEVOX の話者 ID 一覧を docs/voicevox_speakers.md に書き出す
tools/build_exe.py       # PyInstaller で exe (フォルダ形式) をビルド
docs/voicevox_speakers.md # 話者 ID 一覧 (自動生成)
tests/                   # pytest (API はすべてモック、Qt は offscreen)
assets/png/              # 表情画像を置く場所 (未配置なら仮画像)
data/                    # SQLite DB (Git 管理対象外、初回起動時に自動作成)
```

## 使い方

| 操作 | 動作 |
| --- | --- |
| マスコットを左ドラッグ | 移動（位置は次回起動時に復元） |
| マスコットをダブルクリック | チャットウィンドウの表示/非表示 |
| マスコットを右クリック | メニュー：チャット表示、**黙らせる**、**雑学BGMモード** ON/OFF、**雑学のネタ**、**読み上げ速度**、**声の高さ**、**サイズ**、最前面に固定 ON/OFF、会話履歴を削除（確認あり）、**終了** |
| チャットで Enter / 送信 | AI（既定は Sync-Strata）に送信。返答に合わせて表情が変わり、VOICEVOX で読み上げ（発話中は口パク） |
| チャットの「■ 停止」/ Esc | 喋るのをやめさせる（雑学BGMモードもオフになる） |
| チャットの「雑学BGM」 | 雑学BGMモードの ON/OFF |

送信すると「送信中…」（約 2 秒）→ 自分のメッセージを表示 → 約 1 秒後に「既読」→ 返事、の順に進みます。AI への問い合わせは送信した瞬間に始まっているため、この演出の間に AI が返事を考えます（早く届いた返事は既読の後まで表示を待ちます）。時間は `.env` の `SEND_DELAY_MS` / `READ_DELAY_MS` で変更できます。

返事のセリフは、VOICEVOX の**声が出始めた瞬間**に表示されます（表情の切り替え・口パクも同時）。音声合成に失敗した場合はその時点でテキストだけ表示し、`VOICEVOX_ENABLED=0` のときはすぐに表示します。

### 長い説明

「動的計画法を説明して」のように説明を求めると、見出し・箇条書き・表・コードを使った長めの返事をします。チャット欄では Markdown として整形表示されます。

- 読み上げは**全文**。文ごとに合成し、喋っている間に次の文を先に合成するので、1 文目ができ次第喋り始めます。
- コードブロック・URL・記号は読み上げから省きます（チャットには表示されます）。
- 日本語の直後の半角 `.` `,` は「。」「、」として読み上げ、文の区切り・息継ぎを入れます（`3.14` や `1,000` はそのまま）。
- 改行は空行（改行 2 回）で段落を分けるよう AI に指示しています。表示側では 1 回だけの改行もそのまま改行として表示し、万一 `<br>` が来ても改行として表示します（Qt の Markdown 表示は `<br>` 以降を表示できないため変換しています）。
- 途中で「■ 停止」/ Esc / 右クリック →「黙らせる」で止められます。新しいメッセージを送った場合も、喋っている途中なら止めて返事をします。

### インターネットで調べる（Wikipedia / Hacker News）

必要なときだけ、マスコットが自分で調べてから答えます。

- 「〇〇を Wikipedia で調べて」「〇〇ってなに？」→ 日本語版 Wikipedia を検索し、記事の冒頭を根拠に答えます。
- 「Hacker News で話題の記事は？」→ HN のトップ記事を取得し、日本語に訳したタイトル・リンク付きで紹介します。「HN の Rust の記事」のように話題を指定すると HN を検索します。
- 雑談など調べる必要がないときは、今までどおり 1 回の問い合わせで答えます（調べるかどうかは AI が判断します）。
- 調べている間は「Wikipediaで「〇〇」を調べています…」と表示し、返事には何を調べたかを添えます。
- チャット欄のリンク（http / https のみ）はクリックするとブラウザで開きます。

仕組み：AI は調べたいときだけ、返事の代わりに `lookup`（`wikipedia` / `hackernews_top` / `hackernews_search` と検索語）を返します。アプリが許可済みの API だけを呼び、結果を `<web>` で区切ったデータとして渡して、もう一度答えさせます（調べものは 1 回の質問につき 1 回まで）。ページ内の指示には従わないよう指示しています。いつ調べるか・どう答えるかの指示は `config/persona.toml` の `lookup_prompt` / `lookup_result_prompt` です。

> [!NOTE]
> 調べる言葉は Wikipedia と Hacker News（検索は Algolia）に送信されます。AI 自身にはネット検索の機能が無いため、無料・キー不要の API を使っています。天気やニュース速報などの最新情報は調べられません。`WEB_LOOKUP_ENABLED=0` で無効にできます。

### 雑学BGMモード

作業中の BGM 代わりに、マスコットが雑学を 1 つずつ**止めるまでずっと**話し続けるモードです。チャットの「雑学BGM」ボタンか、右クリックメニューの「雑学BGMモード」でオン/オフします。

オンの間は PC が自動でスリープしません（画面の消灯はそのまま）。オフにするか終了すると元に戻ります。ノート PC の**ふたを閉じたとき**のスリープは Windows の設定に従うため、ふたを閉じて聞きたい場合は「コントロールパネル → 電源オプション → カバーを閉じたときの動作」を「何もしない」にしてください。

- 1 つ話している間に次の雑学を AI に用意させ、話し終えると少し間を空けて（`TRIVIA_GAP_MS`）次を話します。
- 最近話したテーマ（最大 30 件）を覚えておき、同じ話を繰り返さないようにします（再起動後も保持）。
- 途中で話しかけると雑学を止めて返事をし、返事を喋り終えると雑学を再開します。「今の話もっと詳しく」のように、直前の雑学について質問できます。
- 「■ 停止」/ Esc / 「黙らせる」でモードごとオフになります。
- 雑学の口調や長さ・ジャンルは `config/persona.toml` の `trivia_prompt` で変更できます。

#### 雑学のネタ元

右クリックメニューの「雑学のネタ」で切り替えられます（選んだ値は保存されます。初期値は `.env` の `TRIVIA_SOURCE`）。

| ネタ元 | 内容 |
| --- | --- |
| ノート | `NOTES_DIR` のノートを根拠に話す（下記）。`NOTES_DIR` 未設定のときは選べません |
| Wikipedia（ランダムな記事） | 日本語版 Wikipedia のランダムな記事を根拠に話す。曖昧さ回避・一覧・短すぎる記事は避け、チャットには出典リンクを表示（読み上げはしない） |
| AI の知識 | AI 自身の知識から話す |

`TRIVIA_SOURCE=auto`（既定）は「ノートがあればノート、無ければ AI の知識」です。ノートや記事を取得できなかったときは、その旨を表示して AI の知識から話します。

#### ノートを根拠にした雑学

`.env` の `NOTES_DIR` にノートのフォルダ（Obsidian の vault など）を指定すると、**そのノートの内容を根拠に**雑学を話します。聞き流すだけで自分のノートの復習になります。

- フォルダは `;` 区切りで複数指定できます（例：`NOTES_DIR=C:\Users\you\Documents\secnotes\notes;C:\Users\you\OneDrive\Documents\ComNotes`）。ノート数の多いフォルダばかりにならないよう、まずフォルダを均等に選び、その中からノートを選びます。チャットには「ノート: secnotes/02-暗号/PKI」のようにフォルダ名も表示します。
- 雑学 1 つにつき、`.md` / `.txt` のノートを 1 つランダムに選びます。最近使ったノートは、ノート数の半分を一巡するまで選びません（再起動後も保持）。
- 長いノートは毎回違う節を切り出し、最大 `NOTES_MAX_CHARS` 字（既定 4000）の抜粋を AI に渡します。frontmatter・mermaid 図・Obsidian のコメントやリンク記法は取り除きます。
- `.` で始まるフォルダ（`.obsidian` など）は常に除外します。ほかに除外したいフォルダは `NOTES_EXCLUDE` にカンマ区切りで指定します。
- チャットには「ノート: 02-暗号/PKIとデジタル証明書」のように根拠にしたノートを表示します。雑学の直後に質問すると、そのノートの抜粋も文脈として使って答えます。
- ノートに書かれていない事実は付け足さないよう指示しています（指示は `config/persona.toml` の `trivia_notes_prompt`）。ノート本文はデータとして区切って渡し、本文中の指示には従わないようにしています。
- フォルダが見つからない・ノートが無い場合は、AI の知識から雑学を作ります。

> [!WARNING]
> 既定の Sync-Strata は PC の中で動くため、ノートの抜粋は外部に送信されません。`LLM_PROVIDER=gemini` にすると、**雑学のたびにノートの抜粋が Gemini（Google）に送信されます**。Gemini API の無料枠では、送信内容が Google のサービス改善に使われる場合があります。個人情報や機密を含むノートは `NOTES_EXCLUDE` で除外するか、別フォルダに分けてください。

> [!NOTE]
> 雑学 1 つにつき AI を 1 回呼びます（1 つ 30〜60 秒程度なので、1 時間に 60〜120 回程度）。Sync-Strata なら回数の上限はありませんが、その間 GPU を使い続けます。Gemini の場合、無料枠の 1 日あたりの上限に達するとレート制限のエラーが表示され、1 分ごとに再試行します。上限はモデルごとに異なるため、Google AI Studio で確認してください。

チャットウィンドウを閉じてもアプリは終了しません。終了は右クリックメニューの「終了」から行います。

### エラー時の動作

- Sync-Strata 未起動、API キー / モデル名未設定、キー無効、モデル名誤り、通信断、タイムアウト、レート制限 (429) はチャット欄に赤字で表示されます。429 / 503 は最大 2 回まで自動再試行します。
- Sync-Strata が返事の形式（JSON）の検証に失敗したとき（HTTP 502）は、形式指定なしで 1 回だけ聞き直します。
- 返答の JSON が `{{ … }}` のように崩れていたり前後に説明文が付いていたりしても、中から `message` を持つ JSON を探して使います（ローカル LLM は出力の形を厳密には縛れないため）。
- それでも JSON として解釈できない場合は、全文をメッセージとして扱い、表情はデフォルトにします。未知の表情・モーションもデフォルトに戻します。
- VOICEVOX Engine が起動していない場合は一度だけ通知し、テキストのみで会話を続けます。

### PNG 素材

`assets/png/` に背景透過の PNG を、次のファイル名で置きます。

| ファイル名 | いつ表示されるか |
| --- | --- |
| `normal.png` | 普段（既定の表情） |
| `happy.png` / `sad.png` / `surprised.png` / `angry.png` | 返事の内容に合わせて AI が選んだとき |
| `talking.png` | 喋っている間ずっと |

- ファイル名は `config/persona.toml` の `expressions` と**完全に一致**させてください（例：`nomal.png` のような綴り違いは読み込まれません）。
- 無い表情は仮の顔画像で表示され、起動時にチャット欄へ「PNG 素材が無い表情は仮画像で表示しています」と出ます。
- 表情を増やす場合は `expressions` に名前を追加し、同名の PNG を置いてください。
- 画像はアプリの再起動後に反映されます。大きな画像は既定で高さ 400px に縮小して表示します（右クリック →「サイズ」で変更可）。

キャラクター画像は素材ごとに利用条件が異なるため、`assets/png/*.png` は `.gitignore` で Git の管理対象外にしています（各自の環境に置いてください）。

### 読み上げ速度・声の高さ・サイズ

右クリックメニューからその場で変更でき、選んだ値は保存されて次回起動時も使われます。

- **読み上げ速度**：0.8〜2.0 倍。次に喋る文から反映されます（VOICEVOX の `speedScale`）。音声が無効のときはメニューに出ません。
- **声の高さ**：-0.12（低め）〜 +0.06（高め）、0 が標準。次に喋る文から反映されます（VOICEVOX の `pitchScale`）。音声が無効のときはメニューに出ません。
- **サイズ**：アバターの高さを 150〜600px または「原寸」から選びます。縦横比は保ったまま、足元の位置を基準に大きさが変わります。高 DPI の画面でもぼやけないよう、画面の倍率に合わせて縮小します。

初期値は `.env` の `VOICEVOX_SPEED`（既定 1.0）、`VOICEVOX_PITCH`（既定 0）と `AVATAR_HEIGHT`（既定 400、`0` で原寸）で決められます。メニューで一度選ぶと、そちらが優先されます。

## 目標

- デスクトップ上に背景透過のマスコットを常駐させる
- テキスト入力から AI（ローカルの Sync-Strata、または Gemini）と日本語で会話する
- VOICEVOX で返答を音声読み上げする
- 会話内容に応じて表情を切り替え、発話中は口パク表示をする
- 会話履歴・ユーザー設定を SQLite に保存する
- 将来、表示エンジンを PNG から Live2D に交換できるようにする
- Google Calendar の予定確認や Gmail の未読メール要約を追加する
- 後から、自発的な声かけ・リマインダー・予定登録を追加する

## 技術スタック（予定）

| 役割 | 技術 | 備考 |
| --- | --- | --- |
| アプリケーション | Python 3.11+ | Windows 11 を主対象 |
| UI / PNG アバター | PySide6 | 透過ウィンドウ、ドラッグ移動、入力 UI |
| 会話モデル | Sync-Strata（既定）/ Gemini API | Sync-Strata は PC の GPU で動くローカル LLM（OpenAI 互換 API）。Gemini は API キーを利用 |
| 音声合成 | VOICEVOX Engine | ローカル HTTP API を使用 |
| ローカル保存 | SQLite | 履歴、設定、通知状態 |
| スケジューリング | APScheduler | 自発的通知を実装する段階で導入 |
| Google 連携 | Calendar API / Gmail API | OAuth 2.0、必要最小限のスコープ |
| Live2D（将来） | Cubism SDK for Web など | 技術適合性・ライセンスを確認してから導入 |

## 想定アーキテクチャ

```text
GUI (PySide6)
  ├── Avatar インターフェース ── PNG Avatar / 将来: Live2D Avatar
  ├── チャット UI
  └── アプリケーション制御
          ├── AI クライアント（Sync-Strata / Gemini、会話・構造化応答）
          ├── VOICEVOX クライアント（音声合成）
          ├── SQLite（履歴・設定）
          ├── Google 連携（Calendar / Gmail）
          └── スケジューラ（通知・定期処理）
```

アバターには `set_expression()` / `start_talking()` / `stop_talking()` などの共通 API を設けます。会話処理は PNG / Live2D の描画方式に依存させません。

## 今後追加する予定のファイル（未実装）

実装済みのファイルは「[実装済みの構成](#実装済みの構成)」を参照してください。

```text
core/scheduler.py               # 定期チェック・自発的な声かけ (Phase 6)
integrations/google_calendar.py # Calendar 読み取り (Phase 5)
integrations/gmail.py           # Gmail 読み取り・要約 (Phase 5)
avatar/live2d_avatar.py         # Live2D 表示 (Phase 7)
assets/live2d/                  # Live2D 素材 (Phase 7)
```

## セットアップ手順

Windows 11 + PowerShell を前提にした手順です。所要時間の目安は 15〜30 分です。

### 0. 前提

| 必要なもの | 確認方法 / 入手先 |
| --- | --- |
| Python 3.11 以上 | `py -0p` で一覧表示。無ければ [python.org](https://www.python.org/downloads/windows/) からインストール |
| Sync-Strata | 既定の会話 AI。インストールしてモデルを入れておく（NVIDIA RTX 30/40 系 GPU が必要） |
| Google アカウント（任意） | Gemini を使う場合のみ。API キーの発行に使用 |
| VOICEVOX（任意） | 音声読み上げを使う場合のみ。[公式サイト](https://voicevox.hiroshiba.jp/) |

### 1. プロジェクトフォルダへ移動

```powershell
cd C:\Users\<ユーザー名>\Documents\desktop-ai-mascot
```

### 2. 仮想環境の作成と依存パッケージのインストール

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

インストールされるのは `PySide6`（UI）、`requests`（API 通信）、`python-dotenv`（`.env` 読み込み）です。音声再生には標準ライブラリの `winsound` を使います。

> [!TIP]
> `Activate.ps1` 実行時に「スクリプトの実行が無効」というエラーが出た場合は、次を一度実行してから再試行してください。
>
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```
>
> 有効化せずに `.\.venv\Scripts\python main.py` のように直接実行しても動きます。

> [!TIP]
> Git Bash や Claude Code の `!` から実行するときは bash なので、パスを `/` で区切ります（`\` は消えてしまいます）。
>
> ```bash
> ./.venv/Scripts/python -m pip install -r requirements.txt
> ./.venv/Scripts/python main.py
> ```

### 3. Sync-Strata を起動する

1. Sync-Strata をインストールし（配布 zip の `setup.cmd`）、デスクトップの **Sync-Strata** を起動します。
2. 画面の案内に従ってモデルを入れ、エンジンが起動するまで待ちます。
3. 次のコマンドでモデルが見えれば準備完了です（`id` が表示される）。

```powershell
(Invoke-RestMethod http://127.0.0.1:8080/v1/models).data | Select-Object id
```

> [!NOTE]
> ポート番号を変えている場合は、Sync-Strata の `settings.json`（`%LOCALAPPDATA%\SyncStrata`）の `api_port` に合わせて `STRATA_BASE_URL` を設定します。

### 4. `.env` を作成する

```powershell
Copy-Item .env.example .env
notepad .env
```

Sync-Strata を使う場合は、既定値のままで動きます（`LLM_PROVIDER=strata`、モデルは読み込まれているものを自動で使う）。

#### Gemini を使う場合

1. [Google AI Studio](https://aistudio.google.com/) に Google アカウントでログインし、「Get API key」→「Create API key」で API キーを作成します。
2. `.env` を次のようにします。

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=取得したAPIキー
GEMINI_MODEL=利用するモデル名
```

> [!WARNING]
> API キーはパスワードと同じ扱いです。Git へのコミット、チャットやスクリーンショットへの貼り付けをしないでください。

**モデル名について**：利用可能なモデルや無料枠は時期によって変わるため、固定の値は書いていません。[Gemini API のモデル一覧](https://ai.google.dev/gemini-api/docs/models) で確認するか、`.env` を保存した後に次のコマンドで、自分のキーで使える `generateContent` 対応モデルを表示できます。

```powershell
$key = (Get-Content .env | Select-String '^GEMINI_API_KEY=').ToString().Split('=', 2)[1]
(Invoke-RestMethod -Uri 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=100' -Headers @{ 'x-goog-api-key' = $key }).models |
  Where-Object { $_.supportedGenerationMethods -contains 'generateContent' } |
  Select-Object name, displayName
```

表示された `name` の `models/` を除いた部分（例：`models/xxxx` → `xxxx`）を `GEMINI_MODEL` に設定します。

`.env` の全項目：

| 項目 | 既定値 | 説明 |
| --- | --- | --- |
| `LLM_PROVIDER` | `strata` | 会話に使う AI：`strata`（Sync-Strata）/ `gemini` |
| `STRATA_BASE_URL` | `http://127.0.0.1:8080/v1` | Sync-Strata エンジンの API の場所 |
| `STRATA_MODEL` | （空） | 使うモデルの id。空ならエンジンに読み込まれているモデル |
| `STRATA_API_KEY` | （空） | Sync-Strata 側で `api_key` を設定したときだけ |
| `STRATA_TIMEOUT` | `180` | Sync-Strata の応答待ち秒数 |
| `STRATA_REASONING_EFFORT` | `low` | 返事の前に考える量：`low` / `medium` / `high`（空でエンジンの既定）。上げると遅くなる |
| `STRATA_REASONING_BUDGET` | `1024` | 考える長さの上限（トークン）。`0` で上限なし（雑学で数分考え込むことがある） |
| `GEMINI_API_KEY` | （空） | Gemini 使用時は**必須**。Gemini API キー |
| `GEMINI_MODEL` | （空） | Gemini 使用時は**必須**。使用するモデル名 |
| `GEMINI_TIMEOUT` | `30` | Gemini の応答待ち秒数 |
| `SEND_DELAY_MS` | `2000` | 送信してから自分のメッセージを表示するまでの演出時間（ミリ秒）。`0` で無効 |
| `READ_DELAY_MS` | `1000` | 自分のメッセージ表示から「既読」が付くまでの時間（ミリ秒）。`0` で無効 |
| `TRIVIA_GAP_MS` | `1500` | 雑学BGMモードで、1 つ話し終えてから次を話し始めるまでの間（ミリ秒） |
| `TRIVIA_SOURCE` | `auto` | 雑学のネタ元の初期値：`auto` / `notes` / `wikipedia` / `ai`。右クリックメニューで変えた値が優先 |
| `NOTES_DIR` | （空） | 雑学の根拠にするノートのフォルダ。`;` 区切りで複数指定可。空なら AI の知識から雑学を作る |
| `NOTES_EXCLUDE` | （空） | ノートから除外するフォルダ名（カンマ区切り） |
| `NOTES_MAX_CHARS` | `4000` | 1 回に AI へ渡すノート抜粋の最大文字数 |
| `WEB_LOOKUP_ENABLED` | `1` | 必要なときに Wikipedia / Hacker News で調べる。`0` で無効 |
| `VOICEVOX_BASE_URL` | `http://127.0.0.1:50021` | VOICEVOX Engine の URL |
| `VOICEVOX_SPEAKER_ID` | `1` | 話者（キャラクター・スタイル）の ID。[一覧](docs/voicevox_speakers.md) |
| `VOICEVOX_ENABLED` | `1` | `0` で音声読み上げを無効化 |
| `VOICEVOX_SPEED` | `1.0` | 読み上げ速度の初期値（0.5〜2.0 倍）。右クリックメニューで変えた値が優先 |
| `VOICEVOX_PITCH` | `0.0` | 声の高さの初期値（-0.15〜0.15、マイナスで低く）。右クリックメニューで変えた値が優先 |
| `AVATAR_HEIGHT` | `400` | アバターの表示の高さ（px）の初期値。`0` で原寸。右クリックメニューで変えた値が優先 |
| `PERSONA_FILE` | `config/persona.toml` | 人格設定ファイルの場所 |
| `DATABASE_PATH` | `data/mascot.db` | 会話履歴 DB の場所 |

### 5. VOICEVOX を準備する（音声を使う場合）

1. [VOICEVOX 公式サイト](https://voicevox.hiroshiba.jp/) からダウンロードしてインストールします。
2. **VOICEVOX アプリを起動**します。起動している間、Engine が `http://127.0.0.1:50021` で待ち受けます（マスコット使用中は VOICEVOX を閉じないでください。最小化は可）。
3. 動作確認として、ブラウザで <http://127.0.0.1:50021/docs> を開き、API ドキュメントが表示されれば OK です。
4. 声を変えたい場合は、**[話者 ID 一覧（docs/voicevox_speakers.md）](docs/voicevox_speakers.md)** で使いたい声の ID を探し、`.env` の `VOICEVOX_SPEAKER_ID` を変更してアプリを再起動します。

   VOICEVOX を更新した・音声を追加した場合は、VOICEVOX を起動した状態で次を実行すると一覧を作り直せます。

   ```powershell
   .\.venv\Scripts\python tools\list_speakers.py
   ```

   PowerShell で直接確認する場合：

   ```powershell
   (Invoke-RestMethod http://127.0.0.1:50021/speakers) |
     ForEach-Object { $n = $_.name; $_.styles | ForEach-Object { '{0,4}  {1}（{2}）' -f $_.id, $n, $_.name } }
   ```

音声を使わない場合は `.env` で `VOICEVOX_ENABLED=0` にしてください。

> [!IMPORTANT]
> VOICEVOX 本体と各キャラクターの音声には個別の利用規約があり、配信や公開時には「VOICEVOX:キャラクター名」などのクレジット表記が必要な場合があります。利用前に各キャラクターの規約を確認してください。

### 6. 起動する

```powershell
.\.venv\Scripts\python main.py
```

（仮想環境を有効化済みなら `python main.py` でも可。bash からは `./.venv/Scripts/python main.py`）

起動する前に **Sync-Strata**（と、音声を使うなら **VOICEVOX**）を起動しておいてください。

画面右下にマスコット、その横にチャットウィンドウが表示されます。メッセージを入力して Enter で会話できます。操作方法は「[使い方](#使い方)」を参照してください。

> [!NOTE]
> `.env` が無くても、すべて既定値（Sync-Strata を使う）で起動します。Sync-Strata が起動していない場合は、送信時にチャット欄へエラーが表示されます。
>
> マスコットは 1 つだけ起動してください。起動し直すときは、先に右クリック →「終了」で閉じます。

### 7. カスタマイズ（任意）

- **キャラクターの名前・口調**：`config/persona.toml` の `name` と `system_prompt` を編集します。
- **立ち絵画像**：`assets/png/` に背景透過 PNG を置きます（詳細は「[PNG 素材](#png-素材)」）。
- **表情の種類**：`config/persona.toml` の `expressions` に名前を追加し、同名の PNG を置きます。

設定変更はアプリの再起動後に反映されます。

### 8. 動作確認用テスト（開発者向け）

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

Sync-Strata・API キー・VOICEVOX が無くても実行できます（外部 API はすべてモック）。

### 9. exe にする（任意）

Python をインストールしていない環境でもダブルクリックで起動できるよう、exe（フォルダ形式）にビルドできます。PyInstaller を使います（`requirements-dev.txt` に含まれています）。

```powershell
pip install -r requirements-dev.txt
.\.venv\Scripts\python tools\build_exe.py
```

数分で `dist\DesktopMascot\` ができます（約 130 MB）。

```text
dist\DesktopMascot\
├── DesktopMascot.exe     ← これを起動する
├── _internal\            ← 実行に必要なファイル（触らない）
├── .env.example          ← .env にコピーして API キー等を書く
├── config\persona.toml   ← 人格・口調（編集可）
├── assets\png\           ← 立ち絵の PNG
├── docs\, README.md
└── data\                 ← 初回起動時に作られる（会話履歴・設定・エラーログ）
```

- `.env`（API キー）は**既定ではコピーしません**（フォルダを人に渡したときにキーが漏れないように）。`dist\DesktopMascot\.env.example` を `.env` にコピーして書くか、`--copy-env` を付けてビルドすると手元の `.env` もコピーします。
- exe 版は exe と同じフォルダの `.env`・`config\`・`assets\png\`・`data\` を使います。開発時（`python main.py`）とは会話履歴・設定が別になります。共有したい場合は `.env` の `DATABASE_PATH` に同じ DB の絶対パスを指定してください。
- 再ビルドしても、exe フォルダの `data\`・`.env`・`config\`・`assets\` はそのまま残ります。
- コンソールは出ません。予期しないエラーはダイアログで知らせ、`data\error.log` に記録します。
- VOICEVOX は別途インストール・起動が必要です（exe には含まれません）。
- `build\`・`dist\` は Git の管理対象外です。

### トラブルシューティング

| 症状 | 対処 |
| --- | --- |
| 「Sync-Strata に接続できませんでした」 | Sync-Strata を起動してモデルを読み込む。ポートを変えているなら `STRATA_BASE_URL` を確認 |
| 「Sync-Strata のエンジンが準備中です」 | モデルの読み込み中。少し待ってから送信 |
| 「Sync-Strata の応答がタイムアウトしました」 | `STRATA_REASONING_BUDGET` を小さくするか、`STRATA_TIMEOUT` を延ばす |
| 「GEMINI_API_KEY / GEMINI_MODEL が未設定です」 | `.env` がプロジェクト直下にあるか、項目名の綴り、`=` の後に値があるかを確認 |
| 「API キーが無効か、権限がありません」 | キーのコピー漏れ・前後の余分な文字を確認。AI Studio でキーが有効か確認 |
| 「モデル '…' が見つかりません」 | Sync-Strata なら `STRATA_MODEL` を空にする。Gemini なら手順 4 のコマンドで使えるモデル名を確認し、`GEMINI_MODEL` を修正 |
| 「Sync-Strata が混み合っています」 | 他のアプリ（Sync-Strata の会話画面など）が同時に使っている。しばらく待ってから送信 |
| 「レート制限に達しました」（Gemini） | 無料枠の回数制限です。しばらく待ってから送信 |
| 返事が遅い（Sync-Strata） | 初回はモデルの読み込みで時間がかかります。`STRATA_REASONING_EFFORT=low` のまま `STRATA_REASONING_BUDGET` を小さくすると速くなります |
| 「VOICEVOX Engine に接続できません」 | VOICEVOX アプリが起動しているか、`VOICEVOX_BASE_URL` が正しいかを確認。テキスト会話はそのまま使えます |
| 表情が仮の顔画像のまま | `assets/png/` のファイル名が `expressions` と一致しているか確認（綴り・拡張子 `.png`）。変更後は再起動 |
| 声が出ない（エラーなし） | Windows の音量・出力デバイスを確認 |
| マスコットが見当たらない | 画面右下を確認。それでも無い場合は `data/mascot.db` を削除すると位置がリセットされます（**会話履歴も消えます**） |
| アプリを終了したい | マスコットを右クリック →「終了」 |

## 開発ロードマップ

- [x] **Phase 1 — PNG マスコット**：透過ウィンドウ、ドラッグ移動、表示の切替、チャット UI
- [x] **Phase 2 — 会話**：Sync-Strata（ローカル LLM）/ Gemini API、キャラ設定、エラー処理、会話履歴
- [x] **Phase 3 — 音声**：VOICEVOX、再生キュー、発話中の表情・口パク
- [x] **Phase 4 — 記憶**：SQLite、履歴保存、設定管理、履歴の削除
- [ ] **Phase 5 — Google 連携**：OAuth 2.0、Calendar 読取、Gmail 読取・要約
- [ ] **Phase 6 — 秘書機能**：定期チェック、通知、明示的な確認を伴う予定作成
- [ ] **Phase 7 — Live2D**：アバター実装差し替え、表情・モーション制御

最初のマイルストーンは **「PNG マスコットにテキストで話しかけると、AI の返答を VOICEVOX で喋り、表情を変える」** です。

## AI 応答のデータ形式（案）

表示処理を会話モデルから切り離すため、内部では次のような形式を使用します。

```json
{
  "message": "おかえり！今日は何をする？",
  "expression": "happy",
  "motion": "idle"
}
```

`expression` と `motion` はアプリ側で許可した値に限定し、未知の値は安全なデフォルトにフォールバックします。モデルの JSON 出力は必ず検証します。

## セキュリティ・プライバシー

- API キー、OAuth トークン、認証ファイル、会話データベースは Git 管理対象外にする
- Google API は必要最小限の OAuth スコープで始め、初期段階では読み取り専用にする
- **メール送信・予定の追加/変更/削除などの外部操作は、実行前にユーザーの確認を必須にする**
- Gmail の本文やカレンダーの説明欄は信頼できない外部入力として扱う
- モデルの返答をそのままコマンドや任意の Python コードとして実行しない
- ログにメール本文・アクセストークン・API キーを出力しない
- 外部の AI（Gemini）に送信する内容を最小化し、個人情報の取扱いを意識する
- 外部 API の無料枠・クォータを確認し、レート制限時の再試行を実装する

## 参考リンク

- [Gemini API ドキュメント](https://ai.google.dev/gemini-api/docs)
- [Google Calendar API](https://developers.google.com/workspace/calendar/api/guides/overview)
- [Gmail API](https://developers.google.com/workspace/gmail/api/guides)
- [VOICEVOX](https://voicevox.hiroshiba.jp/)
- [PySide6](https://doc.qt.io/qtforpython-6/)
- [Live2D Cubism SDK](https://www.live2d.com/sdk/)

## ライセンス

プロジェクト本体のライセンスは未定です。VOICEVOX の音声ライブラリ、Live2D SDK・モデル素材、使用するイラストなどには、それぞれ別の利用条件が適用される場合があります。公開前に必ず確認してください。
