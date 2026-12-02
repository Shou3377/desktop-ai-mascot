"""Desktop AI Mascot エントリポイント。"""
from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from avatar.png_avatar import PngAvatar
from core.config import PROJECT_ROOT, ConfigError, load_config
from core.gemini_client import GeminiClient
from core.strata_client import StrataClient
from core.lookup import default_web_lookup
from core.memory import Memory
from core.notes import NoteLibrary
from core.power import KeepAwake
from core.speech import SpeechQueue, default_player
from core.voicevox import VoicevoxClient
from integrations.wikipedia import WikipediaClient
from ui.chat_window import ChatWindow
from ui.controller import (
    SETTING_HEIGHT, SETTING_ON_TOP, SETTING_PITCH, SETTING_POS, SETTING_SPEED, SETTING_TRIVIA_SOURCE,
    MascotController, parse_position,
    saved_number,
)
from ui.mascot_window import MascotWindow


def install_error_handler(log_path: Path) -> None:
    """想定外の例外を data/error.log に記録し、ダイアログで知らせる。

    exe (コンソール無し) では標準エラー出力が見えないため。ログに API キー等は含めない。
    """

    def hook(exc_type, exc, tb) -> None:
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{detail}")
        except OSError:
            pass
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None, "Desktop Mascot - エラー",
                f"予期しないエラーが発生しました。\n{exc_type.__name__}: {exc}\n\n詳細: {log_path}",
            )

    sys.excepthook = hook


def main() -> int:
    install_error_handler(PROJECT_ROOT / "data" / "error.log")
    app = QApplication(sys.argv)
    app.setApplicationName("Desktop Mascot")
    app.setQuitOnLastWindowClosed(False)  # チャットを閉じても終了しない。終了は右クリックメニューから

    try:
        config = load_config()
    except ConfigError as e:
        QMessageBox.critical(None, "設定エラー", str(e))
        return 1
    persona = config.persona

    memory = Memory(config.database_path)
    always_on_top = memory.get_setting(SETTING_ON_TOP, "1") == "1"

    # 右クリックメニューで選んだ値があればそれを、無ければ .env の値を使う
    height = int(saved_number(memory, SETTING_HEIGHT, config.avatar_height))
    speed = saved_number(memory, SETTING_SPEED, config.voicevox_speed)
    pitch = saved_number(memory, SETTING_PITCH, config.voicevox_pitch)

    avatar = PngAvatar(config.assets_dir, persona.expressions, persona.default_expression, height=height)
    mascot = MascotWindow(avatar.widget, always_on_top=always_on_top)
    mascot.set_current_height(avatar.height or 0)
    chat = ChatWindow(persona.name)

    if config.llm_provider == "gemini":
        chat_model = GeminiClient(
            api_key=config.gemini_api_key,
            model=config.gemini_model,
            persona=persona,
            timeout=config.gemini_timeout,
        )
    else:
        chat_model = StrataClient(
            persona,
            base_url=config.strata_base_url,
            model=config.strata_model,
            api_key=config.strata_api_key,
            timeout=config.strata_timeout,
            reasoning_effort=config.strata_reasoning_effort,
            reasoning_budget=config.strata_reasoning_budget,
        )
    controller = MascotController(
        persona, chat_model, memory, avatar, mascot, chat,
        send_delay_ms=config.send_delay_ms,
        read_delay_ms=config.read_delay_ms,
        trivia_gap_ms=config.trivia_gap_ms,
        notes=(
            NoteLibrary(config.notes_dirs, config.notes_exclude, max_chars=config.notes_max_chars)
            if config.notes_dirs else None
        ),
        web=default_web_lookup() if config.web_lookup_enabled else None,
        wikipedia=WikipediaClient(),
        trivia_source=memory.get_setting(SETTING_TRIVIA_SOURCE) or config.trivia_source,
        keep_awake=KeepAwake(),
    )
    if config.voicevox_enabled:
        voicevox = VoicevoxClient(config.voicevox_base_url, config.voicevox_speaker_id, speed=speed, pitch=pitch)
        controller.attach_speech(
            SpeechQueue(voicevox, default_player(), **controller.speech_callbacks()), synthesizer=voicevox
        )

    mascot.quit_requested.connect(app.quit)
    app.aboutToQuit.connect(controller.shutdown)

    controller.load_history_into_chat()
    if config.llm_provider == "gemini" and (not config.gemini_api_key or not config.gemini_model):
        chat.show_status("GEMINI_API_KEY / GEMINI_MODEL が未設定です。.env を作成してください。", error=True)
    elif avatar.placeholder_used:
        chat.show_status("PNG 素材が無い表情は仮画像で表示しています。")

    mascot.place(parse_position(memory.get_setting(SETTING_POS)))
    mascot.show()
    chat.show_near(mascot.frameGeometry())

    try:
        return app.exec()
    finally:
        controller.shutdown()
        memory.close()


if __name__ == "__main__":
    sys.exit(main())
