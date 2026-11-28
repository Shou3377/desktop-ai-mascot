"""アプリケーション制御。会話・音声・履歴・アバター・ウィンドウをつなぐ。

外部 I/O (Gemini, VOICEVOX) はワーカースレッドで実行し、結果は Qt signal 経由で
メインスレッドに戻してから UI を更新する。

返事・雑学のセリフは、音声の再生開始に合わせて表示する。
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, Sequence

from PySide6.QtCore import QObject, QPoint, QTimer, Signal, Slot
from PySide6.QtWidgets import QMessageBox

from avatar.base import Avatar
from core.config import TRIVIA_SOURCE_LABELS, Persona
from core.gemini_client import ChatTurn, GeminiConfigError, GeminiError, GeminiRateLimitError
from core.memory import Memory
from core.response import MascotResponse
from core.lookup import WebLookup
from integrations.http import LookupError_
from core.notes import NoteExcerpt, NoteLibrary
from core.speech import SpeechQueue
from ui.chat_window import ChatWindow
from ui.mascot_window import MascotWindow


class ChatModel(Protocol):
    def generate(
        self,
        history: Sequence[ChatTurn],
        user_text: str,
        context: str | None = None,
        context_note: NoteExcerpt | None = None,
        allow_lookup: bool = False,
        lookup_result=None,
    ) -> MascotResponse: ...

    def generate_trivia(
        self, recent_topics: Sequence[str] = (), note: NoteExcerpt | None = None
    ) -> MascotResponse: ...


SETTING_ON_TOP = "always_on_top"
SETTING_POS = "window_pos"
SETTING_SPEED = "voice_speed"
SETTING_PITCH = "voice_pitch"
SETTING_HEIGHT = "avatar_height"
SETTING_TRIVIA_SOURCE = "trivia_source"
SETTING_TRIVIA_TOPICS = "trivia_topics"
SETTING_TRIVIA_NOTES = "trivia_notes"
MAX_RECENT_TOPICS = 30
MAX_RECENT_NOTES = 200

REPLY = "reply"
TRIVIA = "trivia"


def reading_time_ms(text: str) -> int:
    """音声なしで表示した文章を読み終える目安時間 (1 秒 8 文字、最低 8 秒)。"""
    return max(8000, int(len(text) / 8 * 1000))


class MascotController(QObject):
    _reply_ready = Signal(object)
    _reply_failed = Signal(str)
    _trivia_ready = Signal(object)
    _trivia_failed = Signal(object)
    _lookup_started = Signal(str)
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
        trivia_gap_ms: int = 1500,
        trivia_retry_ms: int = 60000,
        notes: NoteLibrary | None = None,
        web: WebLookup | None = None,
        wikipedia=None,  # random_article() を持つもの (雑学のネタを Wikipedia にするとき)
        trivia_source: str = "auto",
        keep_awake=None,  # on()/off() を持つもの。雑学 BGM の間 PC をスリープさせない
    ) -> None:
        super().__init__()
        self._persona = persona
        self._model = chat_model
        self._memory = memory
        self._avatar = avatar
        self._mascot = mascot_window
        self._chat = chat_window
        self._speech = speech
        self._synth = None  # 読み上げ速度を変えられる合成器 (attach_speech で設定)
        self._confirm = confirm or self._confirm_dialog
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gemini")
        self._trivia_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="trivia")
        self._closed = False
        self._speech_error_shown = False
        self._send_delay_ms = max(0, send_delay_ms)
        self._read_delay_ms = max(0, read_delay_ms)
        self._trivia_gap_ms = max(0, trivia_gap_ms)
        self._trivia_retry_ms = max(1000, trivia_retry_ms)

        # 会話: 送信〜既読の演出中に届いた結果 ("reply", resp) / ("error", msg)
        self._sending = False
        self._pending: tuple[str, object] | None = None
        # 送信してから返事を喋り終えるまで True (この間は雑学を止めておく)
        self._conversation_active = False

        # 音声: tag → (種類, 返事)。再生開始と同時にセリフを表示する
        self._awaiting_voice: dict[int, tuple[str, MascotResponse]] = {}
        self._tag_kind: dict[int, str] = {}
        self._next_tag = 0
        self._speaking = 0

        # 雑学 BGM モード
        self._trivia_on = False
        self._keep_awake = keep_awake
        self._trivia_inflight = False
        self._trivia_next: tuple[MascotResponse, NoteExcerpt | None] | None = None
        self._trivia_tag: int | None = None  # 予約中・再生中の雑学
        self._trivia_waiting = False  # 次の雑学までの間 (タイマー待ち)
        # 直前に話した雑学 (本文, 根拠ノート)。次の会話で文脈として渡す
        self._last_trivia: tuple[str, NoteExcerpt | None] | None = None
        self._recent_topics: list[str] = self._load_topics()
        # 雑学の根拠にするノート (None なら AI の知識から雑学を作る)
        self._notes = notes
        self._recent_notes: list[str] = self._load_recent_notes()
        # 雑学のネタ元: auto / notes / wikipedia / ai
        self._wikipedia = wikipedia
        self._trivia_source = trivia_source if trivia_source in TRIVIA_SOURCE_LABELS or trivia_source == "auto" else "auto"
        self._source_missing_shown: set[str] = set()
        mascot_window.set_current_trivia_source(self.effective_trivia_source(), self.available_trivia_sources())
        mascot_window.trivia_source_selected.connect(self.set_trivia_source)

        # インターネットでの調べもの (None なら調べない)
        self._web = web
        self._lookup_label: str | None = None  # 今の返事のために調べている/調べた内容
        self._lookup_started.connect(self._on_lookup_started)

        self._reply_ready.connect(self._on_reply)
        self._reply_failed.connect(self._on_failure)
        self._trivia_ready.connect(self._on_trivia_ready)
        self._trivia_failed.connect(self._on_trivia_failed)
        self._speech_started.connect(self._on_speech_started)
        self._speech_ended.connect(self._on_speech_ended)
        self._speech_error.connect(self._on_speech_error)
        self._speech_dropped.connect(self._on_speech_dropped)

        chat_window.message_submitted.connect(self.submit)
        chat_window.stop_requested.connect(self.stop_speaking)
        chat_window.trivia_toggled.connect(self.set_trivia_mode)
        mascot_window.chat_toggle_requested.connect(self.toggle_chat)
        mascot_window.clear_history_requested.connect(self.clear_history)
        mascot_window.stop_requested.connect(self.stop_speaking)
        mascot_window.trivia_toggled.connect(self.set_trivia_mode)
        mascot_window.always_on_top_changed.connect(
            lambda on: self._memory.set_setting(SETTING_ON_TOP, "1" if on else "0")
        )
        mascot_window.moved.connect(self._save_position)
        mascot_window.speed_selected.connect(self.set_speech_speed)
        mascot_window.pitch_selected.connect(self.set_speech_pitch)
        mascot_window.height_selected.connect(self.set_avatar_height)

    # --- SpeechQueue 用コールバック (ワーカースレッドから呼ばれる → signal へ) ---
    def speech_callbacks(self) -> dict:
        return {
            "on_start": self._speech_started.emit,
            "on_end": self._speech_ended.emit,
            "on_error": self._speech_error.emit,
            "on_dropped": self._speech_dropped.emit,
        }

    def attach_speech(self, speech: SpeechQueue | None, synthesizer=None) -> None:
        """読み上げキューと、速度を変えられる合成器 (VoicevoxClient) を接続する。"""
        self._speech = speech
        self._synth = synthesizer
        self._mascot.set_current_speed(getattr(synthesizer, "speed", None))
        self._mascot.set_current_pitch(getattr(synthesizer, "pitch", None))

    # --- 読み上げ速度・サイズ ---
    @Slot(float)
    def set_speech_speed(self, speed: float) -> None:
        if self._synth is None:
            return
        self._synth.speed = speed  # 範囲外は合成器側で丸める
        actual = self._synth.speed
        self._mascot.set_current_speed(actual)
        self._memory.set_setting(SETTING_SPEED, str(actual))
        self._chat.show_status(f"読み上げ速度: {actual:g} 倍（次に喋る文から反映）")

    @Slot(float)
    def set_speech_pitch(self, pitch: float) -> None:
        if self._synth is None or not hasattr(self._synth, "pitch"):
            return
        self._synth.pitch = pitch  # 範囲外は合成器側で丸める
        actual = self._synth.pitch
        self._mascot.set_current_pitch(actual)
        self._memory.set_setting(SETTING_PITCH, str(actual))
        self._chat.show_status(f"声の高さ: {actual:+.2f}（次に喋る文から反映）")

    @Slot(int)
    def set_avatar_height(self, height: int) -> None:
        self._avatar.set_height(height if height > 0 else None)
        self._mascot.set_current_height(max(0, height))
        self._mascot.resize_keeping_feet()
        self._memory.set_setting(SETTING_HEIGHT, str(max(0, height)))

    # --- 起動時 ---
    def load_history_into_chat(self) -> None:
        for turn in self._memory.recent_turns(self._persona.history_turns):
            if turn.role == "user":
                self._chat.append_user(turn.text)
            else:
                self._chat.append_mascot(turn.text)

    # ================= 会話 =================
    @Slot(str)
    def submit(self, text: str) -> None:
        text = text.strip()
        if not text or self._chat.busy or self._closed:
            return
        # 喋っている最中 (長い返事・雑学) なら遮る
        if self._speech is not None:
            self._speech.stop()
        self._conversation_active = True
        history = self._memory.recent_turns(self._persona.history_turns)
        context, self._last_trivia = self._last_trivia, None
        self._memory.add_message("user", text)
        self._chat.set_busy(True)
        # AI への問い合わせは即座に開始し、画面上は「送信中 → 発言表示 → 既読」の演出を挟む。
        # 演出中に返事が届いた場合は、既読が付くまで保留する。
        self._sending = True
        self._pending = None
        self._lookup_label = None
        self._chat.begin_sending()
        self._executor.submit(self._work, history, text, context)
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
            self._chat.show_status(self._thinking_status())
        elif pending[0] == "reply":
            self._on_reply(pending[1])
        else:
            self._on_failure(pending[1])

    def _thinking_status(self) -> str:
        if self._lookup_label:
            return f"{self._lookup_label}を調べています…"
        return f"{self._persona.name} が考え中…"

    @Slot(str)
    def _on_lookup_started(self, label: str) -> None:
        if self._closed:
            return
        self._lookup_label = label
        if not self._sending:  # 送信演出中なら、既読が付いたときに表示する
            self._chat.show_status(self._thinking_status())

    def _work(self, history: list[ChatTurn], text: str, trivia) -> None:
        """ワーカースレッド: 返事を生成する。AI が調べものを求めたら、調べてからもう一度生成する。"""
        try:
            kwargs = {}
            if trivia is not None:
                message, note = trivia  # 直前の雑学と、その根拠ノートを文脈として渡す
                kwargs = {"context": message, "context_note": note}
            if self._web is None:
                resp = self._model.generate(history, text, **kwargs)
            else:
                resp = self._model.generate(history, text, allow_lookup=True, **kwargs)
                if resp.lookup is not None:
                    self._lookup_started.emit(resp.lookup.label)
                    result = self._web.run(resp.lookup)  # 調べものは 1 回まで
                    resp = self._model.generate(history, text, lookup_result=result, **kwargs)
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
        if self._speak(REPLY, resp, interrupt=True):
            return  # セリフは再生開始時に表示する
        self._show(REPLY, resp)
        self._end_conversation()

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
        self._end_conversation()

    def _end_conversation(self) -> None:
        self._conversation_active = False
        self._schedule_trivia(self._trivia_gap_ms)

    # ================= 音声とセリフ表示 =================
    def _speak(self, kind: str, resp: MascotResponse, interrupt: bool, note: NoteExcerpt | None = None) -> bool:
        """音声を予約する。予約できなければ False (呼び出し側ですぐ表示する)。"""
        if self._speech is None:
            return False
        self._next_tag += 1
        tag = self._next_tag
        self._awaiting_voice[tag] = (kind, resp, note)
        self._tag_kind[tag] = kind
        # say() の中で (同期的に) 開始・終了が通知されても取りこぼさないよう、先に記録する
        if kind == TRIVIA:
            self._trivia_tag = tag
        if self._speech.say(resp.message, interrupt=interrupt, tag=tag):
            return True
        self._awaiting_voice.pop(tag, None)
        self._tag_kind.pop(tag, None)
        if kind == TRIVIA and self._trivia_tag == tag:
            self._trivia_tag = None
        return False

    def _show(self, kind: str, resp: MascotResponse, note: NoteExcerpt | None = None) -> None:
        if kind == REPLY:
            self._chat.set_busy(False)
            self._chat.show_status("")
            label = f"{self._lookup_label}を調べました" if self._lookup_label else ""
            self._chat.append_mascot(resp.message, note=label)
        else:
            label = f"雑学「{resp.topic}」" if resp.topic else "雑学"
            shown = resp.message
            if note is not None and note.kind == "wikipedia":
                label += f"　Wikipedia: {note.title}"
                if note.url:  # 出典リンクは表示だけ (読み上げはしない)
                    shown += f"\n\n出典: [Wikipedia「{note.title}」]({note.url})"
            elif note is not None:
                label += f"　ノート: {note.label}"
                self._remember_note(note.path)
            self._chat.append_mascot(shown, note=label)
            self._last_trivia = (resp.message, note)
            if resp.topic:
                self._remember_topic(resp.topic)
        self._avatar.set_expression(resp.expression)

    def _flush_awaiting(self, tag) -> None:
        item = self._awaiting_voice.pop(tag, None)
        if item is not None:
            self._show(*item)

    def _update_stop_button(self) -> None:
        self._chat.set_stop_enabled(self._speaking > 0 or self._trivia_on or bool(self._awaiting_voice))

    @Slot(object)
    def _on_speech_started(self, tag) -> None:
        if self._closed:
            return
        self._flush_awaiting(tag)
        self._speaking += 1
        self._avatar.start_talking()
        self._update_stop_button()
        if self._tag_kind.get(tag) == TRIVIA:
            self._pump_trivia()  # 喋っている間に次の雑学を用意する

    @Slot(object)
    def _on_speech_ended(self, tag) -> None:
        if self._closed:
            return
        self._speaking = max(0, self._speaking - 1)
        if self._speaking == 0:
            self._avatar.stop_talking()
        self._utterance_finished(tag)

    @Slot(object)
    def _on_speech_dropped(self, tag) -> None:
        if self._closed:
            return
        self._flush_awaiting(tag)
        self._utterance_finished(tag)

    @Slot(str, object)
    def _on_speech_error(self, message: str, tag=None) -> None:
        if self._closed:
            return
        not_started = tag in self._awaiting_voice
        self._flush_awaiting(tag)  # 声が出せなくてもセリフは表示する
        # 同じエラーを毎回出さない (テキスト会話は継続)
        if not self._speech_error_shown:
            self._speech_error_shown = True
            self._chat.show_status(f"{message}（テキストのみで会話を続けます）", error=True)
        if not_started:
            # 最初の文から合成できなかった (この発話には on_start / on_end が来ない)
            self._utterance_finished(tag, voiceless=True)

    def _utterance_finished(self, tag, voiceless: bool = False) -> None:
        kind = self._tag_kind.pop(tag, None)
        if kind == REPLY:
            self._end_conversation()
        elif kind == TRIVIA and tag == self._trivia_tag:
            self._trivia_tag = None
            # 声が出なかったときは、読み終える時間を空けてから次へ (API の連打を防ぐ)
            delay = self._trivia_gap_ms
            if voiceless and self._last_trivia:
                delay = reading_time_ms(self._last_trivia[0])
            self._schedule_trivia(delay)
        self._update_stop_button()

    @Slot()
    def stop_speaking(self) -> None:
        """喋るのをやめさせる。雑学 BGM もオフにする。"""
        if self._trivia_on:
            self.set_trivia_mode(False)
        if self._speech is not None:
            self._speech.stop()
        self._avatar.stop_talking()
        self._update_stop_button()

    # ================= 雑学 BGM モード =================
    @Slot(bool)
    def set_trivia_mode(self, on: bool) -> None:
        if self._closed or on == self._trivia_on:
            self._sync_trivia_ui()
            return
        self._trivia_on = on
        self._sync_trivia_ui()
        if on:
            self._chat.show_status("雑学BGMモード: オン（■停止 か Esc で止まります）")
            self._pump_trivia()
        else:
            self._trivia_next = None
            self._trivia_waiting = False
            if self._trivia_tag is not None and self._speech is not None:
                self._speech.stop()
            self._chat.show_status("雑学BGMモード: オフ")
        self._update_stop_button()

    @property
    def trivia_mode(self) -> bool:
        return self._trivia_on

    def _sync_trivia_ui(self) -> None:
        if self._keep_awake is not None:
            (self._keep_awake.on if self._trivia_on and not self._closed else self._keep_awake.off)()
        self._chat.set_trivia_checked(self._trivia_on)
        self._mascot.set_trivia_checked(self._trivia_on)

    def _schedule_trivia(self, delay_ms: int) -> None:
        if not self._trivia_on or self._closed:
            return
        self._trivia_waiting = True
        QTimer.singleShot(delay_ms, self._trivia_timer_fired)

    def _trivia_timer_fired(self) -> None:
        self._trivia_waiting = False
        self._pump_trivia()

    def _pump_trivia(self) -> None:
        """状況に応じて、次の雑学を喋る・取得する。"""
        if not self._trivia_on or self._closed or self._conversation_active:
            return
        if self._trivia_tag is None and not self._trivia_waiting and self._trivia_next is not None:
            (resp, note), self._trivia_next = self._trivia_next, None
            if not self._speak(TRIVIA, resp, interrupt=False, note=note):
                self._show(TRIVIA, resp, note)  # 音声なし: 表示して読み終える頃に次へ
                self._schedule_trivia(reading_time_ms(resp.message))
            return  # 次の取得は、この雑学を喋り始めてから (テーマを既出として伝えるため)
        # 何も喋っていない、または今の雑学を喋り始めた後なら、次の 1 本を先に取得しておく
        current_started = self._trivia_tag is None or self._trivia_tag not in self._awaiting_voice
        if current_started and self._trivia_next is None and not self._trivia_inflight:
            self._trivia_inflight = True
            self._trivia_executor.submit(
                self._trivia_work, list(self._recent_topics), list(self._recent_notes),
                self.effective_trivia_source(),
            )

    def _trivia_work(self, recent: list[str], recent_notes: list[str], source: str) -> None:
        """ワーカースレッド: ネタ (ノート / Wikipedia の記事) を選び、雑学を生成する。"""
        try:
            note = None
            if source == "notes" and self._notes is not None:
                count = len(self._notes.list_notes())
                # 半分くらいのノートを一巡するまでは、同じノートを選ばない
                avoid = recent_notes[-max(1, count // 2):] if count > 1 else []
                note = self._notes.pick(avoid)
            elif source == "wikipedia" and self._wikipedia is not None:
                try:
                    article = self._wikipedia.random_article()
                except LookupError_:
                    article = None
                note = NoteExcerpt.from_wikipedia(article) if article else None
            if note is not None:
                resp = self._model.generate_trivia(recent, note=note)
            else:
                resp = self._model.generate_trivia(recent)
        except Exception as e:  # GeminiError 以外もここで受けてモードを継続させる
            self._trivia_failed.emit(e)
        else:
            self._trivia_ready.emit((resp, note, source))

    @Slot(object)
    def _on_trivia_ready(self, item) -> None:
        self._trivia_inflight = False
        if self._closed or not self._trivia_on:
            return
        resp, note, source = item
        if note is None and source != "ai" and source not in self._source_missing_shown:
            self._source_missing_shown.add(source)
            where = f"ノート（{self._notes.describe()}）" if source == "notes" and self._notes else "Wikipedia の記事"
            self._chat.show_status(f"{where}を取得できなかったため、AI の知識から雑学を話します", error=True)
        self._trivia_next = (resp, note)
        self._pump_trivia()

    # --- 雑学のネタ元 ---
    def available_trivia_sources(self) -> list[str]:
        sources = []
        if self._notes is not None:
            sources.append("notes")
        if self._wikipedia is not None:
            sources.append("wikipedia")
        return sources + ["ai"]

    def effective_trivia_source(self) -> str:
        """設定 (auto 含む) から、実際に使うネタ元を決める。"""
        available = self.available_trivia_sources()
        if self._trivia_source == "auto":
            return "notes" if "notes" in available else "ai"
        return self._trivia_source if self._trivia_source in available else "ai"

    @Slot(str)
    def set_trivia_source(self, source: str) -> None:
        if source not in self.available_trivia_sources() + ["auto"]:
            return
        self._trivia_source = source
        self._memory.set_setting(SETTING_TRIVIA_SOURCE, source)
        self._mascot.set_current_trivia_source(self.effective_trivia_source(), self.available_trivia_sources())
        self._trivia_next = None  # 前のネタ元で用意した雑学は使わない
        self._source_missing_shown.discard(source)
        self._chat.show_status(f"雑学のネタ: {TRIVIA_SOURCE_LABELS[self.effective_trivia_source()]}")

    @Slot(object)
    def _on_trivia_failed(self, error: Exception) -> None:
        self._trivia_inflight = False
        if self._closed or not self._trivia_on:
            return
        if isinstance(error, GeminiConfigError):
            self.set_trivia_mode(False)
            self._chat.show_status(f"雑学BGMを停止しました: {error}", error=True)
            return
        message = str(error) if isinstance(error, GeminiError) else f"予期しないエラー: {type(error).__name__}"
        wait = self._trivia_retry_ms if isinstance(error, GeminiRateLimitError) else self._trivia_retry_ms // 2
        self._chat.show_status(f"雑学の取得に失敗しました（{wait // 1000}秒後に再試行）: {message}", error=True)
        if self._trivia_tag is None:
            self._schedule_trivia(wait)
        else:
            QTimer.singleShot(wait, self._pump_trivia)

    def _load_topics(self) -> list[str]:
        try:
            topics = json.loads(self._memory.get_setting(SETTING_TRIVIA_TOPICS, "[]") or "[]")
        except ValueError:
            return []
        return [t for t in topics if isinstance(t, str)][-MAX_RECENT_TOPICS:]

    def _load_recent_notes(self) -> list[str]:
        try:
            paths = json.loads(self._memory.get_setting(SETTING_TRIVIA_NOTES, "[]") or "[]")
        except ValueError:
            return []
        return [p for p in paths if isinstance(p, str)][-MAX_RECENT_NOTES:]

    def _remember_note(self, path: str) -> None:
        self._recent_notes = ([p for p in self._recent_notes if p != path] + [path])[-MAX_RECENT_NOTES:]
        self._memory.set_setting(SETTING_TRIVIA_NOTES, json.dumps(self._recent_notes, ensure_ascii=False))

    def _remember_topic(self, topic: str) -> None:
        self._recent_topics = [t for t in self._recent_topics if t != topic] + [topic]
        self._recent_topics = self._recent_topics[-MAX_RECENT_TOPICS:]
        self._memory.set_setting(SETTING_TRIVIA_TOPICS, json.dumps(self._recent_topics, ensure_ascii=False))

    # ================= メニュー操作 =================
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

    # ================= 終了 =================
    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._keep_awake is not None:
            self._keep_awake.off()
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._trivia_executor.shutdown(wait=False, cancel_futures=True)
        if self._speech is not None:
            self._speech.shutdown()


def saved_number(memory: Memory, key: str, default: float) -> float:
    """保存済みの数値設定 (メニューで選んだ値) を返す。無い・壊れていれば default。"""
    try:
        return float(memory.get_setting(key, "") or default)
    except ValueError:
        return default


def parse_position(value: str | None) -> QPoint | None:
    if not value:
        return None
    try:
        x, y = (int(v) for v in value.split(","))
    except ValueError:
        return None
    return QPoint(x, y)
