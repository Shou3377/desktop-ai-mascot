"""アプリケーション制御。会話・音声・履歴・アバター・ウィンドウをつなぐ。

外部 I/O (Gemini, VOICEVOX) はワーカースレッドで実行し、結果は Qt signal 経由で
メインスレッドに戻してから UI を更新する。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, Sequence

from PySide6.QtCore import QObject, QPoint, Signal, Slot
from PySide6.QtWidgets import QMessageBox

from avatar.base import Avatar
from core.config import Persona
from core.gemini_client import ChatTurn, GeminiError
from core.memory import Memory
from core.response import MascotResponse
from core.speech import SpeechQueue
from ui.chat_window import ChatWindow
from ui.mascot_window import MascotWindow


class ChatModel(Protocol):
    def generate(self, history: Sequence[ChatTurn], user_text: str) -> MascotResponse: ...


SETTING_ON_TOP = "always_on_top"
SETTING_POS = "window_pos"


class MascotController(QObject):
    _reply_ready = Signal(object)
    _reply_failed = Signal(str)
    _speech_started = Signal()
    _speech_ended = Signal()
    _speech_error = Signal(str)

    def __init__(
        self,
        persona: Persona,
        chat_model: ChatModel,
        memory: Memory,
        avatar: Avatar,
        mascot_window: MascotWindow,
        chat_window: ChatWindow,
        speech: SpeechQueue | None = None,
        confirm=None,
    ) -> None:
        super().__init__()
        self._persona = persona
        self._model = chat_model
        self._memory = memory
        self._avatar = avatar
        self._mascot = mascot_window
        self._chat = chat_window
        self._speech = speech
        self._confirm = confirm or self._confirm_dialog
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gemini")
        self._closed = False
        self._speech_error_shown = False

        self._reply_ready.connect(self._on_reply)
        self._reply_failed.connect(self._on_failure)
        self._speech_started.connect(self._avatar.start_talking)
        self._speech_ended.connect(self._avatar.stop_talking)
        self._speech_error.connect(self._on_speech_error)

        chat_window.message_submitted.connect(self.submit)
        mascot_window.chat_toggle_requested.connect(self.toggle_chat)
        mascot_window.clear_history_requested.connect(self.clear_history)
        mascot_window.always_on_top_changed.connect(
            lambda on: self._memory.set_setting(SETTING_ON_TOP, "1" if on else "0")
        )
        mascot_window.moved.connect(self._save_position)

    # --- SpeechQueue 用コールバック (ワーカースレッドから呼ばれる → signal へ) ---
    def speech_callbacks(self) -> dict:
        return {
            "on_start": self._speech_started.emit,
            "on_end": self._speech_ended.emit,
            "on_error": self._speech_error.emit,
        }

    def attach_speech(self, speech: SpeechQueue | None) -> None:
        self._speech = speech

    # --- 起動時 ---
    def load_history_into_chat(self) -> None:
        for turn in self._memory.recent_turns(self._persona.history_turns):
            if turn.role == "user":
                self._chat.append_user(turn.text)
            else:
                self._chat.append_mascot(turn.text)

    # --- 会話 ---
    @Slot(str)
    def submit(self, text: str) -> None:
        text = text.strip()
        if not text or self._chat.busy or self._closed:
            return
        history = self._memory.recent_turns(self._persona.history_turns)
        self._memory.add_message("user", text)
        self._chat.append_user(text)
        self._chat.set_busy(True)
        self._executor.submit(self._work, history, text)

    def _work(self, history: list[ChatTurn], text: str) -> None:
        try:
            resp = self._model.generate(history, text)
        except GeminiError as e:
            self._reply_failed.emit(str(e))
        except Exception as e:  # 想定外でもアプリは落とさない
            self._reply_failed.emit(f"予期しないエラーが発生しました: {type(e).__name__}")
        else:
            self._reply_ready.emit(resp)

    @Slot(object)
    def _on_reply(self, resp: MascotResponse) -> None:
        if self._closed:
            return
        self._memory.add_message("model", resp.message, resp.expression)
        self._chat.set_busy(False)
        self._chat.show_status("")
        self._chat.append_mascot(resp.message)
        self._avatar.set_expression(resp.expression)
        if self._speech is not None:
            self._speech.say(resp.message)

    @Slot(str)
    def _on_failure(self, message: str) -> None:
        if self._closed:
            return
        self._chat.set_busy(False)
        self._chat.show_status(message, error=True)
        self._avatar.set_expression("sad" if "sad" in self._persona.expressions else self._persona.default_expression)

    @Slot(str)
    def _on_speech_error(self, message: str) -> None:
        if self._closed:
            return
        self._avatar.stop_talking()
        # 同じエラーを毎回出さない (テキスト会話は継続)
        if not self._speech_error_shown:
            self._speech_error_shown = True
            self._chat.show_status(f"{message}（テキストのみで会話を続けます）", error=True)

    # --- メニュー操作 ---
    @Slot()
    def toggle_chat(self) -> None:
        if self._chat.isVisible():
            self._chat.hide()
        else:
            self._chat.show_near(self._mascot.frameGeometry())

    @Slot()
    def clear_history(self) -> None:
        if not self._confirm("会話履歴を削除", "これまでの会話履歴をすべて削除しますか？\nこの操作は元に戻せません。"):
            return
        self._memory.clear_history()
        self._chat.clear_log()
        self._chat.show_status("会話履歴を削除しました。")

    def _confirm_dialog(self, title: str, text: str) -> bool:
        ans = QMessageBox.question(self._chat if self._chat.isVisible() else None, title, text)
        return ans == QMessageBox.StandardButton.Yes

    def _save_position(self, pos: QPoint) -> None:
        self._memory.set_setting(SETTING_POS, f"{pos.x()},{pos.y()}")

    # --- 終了 ---
    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        if self._speech is not None:
            self._speech.shutdown()


def parse_position(value: str | None) -> QPoint | None:
    if not value:
        return None
    try:
        x, y = (int(v) for v in value.split(","))
    except ValueError:
        return None
    return QPoint(x, y)
