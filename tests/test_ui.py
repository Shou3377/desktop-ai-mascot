"""Qt を offscreen で動かす結合テスト (Gemini / 音声はフェイク)。"""
import time

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from avatar.png_avatar import TALKING, PngAvatar
import json

from core.gemini_client import GeminiConfigError, GeminiRateLimitError
from core.memory import Memory
from core.response import MascotResponse
from ui import controller as controller_module
from ui.chat_window import MAX_LOG_ENTRIES, ChatWindow
from ui.controller import (
    SETTING_ON_TOP, SETTING_POS, SETTING_TRIVIA_TOPICS, MascotController, parse_position,
)
from ui.mascot_window import MascotWindow


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class FakeModel:
    def __init__(self, result, trivia=()):
        self.result = result
        self.calls = []
        self.contexts = []
        self.trivia = list(trivia)  # MascotResponse または Exception を順に返す
        self.trivia_calls = []
        self.trivia_notes = []
        self.context_notes = []

    def generate(self, history, text, context=None, context_note=None):
        self.calls.append((list(history), text))
        self.contexts.append(context)
        self.context_notes.append(context_note)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def generate_trivia(self, recent_topics=(), note=None):
        self.trivia_calls.append(list(recent_topics))
        self.trivia_notes.append(note)
        n = len(self.trivia_calls)
        item = self.trivia.pop(0) if self.trivia else MascotResponse(f"雑学その{n}です。", "happy", topic=f"テーマ{n}")
        if isinstance(item, Exception):
            raise item
        return item


class FakeSpeech:
    """auto=True なら say() 直後に再生開始・終了を通知する。

    auto=False のときは start(tag) / end(tag) をテストから呼んで進める。
    stop() は本物同様、開始済みなら on_end、未開始なら on_dropped を通知する。
    """

    def __init__(self, auto=True):
        self.said = []
        self.tags = []
        self.closed = False
        self.auto = auto
        self.callbacks = None
        self.active = {}  # tag → started
        self.stops = 0

    def say(self, text, interrupt=True, tag=None):
        if interrupt:
            self.stop()
        self.said.append(text)
        self.tags.append(tag)
        self.active[tag] = False
        if self.auto and self.callbacks:
            self.start(tag)
            self.end(tag)
        return True

    def start(self, tag):
        self.active[tag] = True
        self.callbacks["on_start"](tag)

    def end(self, tag):
        self.active.pop(tag, None)
        self.callbacks["on_end"](tag)

    def stop(self):
        self.stops += 1
        active, self.active = self.active, {}
        for tag, started in active.items():
            self.callbacks["on_end" if started else "on_dropped"](tag)

    def shutdown(self):
        self.closed = True


@pytest.fixture
def env(qapp, persona, tmp_path):
    def build(result, confirm=lambda *a: True, send_delay_ms=0, read_delay_ms=0, auto_speech=True,
              trivia=(), trivia_gap_ms=0, trivia_retry_ms=1000, with_speech=True, notes=None,
              keep_awake=None):
        memory = Memory(tmp_path / "t.db")
        avatar = PngAvatar(tmp_path / "no_assets", persona.expressions, persona.default_expression)
        mascot = MascotWindow(avatar.widget)
        chat = ChatWindow(persona.name)
        model = FakeModel(result, trivia)
        speech = FakeSpeech(auto=auto_speech)
        ctrl = MascotController(persona, model, memory, avatar, mascot, chat,
                                speech=speech if with_speech else None,
                                confirm=confirm, send_delay_ms=send_delay_ms,
                                read_delay_ms=read_delay_ms, trivia_gap_ms=trivia_gap_ms,
                                trivia_retry_ms=trivia_retry_ms, notes=notes, keep_awake=keep_awake)
        speech.callbacks = ctrl.speech_callbacks()
        return ctrl, memory, avatar, mascot, chat, model, speech

    return build


def test_avatar_placeholder_expression_and_talking(qapp, persona, tmp_path):
    a = PngAvatar(tmp_path, persona.expressions, "normal", mouth_interval_ms=10)
    assert set(a.placeholder_used) == {"normal", "happy", "sad", TALKING}
    assert not a.widget.pixmap().isNull()
    a.set_expression("happy")
    assert a.expression == "happy"
    a.set_expression("unknown")
    assert a.expression == "normal"
    a.set_expression(TALKING)  # 口パク用画像は表情として選べない
    assert a.expression == "normal"
    a.start_talking()
    assert a.is_talking and a.current_frame == TALKING
    frames = set()
    wait_until(lambda: frames.add(a.current_frame) or len(frames) == 2, 1.0)
    assert frames == {TALKING, "normal"}
    a.stop_talking()
    assert not a.is_talking and a.current_frame == "normal"


def test_avatar_loads_real_png(qapp, persona, tmp_path):
    from PySide6.QtGui import QPixmap, Qt

    pm = QPixmap(50, 60)
    pm.fill(Qt.GlobalColor.red)
    assert pm.save(str(tmp_path / "happy.png"))
    a = PngAvatar(tmp_path, persona.expressions, "normal")
    assert "happy" not in a.placeholder_used
    a.set_expression("happy")
    assert a.widget.width() == 50 and a.widget.height() == 60


def test_successful_conversation(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("こんにちは！", "happy"))
    memory.add_message("user", "昔の話")
    chat.message_submitted.emit("やあ")
    assert chat.busy
    assert wait_until(lambda: not chat.busy)
    assert avatar.expression == "happy"
    assert speech.said == ["こんにちは！"]
    assert [t.text for t in model.calls[0][0]] == ["昔の話"]  # 今回の発言は履歴に重複させない
    assert model.calls[0][1] == "やあ"
    assert [(t.role, t.text) for t in memory.recent_turns(10)][-2:] == [("user", "やあ"), ("model", "こんにちは！")]
    assert "こんにちは！" in chat.log.toPlainText()
    ctrl.shutdown()
    assert speech.closed


def test_error_is_shown_and_ui_recovers(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(GeminiRateLimitError("レート制限です"))
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: not chat.busy)
    assert "レート制限" in chat.status.text()
    assert avatar.expression == "sad"
    assert speech.said == []
    ctrl.shutdown()


def test_unexpected_exception_does_not_crash(env):
    ctrl, *_rest = env(ValueError("boom"))
    chat = _rest[3]
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: not chat.busy)
    assert "予期しない" in chat.status.text()
    ctrl.shutdown()


def test_speech_error_keeps_text_conversation(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"))
    cb = ctrl.speech_callbacks()
    cb["on_start"](None)
    cb["on_error"]("音声の再生に失敗しました", None)  # 再生失敗の後には必ず on_end が来る
    cb["on_end"](None)
    assert wait_until(lambda: "再生に失敗" in chat.status.text())
    assert not avatar.is_talking
    ctrl.shutdown()


def test_speech_callbacks_drive_lip_sync(env):
    ctrl, memory, avatar, *_ = env(MascotResponse("x", "normal"))
    cb = ctrl.speech_callbacks()
    cb["on_start"](None)
    assert wait_until(lambda: avatar.is_talking)
    cb["on_end"](None)
    assert wait_until(lambda: not avatar.is_talking)
    ctrl.shutdown()


def test_clear_history_requires_confirmation(env):
    ctrl, memory, avatar, mascot, chat, *_ = env(MascotResponse("x", "normal"), confirm=lambda *a: False)
    memory.add_message("user", "a")
    mascot.clear_history_requested.emit()
    assert memory.count_messages() == 1
    ctrl._confirm = lambda *a: True
    mascot.clear_history_requested.emit()
    assert memory.count_messages() == 0
    ctrl.shutdown()


def test_settings_are_saved(env):
    ctrl, memory, avatar, mascot, *_ = env(MascotResponse("x", "normal"))
    mascot.set_always_on_top(False)
    assert memory.get_setting(SETTING_ON_TOP) == "0"
    assert not mascot.is_always_on_top()
    mascot.moved.emit(QPoint(12, 34))
    assert parse_position(memory.get_setting(SETTING_POS)) == QPoint(12, 34)
    ctrl.shutdown()


def test_menu_has_quit_action(env):
    ctrl, memory, avatar, mascot, *_ = env(MascotResponse("x", "normal"))
    texts = [a.text() for a in mascot.build_menu().actions()]
    assert "終了" in texts and "会話履歴を削除…" in texts
    ctrl.shutdown()


def test_parse_position():
    assert parse_position("1,2") == QPoint(1, 2)
    assert parse_position("bad") is None
    assert parse_position(None) is None


def test_send_delay_holds_fast_reply_until_user_message_shown(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("返事だよ", "happy"), send_delay_ms=400)
    chat.input.setText("やあ")
    chat.input.returnPressed.emit()
    assert wait_until(lambda: model.calls, 1.0)  # AI への問い合わせは即座に開始
    wait_until(lambda: False, 0.1)  # 返事が届くまで少し待つ
    # 演出中: 入力欄に文字が残り編集不可、ログにはまだ何も出ない、返事も保留
    assert chat.input.text() == "やあ" and chat.input.isReadOnly()
    assert chat.status.text() == "送信中…"
    assert chat.log.toPlainText() == ""
    assert speech.said == [] and chat.busy
    assert wait_until(lambda: not chat.busy, 2.0)
    log = chat.log.toPlainText()
    assert log.index("やあ") < log.index("返事だよ")
    assert chat.input.text() == "" and not chat.input.isReadOnly()
    assert speech.said == ["返事だよ"] and avatar.expression == "happy"
    ctrl.shutdown()


def test_read_receipt_stage(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("返事だよ", "happy"), send_delay_ms=200, read_delay_ms=400)
    chat.message_submitted.emit("やあ")
    # 段階 2: 発言は表示済み・まだ既読なし・返事は保留
    assert wait_until(lambda: "やあ" in chat.log.toPlainText(), 1.0)
    log = chat.log.toPlainText()
    assert "既読" not in log and "返事だよ" not in log
    assert speech.said == [] and chat.busy
    # 段階 3: 既読が付いた後に返事
    assert wait_until(lambda: not chat.busy, 2.0)
    log = chat.log.toPlainText()
    assert log.index("やあ") < log.index("既読") < log.index("返事だよ")
    assert log.count("既読") == 1
    assert speech.said == ["返事だよ"]
    ctrl.shutdown()


def test_history_and_clear_have_no_read_marks(env):
    ctrl, memory, avatar, mascot, chat, *_ = env(MascotResponse("x", "normal"))
    memory.add_message("user", "昔の発言")
    memory.add_message("model", "昔の返事")
    ctrl.load_history_into_chat()
    assert "昔の発言" in chat.log.toPlainText() and "既読" not in chat.log.toPlainText()
    chat.clear_log()
    chat.append_mascot("新しい")
    assert "昔の発言" not in chat.log.toPlainText()
    ctrl.shutdown()


def test_send_delay_holds_error_too(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(GeminiRateLimitError("レート制限です"), send_delay_ms=300)
    chat.message_submitted.emit("やあ")
    wait_until(lambda: False, 0.1)
    assert chat.status.text() == "送信中…"
    assert wait_until(lambda: not chat.busy, 2.0)
    assert "やあ" in chat.log.toPlainText()
    assert "レート制限" in chat.status.text()
    ctrl.shutdown()


def test_slow_reply_shows_thinking_after_delay(env):
    import threading

    gate = threading.Event()

    class SlowModel(FakeModel):
        def generate(self, history, text, context=None):
            gate.wait(3)
            return MascotResponse("遅れてごめん", "normal")

    ctrl, memory, avatar, mascot, chat, model, speech = env(None, send_delay_ms=100)
    ctrl._model = SlowModel(None)
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: "考え中" in chat.status.text(), 1.0)
    assert "やあ" in chat.log.toPlainText() and chat.busy
    gate.set()
    assert wait_until(lambda: not chat.busy, 2.0)
    assert "遅れてごめん" in chat.log.toPlainText()
    ctrl.shutdown()


def test_submit_ignored_while_sending(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), send_delay_ms=300)
    chat.message_submitted.emit("1回目")
    chat.message_submitted.emit("2回目")
    assert wait_until(lambda: not chat.busy, 2.0)
    assert [c[1] for c in model.calls] == ["1回目"]
    ctrl.shutdown()


def test_reply_text_appears_when_voice_starts(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("今しゃべるよ", "happy"), auto_speech=False)
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: speech.said, 2.0)
    wait_until(lambda: False, 0.1)
    # 音声合成中: セリフはまだ出さず、送信もロックしたまま
    assert "今しゃべるよ" not in chat.log.toPlainText()
    assert chat.busy and avatar.expression == "normal"
    speech.callbacks["on_start"](speech.tags[0])
    assert wait_until(lambda: "今しゃべるよ" in chat.log.toPlainText(), 1.0)
    assert avatar.is_talking and avatar.expression == "happy" and not chat.busy
    speech.callbacks["on_end"](speech.tags[0])
    assert wait_until(lambda: not avatar.is_talking, 1.0)
    ctrl.shutdown()


def test_reply_text_shown_when_synthesis_fails(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("声なしで", "normal"), auto_speech=False)
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: speech.said, 2.0)
    speech.callbacks["on_error"]("VOICEVOX Engine に接続できません。", speech.tags[0])
    assert wait_until(lambda: "声なしで" in chat.log.toPlainText(), 1.0)
    assert not chat.busy and "VOICEVOX" in chat.status.text()
    ctrl.shutdown()


def test_reply_text_shown_when_voice_dropped(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("破棄された", "normal"), auto_speech=False)
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: speech.said, 2.0)
    speech.callbacks["on_dropped"](speech.tags[0])
    assert wait_until(lambda: "破棄された" in chat.log.toPlainText(), 1.0)
    assert not chat.busy
    ctrl.shutdown()


def test_reply_shown_immediately_without_speech(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("すぐ出る", "happy"))
    ctrl.attach_speech(None)
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: "すぐ出る" in chat.log.toPlainText(), 2.0)
    assert not chat.busy
    ctrl.shutdown()



# ================= 長文 / Markdown / 停止 =================

def test_markdown_reply_is_rendered(env):
    md = "# 動的計画法\n\n- **メモ化**\n- ボトムアップ\n\n```python\ndp = [0] * 10\n```"
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse(md, "happy"))
    chat.message_submitted.emit("動的計画法を説明して")
    assert wait_until(lambda: "動的計画法" in chat.log.toPlainText() and not chat.busy)
    plain = chat.log.toPlainText()
    assert "#" not in plain and "**" not in plain and "```" not in plain
    assert "メモ化" in plain and "dp = [0] * 10" in plain
    assert "<li" in chat.log.toHtml()
    assert speech.said == [md]  # 読み上げ用の整形は SpeechQueue 側で行う
    ctrl.shutdown()


def test_user_text_is_not_markdown(qapp):
    chat = ChatWindow("テスト")
    chat.append_user("# これは見出しではない **太字でもない**")
    assert "# これは見出しではない **太字でもない**" in chat.log.toPlainText()


def test_chat_log_is_capped(qapp):
    chat = ChatWindow("テスト")
    for i in range(MAX_LOG_ENTRIES + 20):
        chat.append_mascot(f"m{i}")
    assert len(chat._entries) == MAX_LOG_ENTRIES
    assert "m0\n" not in chat.log.toPlainText() and f"m{MAX_LOG_ENTRIES + 19}" in chat.log.toPlainText()


def test_new_message_interrupts_long_speech(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("長い説明。" * 30, "normal"), auto_speech=False)
    chat.message_submitted.emit("説明して")
    assert wait_until(lambda: speech.said, 2.0)
    speech.start(speech.tags[0])
    assert wait_until(lambda: chat.stop_button.isEnabled() and not chat.busy, 1.0)
    model.result = MascotResponse("はい。", "normal")
    chat.message_submitted.emit("やっぱりいいや")
    assert wait_until(lambda: len(speech.said) == 2, 2.0)
    assert speech.stops >= 1 and speech.tags[0] not in speech.active
    ctrl.shutdown()


def test_stop_button_and_escape(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("長い説明。" * 30, "normal"), auto_speech=False)
    chat.message_submitted.emit("説明して")
    assert wait_until(lambda: speech.said, 2.0)
    speech.start(speech.tags[0])
    assert wait_until(lambda: avatar.is_talking and chat.stop_button.isEnabled(), 1.0)
    chat.stop_button.click()
    assert wait_until(lambda: not avatar.is_talking, 1.0)
    assert not speech.active and not chat.stop_button.isEnabled()
    before = speech.stops
    chat.stop_requested.emit()  # Esc と同じシグナル
    assert speech.stops == before + 1
    ctrl.shutdown()


def test_stop_before_voice_starts_still_shows_text(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("まだ喋ってない", "normal"), auto_speech=False)
    chat.message_submitted.emit("やあ")
    assert wait_until(lambda: speech.said, 2.0)
    mascot.stop_requested.emit()  # 右クリックメニューの「黙らせる」
    assert wait_until(lambda: "まだ喋ってない" in chat.log.toPlainText() and not chat.busy, 1.0)
    ctrl.shutdown()


# ================= 雑学 BGM モード =================

def test_trivia_mode_speaks_continuously(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), auto_speech=False)
    chat.trivia_button.click()
    assert ctrl.trivia_mode and mascot._trivia_action.isChecked()
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    assert speech.said[0] == "雑学その1です。"
    assert "雑学その1" not in chat.log.toPlainText()  # 声が出るまで表示しない
    speech.start(speech.tags[0])
    assert wait_until(lambda: "雑学その1" in chat.log.toPlainText(), 1.0)
    assert "テーマ1" in chat.log.toPlainText()
    assert wait_until(lambda: len(model.trivia_calls) == 2, 2.0)  # 喋っている間に次を取得
    assert model.trivia_calls[1] == ["テーマ1"]  # 既出テーマを伝える
    assert len(speech.said) == 1  # 次は今の雑学が終わってから
    speech.end(speech.tags[0])
    assert wait_until(lambda: len(speech.said) == 2, 2.0)
    assert speech.said[1] == "雑学その2です。"
    assert json.loads(memory.get_setting(SETTING_TRIVIA_TOPICS)) == ["テーマ1"]
    ctrl.shutdown()


def test_trivia_pauses_for_conversation_and_resumes(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("返事だよ", "normal"), auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    speech.start(speech.tags[0])
    assert wait_until(lambda: "雑学その1" in chat.log.toPlainText(), 1.0)
    wait_until(lambda: len(model.trivia_calls) == 2, 1.0)
    chat.message_submitted.emit("今の話もっと教えて")
    assert wait_until(lambda: "返事だよ" in speech.said, 2.0)
    assert speech.tags[0] not in speech.active  # 雑学は遮られた
    assert model.contexts[-1] == "雑学その1です。"  # 直前の雑学を文脈として渡す
    reply_tag = speech.tags[speech.said.index("返事だよ")]
    wait_until(lambda: False, 0.1)
    assert len(speech.said) == 2  # 返事を喋り終えるまで雑学は再開しない
    speech.start(reply_tag)
    speech.end(reply_tag)
    assert wait_until(lambda: len(speech.said) == 3, 2.0)  # 雑学が再開
    ctrl.shutdown()


def test_trivia_off_stops_current_trivia(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    speech.start(speech.tags[0])
    mascot._trivia_action.trigger()  # メニューからオフ
    assert wait_until(lambda: not ctrl.trivia_mode, 1.0)
    assert not speech.active and not chat.trivia_button.isChecked()
    wait_until(lambda: False, 0.2)
    assert len(speech.said) == 1
    ctrl.shutdown()


def test_stop_turns_trivia_off(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    speech.start(speech.tags[0])
    chat.stop_requested.emit()
    assert not ctrl.trivia_mode and not speech.active
    ctrl.shutdown()


def test_trivia_rate_limit_retries(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("x", "normal"), auto_speech=False,
        trivia=[GeminiRateLimitError("レート制限です")], trivia_retry_ms=1000)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: "再試行" in chat.status.text(), 2.0)
    assert speech.said == [] and ctrl.trivia_mode
    assert wait_until(lambda: len(speech.said) == 1, 3.0)  # 待ってから再取得して喋る
    ctrl.shutdown()


def test_trivia_config_error_turns_mode_off(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("x", "normal"), trivia=[GeminiConfigError("GEMINI_API_KEY が設定されていません。")])
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: not ctrl.trivia_mode, 2.0)
    assert "GEMINI_API_KEY" in chat.status.text()
    ctrl.shutdown()


def test_trivia_uses_saved_topics(env, tmp_path):
    ctrl, memory, *_ = env(MascotResponse("x", "normal"))
    ctrl.shutdown()
    memory.set_setting(SETTING_TRIVIA_TOPICS, json.dumps(["古いテーマ"], ensure_ascii=False))
    memory.close()
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: model.trivia_calls, 2.0)
    assert model.trivia_calls[0] == ["古いテーマ"]
    ctrl.shutdown()


def test_trivia_without_voice_waits_reading_time(env, monkeypatch):
    monkeypatch.setattr(controller_module, "reading_time_ms", lambda text: 300)
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), with_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: "雑学その1" in chat.log.toPlainText(), 2.0)
    wait_until(lambda: False, 0.1)
    assert "雑学その2" not in chat.log.toPlainText()  # 読み終える時間は空ける
    assert wait_until(lambda: "雑学その2" in chat.log.toPlainText(), 2.0)
    ctrl.set_trivia_mode(False)
    ctrl.shutdown()


def test_trivia_voice_failure_does_not_spam_api(env, monkeypatch):
    monkeypatch.setattr(controller_module, "reading_time_ms", lambda text: 400)
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    speech.active.pop(speech.tags[0])
    speech.callbacks["on_error"]("VOICEVOX Engine に接続できません。", speech.tags[0])
    assert wait_until(lambda: "雑学その1" in chat.log.toPlainText(), 1.0)
    wait_until(lambda: False, 0.15)
    assert len(speech.said) == 1  # すぐには次へ行かない
    assert wait_until(lambda: len(speech.said) == 2, 2.0)
    ctrl.set_trivia_mode(False)
    ctrl.shutdown()


def test_heading_without_newline_is_fixed(qapp):
    from ui.chat_window import markdown_to_html

    html_text = markdown_to_html("説明するね。## 動的計画法とは\n\n本文です。")
    doc_text = ChatWindow("テスト")
    doc_text.append_mascot("説明するね。## 動的計画法とは\n\n本文です。")
    assert "##" not in doc_text.log.toPlainText()
    assert "<h2" in html_text or "font-size" in html_text


# ================= ノートを根拠にした雑学 =================

def _make_notes(tmp_path, names):
    from core.notes import NoteLibrary

    root = tmp_path / "notes"
    for rel in names:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# {p.stem}\n" + f"{p.stem}についてのノート本文です。" * 10, encoding="utf-8")
    return NoteLibrary(root)


def test_trivia_is_based_on_notes(env, tmp_path):
    from ui.controller import SETTING_TRIVIA_NOTES

    lib = _make_notes(tmp_path, ["02-暗号/PKI.md"])
    ctrl, memory, avatar, mascot, chat, model, speech = env(
        MascotResponse("返事", "normal"), auto_speech=False, notes=lib)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    note = model.trivia_notes[0]
    assert note is not None and note.path == "02-暗号/PKI.md" and "PKIについて" in note.text
    speech.start(speech.tags[0])
    assert wait_until(lambda: "ノート: 02-暗号/PKI" in chat.log.toPlainText(), 1.0)
    assert json.loads(memory.get_setting(SETTING_TRIVIA_NOTES)) == ["02-暗号/PKI.md"]
    # 雑学の後の質問には、根拠ノートも文脈として渡す
    chat.message_submitted.emit("今の話もっと詳しく")
    assert wait_until(lambda: model.calls, 2.0)
    assert model.contexts[-1] == "雑学その1です。"
    assert model.context_notes[-1].path == "02-暗号/PKI.md"
    ctrl.shutdown()


def test_trivia_rotates_through_notes(env, tmp_path):
    lib = _make_notes(tmp_path, ["a.md", "b.md", "c.md", "d.md"])
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), notes=lib)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(model.trivia_notes) >= 3, 3.0)
    ctrl.set_trivia_mode(False)
    paths = [n.path for n in model.trivia_notes[:3]]
    # 直近 (ノート数の半分) に使ったノートは連続して選ばれない
    assert paths[0] != paths[1] and paths[1] != paths[2]
    ctrl.shutdown()


def test_trivia_falls_back_when_no_notes(env, tmp_path):
    from core.notes import NoteLibrary

    lib = NoteLibrary(tmp_path / "empty")
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), auto_speech=False, notes=lib)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    assert model.trivia_notes == [None]
    assert "を取得できなかったため" in chat.status.text()
    ctrl.shutdown()


# ================= 読み上げ速度・サイズ =================

class FakeSynth:
    def __init__(self, speed=1.0):
        self._speed = speed

    @property
    def speed(self):
        return self._speed

    @speed.setter
    def speed(self, v):
        self._speed = max(0.5, min(2.0, v))

    pitch = 0.0


def test_avatar_height_scaling(qapp, persona, tmp_path):
    from PySide6.QtGui import QPixmap, Qt as QtGui_Qt

    pm = QPixmap(400, 800)
    pm.fill(QtGui_Qt.GlobalColor.red)
    pm.save(str(tmp_path / "normal.png"))
    a = PngAvatar(tmp_path, persona.expressions, "normal")
    assert (a.widget.width(), a.widget.height()) == (400, 800)  # 原寸
    a.set_height(300)
    assert a.height == 300 and (a.widget.width(), a.widget.height()) == (150, 300)  # 縦横比を保つ
    a.set_expression("happy")  # 仮画像も同じ高さで描き直す
    assert a.widget.height() == 300
    a.start_talking()
    assert a.widget.height() == 300
    a.stop_talking()
    a.set_height(None)
    assert a.height is None and a.widget.height() == 220  # 仮画像の原寸
    a.set_height(5)
    assert a.height == 50  # 下限
    assert PngAvatar(tmp_path, persona.expressions, "normal", height=200).widget.height() == 200


def test_size_menu_changes_avatar_and_is_saved(env):
    from ui.controller import SETTING_HEIGHT

    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"))
    menu = mascot.build_menu()
    size_menu = next(a.menu() for a in menu.actions() if a.text() == "サイズ")
    action = next(a for a in size_menu.actions() if a.text() == "高さ 150px")
    action.trigger()
    assert avatar.height == 150 and avatar.widget.height() == 150
    assert memory.get_setting(SETTING_HEIGHT) == "150"
    menu = mascot.build_menu()
    size_menu = next(a.menu() for a in menu.actions() if a.text() == "サイズ")
    assert next(a for a in size_menu.actions() if a.isChecked()).text() == "高さ 150px"
    next(a for a in size_menu.actions() if a.text() == "原寸").trigger()
    assert avatar.height is None and memory.get_setting(SETTING_HEIGHT) == "0"
    ctrl.shutdown()


def test_resize_keeps_feet_position(env):
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"))
    mascot.show()
    mascot.move(500, 300)
    before = mascot.frameGeometry()
    ctrl.set_avatar_height(110)
    after = mascot.frameGeometry()
    assert abs(after.bottom() - before.bottom()) <= 1
    assert abs(after.center().x() - before.center().x()) <= 1
    assert after.height() < before.height()
    mascot.hide()
    ctrl.shutdown()


def test_speed_menu(env):
    from ui.controller import SETTING_SPEED

    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"))
    menu_titles = [a.text() for a in mascot.build_menu().actions()]
    assert "読み上げ速度" not in menu_titles  # 合成器が無い (音声無効) ときは出さない
    synth = FakeSynth(1.3)
    ctrl.attach_speech(speech, synthesizer=synth)
    speed_menu = next(a.menu() for a in mascot.build_menu().actions() if a.text() == "読み上げ速度")
    labels = [a.text() for a in speed_menu.actions()]
    assert "1.3 倍" in labels and "1 倍（標準）" in labels  # .env の値もプリセットに加わる
    assert next(a for a in speed_menu.actions() if a.isChecked()).text() == "1.3 倍"
    next(a for a in speed_menu.actions() if a.text() == "1.6 倍").trigger()
    assert synth.speed == 1.6 and memory.get_setting(SETTING_SPEED) == "1.6"
    assert "1.6" in chat.status.text()
    ctrl.shutdown()


def test_saved_number(tmp_path):
    from ui.controller import saved_number

    m = Memory(tmp_path / "s.db")
    assert saved_number(m, "k", 1.0) == 1.0
    m.set_setting("k", "1.4")
    assert saved_number(m, "k", 1.0) == 1.4
    m.set_setting("k", "broken")
    assert saved_number(m, "k", 2.0) == 2.0
    m.close()


def test_talking_image_is_shown_continuously_by_default(qapp, persona, tmp_path):
    a = PngAvatar(tmp_path, persona.expressions, "normal")
    a.set_expression("happy")
    a.start_talking()
    frames = set()
    wait_until(lambda: frames.add(a.current_frame) or False, 0.4)
    assert frames == {TALKING}  # 交互に切り替わらない
    a.stop_talking()
    assert a.current_frame == "happy"


# ================= インターネットでの調べもの =================

class LookupModel(FakeModel):
    """allow_lookup=True のとき、最初は調べものを求める。"""

    def __init__(self, first, final):
        super().__init__(final)
        self.first = first
        self.kwargs = []

    def generate(self, history, text, context=None, context_note=None, allow_lookup=False, lookup_result=None):
        self.kwargs.append({"allow_lookup": allow_lookup, "lookup_result": lookup_result})
        if allow_lookup and lookup_result is None and self.first is not None:
            return self.first
        return super().generate(history, text, context, context_note)


class FakeWeb:
    def __init__(self, delay=0.0):
        self.requests = []
        self.delay = delay

    def run(self, request):
        from core.lookup import LookupResult

        self.requests.append(request)
        time.sleep(self.delay)
        return LookupResult(request, f"結果:{request.query}")


def _env_with_web(env, model, web, **kw):
    ctrl, memory, avatar, mascot, chat, _, speech = env(MascotResponse("unused", "normal"), **kw)
    ctrl._model = model
    ctrl._web = web
    return ctrl, memory, chat, speech


def test_lookup_then_answer(env):
    from core.lookup import LookupRequest

    model = LookupModel(
        MascotResponse("ちょっと調べてみるね", "normal", lookup=LookupRequest("wikipedia", "動的計画法")),
        MascotResponse("動的計画法は**部分問題**の答えを再利用する方法だよ。", "happy"),
    )
    web = FakeWeb(delay=0.3)
    ctrl, memory, chat, speech = _env_with_web(env, model, web)
    chat.message_submitted.emit("動的計画法ってWikipediaだと何て書いてある？")
    assert wait_until(lambda: "を調べています" in chat.status.text(), 2.0)
    assert "Wikipediaで「動的計画法」" in chat.status.text()
    assert wait_until(lambda: not chat.busy, 3.0)
    assert web.requests == [LookupRequest("wikipedia", "動的計画法")]
    assert model.kwargs[0]["allow_lookup"] is True
    assert model.kwargs[1]["lookup_result"].text == "結果:動的計画法"
    log = chat.log.toPlainText()
    assert "部分問題" in log and "ちょっと調べてみるね" not in log  # 途中の一言は出さない
    assert "Wikipediaで「動的計画法」を調べました" in log
    assert speech.said == ["動的計画法は**部分問題**の答えを再利用する方法だよ。"]
    assert memory.recent_turns(2)[-1].text.startswith("動的計画法は")
    ctrl.shutdown()


def test_normal_chat_does_not_lookup(env):
    model = LookupModel(None, MascotResponse("やっほー", "happy"))
    web = FakeWeb()
    ctrl, memory, chat, speech = _env_with_web(env, model, web)
    chat.message_submitted.emit("こんにちは")
    assert wait_until(lambda: not chat.busy, 2.0)
    assert web.requests == [] and len(model.kwargs) == 1  # 雑談は 1 回の問い合わせだけ
    assert "調べました" not in chat.log.toPlainText()
    ctrl.shutdown()


def test_lookup_disabled_never_offers_lookup(env):
    model = LookupModel(None, MascotResponse("やっほー", "happy"))
    ctrl, memory, chat, speech = _env_with_web(env, model, None)
    chat.message_submitted.emit("HN見て")
    assert wait_until(lambda: not chat.busy, 2.0)
    assert model.kwargs == [{"allow_lookup": False, "lookup_result": None}]
    ctrl.shutdown()


def test_lookup_status_waits_for_read_receipt(env):
    from core.lookup import LookupRequest

    model = LookupModel(
        MascotResponse("見てくるね", "normal", lookup=LookupRequest("hackernews_top")),
        MascotResponse("今日の HN だよ", "happy"),
    )
    ctrl, memory, chat, speech = _env_with_web(env, model, FakeWeb(delay=0.8), send_delay_ms=300, read_delay_ms=100)
    chat.message_submitted.emit("HNで話題のは？")
    wait_until(lambda: False, 0.15)
    assert chat.status.text() == "送信中…"  # 演出中は上書きしない
    assert wait_until(lambda: "Hacker News のトップ記事を調べています" in chat.status.text(), 2.0)
    assert wait_until(lambda: not chat.busy, 3.0)
    ctrl.shutdown()


def test_links_open_only_http(qapp, monkeypatch):
    from PySide6.QtCore import QUrl

    from ui import chat_window

    opened = []
    monkeypatch.setattr(chat_window.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    chat = ChatWindow("テスト")
    chat.log.anchorClicked.emit(QUrl("https://news.ycombinator.com/item?id=1"))
    chat.log.anchorClicked.emit(QUrl("file:///C:/Windows/System32/cmd.exe"))
    chat.log.anchorClicked.emit(QUrl("javascript:alert(1)"))
    assert opened == ["https://news.ycombinator.com/item?id=1"]


def test_line_breaks_are_displayed(qapp):
    chat = ChatWindow("テスト")
    chat.append_mascot("1行目\n2行目\n\n3段落目<br>まだ続く\n\n| a | b |\n|---|---|\n| x<br>y | z |")
    plain = chat.log.toPlainText()
    assert "1行目\n2行目" in plain  # 1 回の改行がつながらない
    assert "3段落目\nまだ続く" in plain  # <br> 以降が消えない
    assert "x\ny" in plain and "<br>" not in plain


# ================= 雑学のネタ元 (Wikipedia ランダム記事) =================

class FakeWikipedia:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def random_article(self):
        from integrations.http import LookupError_

        self.calls += 1
        if self.fail:
            raise LookupError_("接続できません")
        return {"title": f"記事{self.calls}", "url": f"https://ja.wikipedia.org/wiki/A{self.calls}",
                "text": "とても面白い記事の本文です。" * 20}


def _env_with_sources(env, tmp_path, *, notes=False, wikipedia=None, source="auto", **kw):
    lib = _make_notes(tmp_path, ["a.md"]) if notes else None
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), notes=lib, **kw)
    # コンストラクタ引数で渡すのと同じ状態にする
    ctrl._wikipedia = wikipedia
    ctrl._trivia_source = source
    mascot.set_current_trivia_source(ctrl.effective_trivia_source(), ctrl.available_trivia_sources())
    return ctrl, memory, mascot, chat, model, speech


def test_effective_trivia_source(env, tmp_path):
    ctrl, *_ = _env_with_sources(env, tmp_path, notes=True, wikipedia=FakeWikipedia())
    assert ctrl.available_trivia_sources() == ["notes", "wikipedia", "ai"]
    assert ctrl.effective_trivia_source() == "notes"  # auto はノート優先
    ctrl._trivia_source = "wikipedia"
    assert ctrl.effective_trivia_source() == "wikipedia"
    ctrl.shutdown()
    ctrl, *_ = _env_with_sources(env, tmp_path / "2", notes=False, wikipedia=None, source="notes")
    assert ctrl.available_trivia_sources() == ["ai"]
    assert ctrl.effective_trivia_source() == "ai"  # 使えないネタ元は AI にフォールバック
    ctrl.shutdown()


def test_trivia_from_random_wikipedia(env, tmp_path):
    wiki = FakeWikipedia()
    ctrl, memory, mascot, chat, model, speech = _env_with_sources(
        env, tmp_path, notes=True, wikipedia=wiki, source="wikipedia", auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    note = model.trivia_notes[0]
    assert note.kind == "wikipedia" and note.title == "記事1" and note.url.endswith("/A1")
    assert speech.said[0] == "雑学その1です。"  # 出典リンクは読み上げない
    speech.start(speech.tags[0])
    assert wait_until(lambda: "Wikipedia: 記事1" in chat.log.toPlainText(), 1.0)
    assert 'href="https://ja.wikipedia.org/wiki/A1"' in chat.log.toHtml()  # 出典リンクを表示
    # Wikipedia の記事はノートの使用履歴に入れない
    from ui.controller import SETTING_TRIVIA_NOTES
    assert memory.get_setting(SETTING_TRIVIA_NOTES) is None
    # 直後の質問には記事の抜粋を文脈として渡す
    chat.message_submitted.emit("もっと詳しく")
    assert wait_until(lambda: model.calls, 2.0)
    assert model.context_notes[-1].kind == "wikipedia"
    ctrl.shutdown()


def test_wikipedia_failure_falls_back_to_ai(env, tmp_path):
    ctrl, memory, mascot, chat, model, speech = _env_with_sources(
        env, tmp_path, wikipedia=FakeWikipedia(fail=True), source="wikipedia", auto_speech=False)
    ctrl.set_trivia_mode(True)
    assert wait_until(lambda: len(speech.said) == 1, 2.0)
    assert model.trivia_notes == [None]
    assert "Wikipedia の記事を取得できなかった" in chat.status.text()
    ctrl.shutdown()


def test_trivia_source_menu(env, tmp_path):
    from ui.controller import SETTING_TRIVIA_SOURCE

    ctrl, memory, mascot, chat, model, speech = _env_with_sources(env, tmp_path, notes=True, wikipedia=FakeWikipedia())
    sub = next(a.menu() for a in mascot.build_menu().actions() if a.text() == "雑学のネタ")
    labels = [a.text() for a in sub.actions()]
    assert labels == ["ノート", "Wikipedia（ランダムな記事）", "AI の知識"]
    assert next(a for a in sub.actions() if a.isChecked()).text() == "ノート"
    next(a for a in sub.actions() if a.text().startswith("Wikipedia")).trigger()
    assert ctrl.effective_trivia_source() == "wikipedia"
    assert memory.get_setting(SETTING_TRIVIA_SOURCE) == "wikipedia"
    assert "Wikipedia" in chat.status.text()
    sub = next(a.menu() for a in mascot.build_menu().actions() if a.text() == "雑学のネタ")
    assert next(a for a in sub.actions() if a.isChecked()).text().startswith("Wikipedia")
    ctrl.shutdown()


def test_pitch_menu(env):
    from ui.controller import SETTING_PITCH

    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"))
    assert "声の高さ" not in [a.text() for a in mascot.build_menu().actions()]  # 音声無効なら出さない
    synth = FakeSynth()
    ctrl.attach_speech(speech, synthesizer=synth)
    pitch_menu = next(a.menu() for a in mascot.build_menu().actions() if a.text() == "声の高さ")
    labels = [a.text() for a in pitch_menu.actions()]
    assert labels[0] == "-0.12（低め）" and "0（標準）" in labels
    assert next(a for a in pitch_menu.actions() if a.isChecked()).text() == "0（標準）"
    next(a for a in pitch_menu.actions() if a.text() == "-0.06（低め）").trigger()
    assert synth.pitch == -0.06 and memory.get_setting(SETTING_PITCH) == "-0.06"
    assert "-0.06" in chat.status.text()
    ctrl.shutdown()


def test_trivia_mode_keeps_pc_awake(env):
    from core.power import KeepAwake

    calls = []
    awake = KeepAwake(set_state=lambda flags: calls.append(flags) or 1)
    ctrl, memory, avatar, mascot, chat, model, speech = env(MascotResponse("x", "normal"), keep_awake=awake)
    assert not awake.active
    ctrl.set_trivia_mode(True)
    assert awake.active
    ctrl.set_trivia_mode(False)
    assert not awake.active
    ctrl.set_trivia_mode(True)
    ctrl.shutdown()  # 終了時も必ず解除
    assert not awake.active
