"""テキストチャット用ウィンドウ。"""
from __future__ import annotations

import html

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)


USER_LABEL = "あなた"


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
        # ログの各発言: [表示名, 本文, 色, 既読マークを表示するか]
        self._entries: list[list] = []

    def _submit(self) -> None:
        if self._busy:
            return
        text = self.input.text().strip()
        if not text:
            return
        self.message_submitted.emit(text)

    # --- 表示 ---
    def append_user(self, text: str) -> None:
        self._entries.append([USER_LABEL, text, "#2a6ebb", False])
        self._render()

    def append_mascot(self, text: str) -> None:
        self._entries.append([self._mascot_name, text, "#2e8b57", False])
        self._render()

    def mark_last_user_read(self) -> None:
        """直近の自分の発言に「既読」を付ける。"""
        for entry in reversed(self._entries):
            if entry[0] == USER_LABEL:
                entry[3] = True
                break
        self._render()

    def _render(self) -> None:
        parts = []
        for who, text, color, read in self._entries:
            body = html.escape(text).replace("\n", "<br>")
            mark = ' <span style="color:#999999; font-size:small;">既読</span>' if read else ""
            parts.append(f'<p><b style="color:{color}">{html.escape(who)}</b><br>{body}{mark}</p>')
        self.log.setHtml("".join(parts))
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear_log(self) -> None:
        self._entries.clear()
        self.log.clear()

    def show_status(self, text: str, error: bool = False) -> None:
        self.status.setStyleSheet("color: #c0392b;" if error else "color: #666666;")
        self.status.setText(text)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_button.setEnabled(not busy)

    def begin_sending(self) -> None:
        """送信演出: 入力欄の文字を残したまま編集不可にする。"""
        self.input.setReadOnly(True)
        self.input.setStyleSheet("color: #999999;")
        self.show_status("送信中…")

    def finish_sending(self) -> None:
        self.input.clear()
        self.input.setReadOnly(False)
        self.input.setStyleSheet("")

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
