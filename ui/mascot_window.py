"""背景透過・枠なしのマスコットウィンドウ。ドラッグ移動と右クリックメニューを持つ。"""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget


class MascotWindow(QWidget):
    chat_toggle_requested = Signal()
    clear_history_requested = Signal()
    stop_requested = Signal()
    trivia_toggled = Signal(bool)
    always_on_top_changed = Signal(bool)
    quit_requested = Signal()
    moved = Signal(QPoint)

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

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("チャットを表示/非表示", self.chat_toggle_requested.emit)
        menu.addAction("黙らせる", self.stop_requested.emit)
        menu.addAction(self._trivia_action)
        menu.addSeparator()
        menu.addAction(self._top_action)
        menu.addSeparator()
        menu.addAction("会話履歴を削除…", self.clear_history_requested.emit)
        menu.addSeparator()
        menu.addAction("終了", self.quit_requested.emit)
        return menu
