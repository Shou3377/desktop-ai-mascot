"""背景透過・枠なしのマスコットウィンドウ。ドラッグ移動と右クリックメニューを持つ。"""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from core.config import TRIVIA_SOURCE_LABELS

SPEED_PRESETS = (0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0)
# 声の高さ (VOICEVOX の pitchScale)。マイナスほど低い
PITCH_PRESETS = (-0.12, -0.09, -0.06, -0.03, 0.0, 0.03, 0.06)
HEIGHT_PRESETS = (150, 200, 250, 300, 400, 500, 600, 0)  # 0 は原寸


def pitch_label(value: float) -> str:
    if value == 0:
        return "0（標準）"
    return f"{value:+.2f}" + ("（低め）" if value < 0 else "（高め）")


class MascotWindow(QWidget):
    chat_toggle_requested = Signal()
    clear_history_requested = Signal()
    stop_requested = Signal()
    trivia_toggled = Signal(bool)
    always_on_top_changed = Signal(bool)
    quit_requested = Signal()
    moved = Signal(QPoint)
    speed_selected = Signal(float)
    pitch_selected = Signal(float)
    height_selected = Signal(int)  # 0 は原寸
    trivia_source_selected = Signal(str)

    def __init__(self, avatar_widget: QWidget, always_on_top: bool = True) -> None:
        super().__init__()
        self.setWindowTitle("Desktop Mascot")
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(avatar_widget)

        self._drag_offset: QPoint | None = None
        self._press_pos: QPoint | None = None

        self._top_action = QAction("最前面に固定", self, checkable=True)
        self._top_action.setChecked(always_on_top)
        self._top_action.toggled.connect(self.set_always_on_top)
        self._trivia_action = QAction("雑学BGMモード", self, checkable=True)
        self._trivia_action.toggled.connect(self.trivia_toggled.emit)
        self._speed: float | None = None  # None: 音声無効なので速度メニューを出さない
        self._pitch: float | None = None  # None: 音声無効なので声の高さメニューを出さない
        self._height = 0
        self._trivia_source: str | None = None
        self._trivia_sources: list[str] = []

    def set_trivia_checked(self, on: bool) -> None:
        """シグナルを出さずにメニューのチェック表示だけ合わせる。"""
        self._trivia_action.blockSignals(True)
        self._trivia_action.setChecked(on)
        self._trivia_action.blockSignals(False)

    # --- 最前面固定 ---
    def is_always_on_top(self) -> bool:
        return bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    def set_always_on_top(self, on: bool) -> None:
        if on == self.is_always_on_top():
            return
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        if visible:
            self.show()  # フラグ変更でウィンドウが隠れるため再表示
        if self._top_action.isChecked() != on:
            self._top_action.setChecked(on)
        self.always_on_top_changed.emit(on)

    # --- 位置 ---
    def place(self, pos: QPoint | None) -> None:
        """保存位置がいずれかの画面内なら復元し、そうでなければ主画面の右下に置く。"""
        self.adjustSize()
        if pos is not None:
            for screen in QGuiApplication.screens():
                if screen.availableGeometry().contains(pos + QPoint(20, 20)):
                    self.move(pos)
                    return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 40, geo.bottom() - self.height() - 40)

    # --- マウス操作 ---
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            gp = event.globalPosition().toPoint()
            self._drag_offset = gp - self.frameGeometry().topLeft()
            self._press_pos = gp
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            moved = self._press_pos is not None and (
                (event.globalPosition().toPoint() - self._press_pos).manhattanLength() > 3
            )
            self._drag_offset = None
            self._press_pos = None
            if moved:
                self.moved.emit(self.pos())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.chat_toggle_requested.emit()
            event.accept()

    def contextMenuEvent(self, event) -> None:
        menu = self.build_menu()
        menu.exec(event.globalPos())

    # --- 読み上げ速度・サイズ (メニューのチェック表示用に現在値を持つ) ---
    def set_current_speed(self, speed: float | None) -> None:
        """None なら読み上げ速度メニューを出さない (音声無効時)。"""
        self._speed = speed

    def set_current_pitch(self, pitch: float | None) -> None:
        """None なら声の高さメニューを出さない (音声無効時)。"""
        self._pitch = pitch

    def set_current_height(self, height: int) -> None:
        self._height = height

    def set_current_trivia_source(self, source: str, available: list[str]) -> None:
        self._trivia_source = source
        self._trivia_sources = list(available)

    def resize_keeping_feet(self) -> None:
        """アバターの大きさが変わったとき、下端の中央 (足元) の位置を保ってウィンドウを合わせる。"""
        old = self.frameGeometry()
        self.adjustSize()
        new = self.frameGeometry()
        self.move(old.center().x() - new.width() // 2, old.bottom() - new.height() + 1)

    @staticmethod
    def _add_choice_menu(menu: QMenu, title: str, presets, current, label, emit) -> None:
        if current is None:
            return
        sub = menu.addMenu(title)
        group = QActionGroup(sub)
        values = list(presets)
        if current not in values:  # .env で指定した値など、プリセットに無い値も選べるようにする
            values.append(current)
            values.sort(key=lambda v: (v == 0 and isinstance(v, int), v))
        for value in values:
            action = sub.addAction(label(value))
            action.setCheckable(True)
            action.setChecked(value == current)
            group.addAction(action)
            action.triggered.connect(lambda _=False, v=value: emit(v))

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("チャットを表示/非表示", self.chat_toggle_requested.emit)
        menu.addAction("黙らせる", self.stop_requested.emit)
        menu.addAction(self._trivia_action)
        menu.addSeparator()
        self._add_choice_menu(
            menu, "雑学のネタ", self._trivia_sources, self._trivia_source,
            lambda v: TRIVIA_SOURCE_LABELS.get(v, v), self.trivia_source_selected.emit,
        )
        self._add_choice_menu(
            menu, "読み上げ速度", SPEED_PRESETS, self._speed,
            lambda v: f"{v:g} 倍" + ("（標準）" if v == 1.0 else ""), self.speed_selected.emit,
        )
        self._add_choice_menu(
            menu, "声の高さ", PITCH_PRESETS, self._pitch, pitch_label, self.pitch_selected.emit,
        )
        self._add_choice_menu(
            menu, "サイズ", HEIGHT_PRESETS, self._height,
            lambda v: "原寸" if v == 0 else f"高さ {v}px", self.height_selected.emit,
        )
        menu.addAction(self._top_action)
        menu.addSeparator()
        menu.addAction("会話履歴を削除…", self.clear_history_requested.emit)
        menu.addSeparator()
        menu.addAction("終了", self.quit_requested.emit)
        return menu
