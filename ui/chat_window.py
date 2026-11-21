"""テキストチャット用ウィンドウ。"""
from __future__ import annotations

import html

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)


class ChatWindow(QWidget):
    message_submitted = Signal(str)

    def __init__(self, mascot_name: str) -> None:
        super().__init__()
        self._mascot_name = mascot_name
        self.setWindowTitle(f"{mascot_name} とおしゃべり")
        self.resize(360, 420)

        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.log.setOpenLinks(False)
        self.input = QLineEdit()
        self.input.setPlaceholderText("メッセージを入力して Enter")
        self.input.setMaxLength(1000)
        self.send_button = QPushButton("送信")
        self.status = QLabel("")
        self.status.setWordWrap(True)

        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.send_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.log, 1)
        layout.addWidget(self.status)
        layout.addLayout(row)

        self.input.returnPressed.connect(self._submit)
        self.send_button.clicked.connect(self._submit)
        self._busy = False

    def _submit(self) -> None:
        if self._busy:
            return
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.message_submitted.emit(text)

    # --- 表示 ---
    def append_user(self, text: str) -> None:
        self._append("あなた", text, "#2a6ebb")

    def append_mascot(self, text: str) -> None:
        self._append(self._mascot_name, text, "#2e8b57")

    def _append(self, who: str, text: str, color: str) -> None:
        body = html.escape(text).replace("\n", "<br>")
        self.log.append(f'<p><b style="color:{color}">{html.escape(who)}</b><br>{body}</p>')
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear_log(self) -> None:
        self.log.clear()

    def show_status(self, text: str, error: bool = False) -> None:
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #666666;")
        self.status.setText(text)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_button.setEnabled(not busy)
        if busy:
            self.show_status(f"{self._mascot_name} が考え中…")

    @property
    def busy(self) -> bool:
        return self._busy

    def show_near(self, anchor: QRect) -> None:
        """マスコットの左側 (入らなければ右側) に表示する。"""
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        x = anchor.left() - self.width() - 10
        if x < geo.left():
            x = anchor.right() + 10
        y = max(geo.top(), min(anchor.bottom() - self.height(), geo.bottom() - self.height()))
        x = max(geo.left(), min(x, geo.right() - self.width()))
        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
