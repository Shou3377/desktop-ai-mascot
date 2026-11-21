"""VOICEVOX Engine から話者 ID の一覧を取得し、docs/voicevox_speakers.md に書き出す。

使い方 (VOICEVOX を起動した状態で):
    .venv\\Scripts\\python tools\\list_speakers.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import load_config  # noqa: E402

OUTPUT = ROOT / "docs" / "voicevox_speakers.md"


def build_markdown(speakers: list[dict], version: str, current_id: int | None = None) -> str:
    lines = [
        "# VOICEVOX 話者 ID 一覧",
        "",
        f"VOICEVOX Engine {version} から {date.today().isoformat()} に自動生成しました"
        "（`tools/list_speakers.py`）。",
        "ID はバージョンや追加した音声ライブラリによって変わることがあるため、"
        "VOICEVOX を更新したら再生成してください。",
        "",
        "使いたい声の **ID** を `.env` の `VOICEVOX_SPEAKER_ID` に設定し、アプリを再起動します。",
        "",
        "> 各キャラクターの音声には個別の利用規約があり、公開・配信時はクレジット表記"
        "（例：「VOICEVOX:ずんだもん」）が必要な場合があります。"
        "[VOICEVOX 公式サイト](https://voicevox.hiroshiba.jp/) の各キャラクターのページで確認してください。",
        "",
        "| ID | キャラクター | スタイル |",
        "| ---: | --- | --- |",
    ]
    for speaker in speakers:
        name = speaker.get("name", "?")
        for style in speaker.get("styles", []):
            # 読み上げ用は "talk" / "streaming_talk" など。歌唱用 (sing, frame_decode 等) は使えない
            if "talk" not in style.get("type", "talk"):
                continue
            sid = style.get("id")
            mark = " ← 現在の設定" if sid == current_id else ""
            lines.append(f"| {sid} | {name} | {style.get('name', '?')}{mark} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    cfg = load_config()
    base = cfg.voicevox_base_url
    try:
        version = requests.get(f"{base}/version", timeout=5).json()
        speakers = requests.get(f"{base}/speakers", timeout=10).json()
    except requests.RequestException:
        print(f"VOICEVOX Engine ({base}) に接続できません。VOICEVOX を起動してから再実行してください。")
        return 1
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(build_markdown(speakers, str(version), cfg.voicevox_speaker_id), encoding="utf-8")
    print(f"{OUTPUT.relative_to(ROOT)} に書き出しました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
