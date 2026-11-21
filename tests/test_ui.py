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
    def __init__(self):
        self.said = []
        self.closed = False

    def say(self, text):
        self.said.append(text)

    def shutdown(self):
        self.closed = True


@pytest.fixture
def env(qapp, persona, tmp_path):
    def build(result, confirm=lambda *a: True):
        memory = Memory(tmp_path / "t.db")
        avatar = PngAvatar(tmp_path / "no_assets", persona.expressions, persona.default_expression)
        mascot = MascotWindow(avatar.widget)
        chat = ChatWindow(persona.name)
        model = FakeModel(result)
        speech = FakeSpeech()
        ctrl = MascotController(persona, model, memory, avatar, mascot, chat, speech=speech, confirm=confirm)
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
    ctrl.speech_callbacks()["on_error"]("VOICEVOX Engine に接続できません。")
    assert wait_until(lambda: "VOICEVOX" in chat.status.text())
    assert not avatar.is_talking
    ctrl.shutdown()


def test_speech_callbacks_drive_lip_sync(env):
    ctrl, memory, avatar, *_ = env(MascotResponse("x", "normal"))
    cb = ctrl.speech_callbacks()
    cb["on_start"]()
    assert wait_until(lambda: avatar.is_talking)
    cb["on_end"]()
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
