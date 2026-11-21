"""アプリケーション制御。会話・音声・履歴・アバター・ウィンドウをつなぐ。

外部 I/O (Gemini, VOICEVOX) はワーカースレッドで実行し、結果は Qt signal 経由で
メインスレッドに戻してから UI を更新する。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, Sequence

from PySide6.QtCore import QObject, QPoint, QTimer, Signal, Slot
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
    _speech_started = Signal(object)
    _speech_ended = Signal(object)
    _speech_error = Signal(str, object)
    _speech_dropped = Signal(object)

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
        send_delay_ms: int = 2000,
        read_delay_ms: int = 1000,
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
        self._send_delay_ms = max(0, send_delay_ms)
        self._read_delay_ms = max(0, read_delay_ms)
        # 送信〜既読の演出中に届いた結果を保持する: ("reply", MascotResponse) / ("error", str)
        self._sending = False
        self._pending: tuple[str, object] | None = None
        # 音声の再生開始を待っている返事 (tag → 返事)。再生開始と同時にセリフを表示する
        self._awaiting_voice: dict[int, MascotResponse] = {}
        self._next_tag = 0

        self._reply_ready.connect(self._on_reply)
        self._reply_failed.connect(self._on_failure)
        self._speech_started.connect(self._on_speech_started)
        self._speech_ended.connect(self._on_speech_ended)
        self._speech_error.connect(self._on_speech_error)
        self._speech_dropped.connect(self._on_speech_dropped)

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
            "on_dropped": self._speech_dropped.emit,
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
        self._chat.set_busy(True)
        # AI への問い合わせは即座に開始し、画面上は「送信中 → 発言表示 → 既読」の演出を挟む。
        # 演出中に返事が届いた場合は、既読が付くまで保留する。
        self._sending = True
        self._pending = None
        self._chat.begin_sending()
        self._executor.submit(self._work, history, text)
        QTimer.singleShot(self._send_delay_ms, lambda: self._finish_sending(text))

    def _finish_sending(self, text: str) -> None:
        if self._closed:
            return
        self._chat.finish_sending()
        self._chat.append_user(text)
        self._chat.show_status("")
        QTimer.singleShot(self._read_delay_ms, self._mark_read)

    def _mark_read(self) -> None:
        if self._closed:
            return
        self._sending = False
        self._chat.mark_last_user_read()
        pending, self._pending = self._pending, None
        if pending is None:
            self._chat.show_status(f"{self._persona.name} が考え中…")
        elif pending[0] == "reply":
            self._on_reply(pending[1])
        else:
            self._on_failure(pending[1])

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
        if self._sending:
            self._pending = ("reply", resp)
            return
        self._memory.add_message("model", resp.message, resp.expression)
        if self._speech is not None:
            # セリフは音声の再生開始に合わせて表示する (合成失敗時はその時点で表示)
            self._next_tag += 1
            tag = self._next_tag
            self._awaiting_voice[tag] = resp
            if self._speech.say(resp.message, tag=tag):
                return
            self._awaiting_voice.pop(tag, None)
        self._show_reply(resp)

    def _show_reply(self, resp: MascotResponse) -> None:
        self._chat.set_busy(False)
        self._chat.show_status("")
        self._chat.append_mascot(resp.message)
        self._avatar.set_expression(resp.expression)

    def _flush_awaiting(self, tag) -> None:
        resp = self._awaiting_voice.pop(tag, None)
        if resp is not None:
            self._show_reply(resp)

    @Slot(object)
    def _on_speech_started(self, tag) -> None:
        if self._closed:
            return
        self._flush_awaiting(tag)
        self._avatar.start_talking()

    @Slot(object)
    def _on_speech_ended(self, tag) -> None:
        if self._closed:
            return
        self._avatar.stop_talking()

    @Slot(object)
    def _on_speech_dropped(self, tag) -> None:
        if self._closed:
            return
        self._flush_awaiting(tag)

    @Slot(str)
    def _on_failure(self, message: str) -> None:
        if self._closed:
            return
        if self._sending:
            self._pending = ("error", message)
            return
        self._chat.set_busy(False)
        self._chat.show_status(message, error=True)
        self._avatar.set_expression("sad" if "sad" in self._persona.expressions else self._persona.default_expression)

    @Slot(str, object)
    def _on_speech_error(self, message: str, tag=None) -> None:
        if self._closed:
            return
        self._flush_awaiting(tag)  # 声が出せなくてもセリフは表示する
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
