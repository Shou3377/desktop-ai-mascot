"""Qt を offscreen で動かす結合テスト (Gemini / 音声はフェイク)。"""
import time

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from avatar.png_avatar import TALKING, PngAvatar
from core.gemini_client import GeminiRateLimitError
from core.memory import Memory
from core.response import MascotResponse
from ui.chat_window import ChatWindow
from ui.controller import SETTING_ON_TOP, SETTING_POS, MascotController, parse_position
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
    def __init__(self, result):
        self.result = result
        self.calls = []

    def generate(self, history, text):
        self.calls.append((list(history), text))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeSpeech:
    """auto=True なら say() 直後に再生開始・終了を通知する。"""

    def __init__(self, auto=True):
        self.said = []
        self.tags = []
        self.closed = False
        self.auto = auto
        self.callbacks = None

    def say(self, text, interrupt=True, tag=None):
        self.said.append(text)
        self.tags.append(tag)
        if self.auto and self.callbacks:
            self.callbacks["on_start"](tag)
            self.callbacks["on_end"](tag)
        return True

    def shutdown(self):
        self.closed = True


@pytest.fixture
def env(qapp, persona, tmp_path):
    def build(result, confirm=lambda *a: True, send_delay_ms=0, read_delay_ms=0, auto_speech=True):
        memory = Memory(tmp_path / "t.db")
        avatar = PngAvatar(tmp_path / "no_assets", persona.expressions, persona.default_expression)
        mascot = MascotWindow(avatar.widget)
        chat = ChatWindow(persona.name)
        model = FakeModel(result)
        speech = FakeSpeech(auto=auto_speech)
        ctrl = MascotController(persona, model, memory, avatar, mascot, chat, speech=speech,
                                confirm=confirm, send_delay_ms=send_delay_ms,
                                read_delay_ms=read_delay_ms)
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
    avatar.start_talking()
    ctrl.speech_callbacks()["on_error"]("VOICEVOX Engine に接続できません。", None)
    assert wait_until(lambda: "VOICEVOX" in chat.status.text())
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
        def generate(self, history, text):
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
