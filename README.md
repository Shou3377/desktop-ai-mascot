# Desktop AI Mascot

Gemini API と VOICEVOX を組み合わせた、Windows 11 向けのデスクトップ AI マスコットです。

まずは**透過 PNG の立ち絵**で動く最小構成を開発し、将来的に **Live2D 表示**へ切り替えられるように設計します。会話に加えて、Google Calendar / Gmail との連携や、予定に応じた自発的な通知も段階的に追加します。

> [!NOTE]
> このリポジトリは開発初期段階を想定しています。以下のディレクトリ構成やコマンドは**実装予定の設計案**であり、機能がすでに動作することを保証するものではありません。

## 目標

- デスクトップ上に背景透過のマスコットを常駐させる
- テキスト入力から Gemini と日本語で会話する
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
| 会話モデル | Gemini API | Google AI Studio で発行した API キーを利用 |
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
          ├── Gemini クライアント（会話・構造化応答）
          ├── VOICEVOX クライアント（音声合成）
          ├── SQLite（履歴・設定）
          ├── Google 連携（Calendar / Gmail）
          └── スケジューラ（通知・定期処理）
```

アバターには `set_expression()` / `start_talking()` / `stop_talking()` などの共通 API を設けます。会話処理は PNG / Live2D の描画方式に依存させません。

## ディレクトリ構成（案）

```text
desktop-mascot/
├── README.md
├── CLAUDE.md
├── .env.example
├── .gitignore
├── requirements.txt
├── main.py
├── core/
│   ├── gemini_client.py
│   ├── voicevox.py
│   ├── memory.py
│   └── scheduler.py
├── integrations/
│   ├── google_calendar.py
│   └── gmail.py
├── avatar/
│   ├── base.py
│   ├── png_avatar.py
│   └── live2d_avatar.py       # 将来実装
├── ui/
│   ├── mascot_window.py
│   └── chat_window.py
├── assets/
│   ├── png/
│   │   ├── normal.png
│   │   ├── happy.png
│   │   ├── sad.png
│   │   └── talking.png
│   └── live2d/                # 将来利用
├── data/                      # Git 管理対象外
└── tests/
```

## 開発環境の準備（実装後に利用）

### 1. Python 仮想環境

Windows PowerShell の例：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

依存関係を `requirements.txt` に定義した後、次を実行します。

```powershell
pip install -r requirements.txt
```

### 2. Gemini API キー

1. [Google AI Studio](https://aistudio.google.com/) から API キーを取得します。
2. `.env.example` を参考にローカルの `.env` を作成します。
3. `GEMINI_API_KEY` を設定します。**API キーを Git にコミットしないでください。**

`.env.example` の想定内容：

```dotenv
GEMINI_API_KEY=
GEMINI_MODEL=
VOICEVOX_BASE_URL=http://127.0.0.1:50021
VOICEVOX_SPEAKER_ID=1
```

`GEMINI_MODEL` には利用できるモデル名を指定します。無料枠、利用制限、モデル提供状況は変更されるため、開発時に公式情報を確認してください。

### 3. VOICEVOX

1. [VOICEVOX 公式サイト](https://voicevox.hiroshiba.jp/) から VOICEVOX を導入します。
2. 利用する Engine の HTTP API がローカルで利用可能であることを確認します。
3. 必要に応じて `VOICEVOX_BASE_URL` と `VOICEVOX_SPEAKER_ID` を調整します。

VOICEVOX と各音声ライブラリの利用規約・クレジット表記条件を確認してください。

### 4. アプリの起動（実装後）

```powershell
python main.py
```

> [!IMPORTANT]
> 現時点では設計資料です。`main.py`、`requirements.txt`、`.env.example` などは、実装フェーズで追加します。

## 開発ロードマップ

- [ ] **Phase 1 — PNG マスコット**：透過ウィンドウ、ドラッグ移動、表示の切替、チャット UI
- [ ] **Phase 2 — 会話**：Gemini API、キャラ設定、エラー処理、会話履歴
- [ ] **Phase 3 — 音声**：VOICEVOX、再生キュー、発話中の表情・口パク
- [ ] **Phase 4 — 記憶**：SQLite、履歴保存、設定管理、履歴の削除
- [ ] **Phase 5 — Google 連携**：OAuth 2.0、Calendar 読取、Gmail 読取・要約
- [ ] **Phase 6 — 秘書機能**：定期チェック、通知、明示的な確認を伴う予定作成
- [ ] **Phase 7 — Live2D**：アバター実装差し替え、表情・モーション制御

最初のマイルストーンは **「PNG マスコットにテキストで話しかけると、Gemini の返答を VOICEVOX で喋り、表情を変える」** です。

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
- Gemini に送信する内容を最小化し、個人情報の取扱いを意識する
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
