"""テキストチャット用ウィンドウ。マスコットの返事は Markdown として整形表示する。"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut, QTextDocument
from core.text import normalize_line_breaks
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

USER_LABEL = "あなた"
MAX_LOG_ENTRIES = 300  # 雑学 BGM で無限に増えないよう、表示する件数を制限する

_BODY_RE = re.compile(r"<body[^>]*>(.*)</body>", re.DOTALL)
# モデルが「〜だね。## 見出し」のように改行を入れ忘れた見出しを救済する
_INLINE_HEADING_RE = re.compile(r"([。！？!?])[ \t]*(#{1,6}[ \t])")


def markdown_to_html(text: str) -> str:
    """Markdown を QTextBrowser で表示できる HTML 断片に変換する。

    Qt の Markdown は <br> に対応しておらず以降の文章が消えるため、先に改行を正規化する。
    """
    doc = QTextDocument()
    doc.setMarkdown(normalize_line_breaks(_INLINE_HEADING_RE.sub(r"\1\n\n\2", text)))
    m = _BODY_RE.search(doc.toHtml())
    return m.group(1) if m else html.escape(text)


class SafeTextBrowser(QTextBrowser):
    """Markdown 中の画像などの外部リソースを読み込まない QTextBrowser。

    リンクは http / https のものだけ、クリックされたら既定のブラウザで開く。
    """

    link_opened = Signal(QUrl)

    def __init__(self) -> None:
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(self._open_link)

    def loadResource(self, type_, name):  # noqa: N802 (Qt のメソッド名)
        return None

    def _open_link(self, url: QUrl) -> None:
        if url.scheme().lower() in ("http", "https"):
            QDesktopServices.openUrl(url)
            self.link_opened.emit(url)


@dataclass
class _Entry:
    who: str
    text: str
    color: str
    markdown: bool
    note: str = ""
    read: bool = False
    html_cache: str = ""


class ChatWindow(QWidget):
    message_submitted = Signal(str)
    stop_requested = Signal()
    trivia_toggled = Signal(bool)

    def __init__(self, mascot_name: str) -> None:
        super().__init__()
        self._mascot_name = mascot_name
        self.setWindowTitle(f"{mascot_name} とおしゃべり")
        self.resize(420, 520)

        self.log = SafeTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.log.setOpenLinks(False)
        self.input = QLineEdit()
        self.input.setPlaceholderText("メッセージを入力して Enter")
        self.input.setMaxLength(1000)
        self.send_button = QPushButton("送信")
        self.status = QLabel("")
        self.status.setWordWrap(True)

        self.trivia_button = QPushButton("雑学BGM")
        self.trivia_button.setCheckable(True)
        self.trivia_button.setToolTip("オンにすると、雑学をずっと話し続けます")
        self.stop_button = QPushButton("■ 停止")
        self.stop_button.setToolTip("喋るのをやめさせる (Esc)")
        self.stop_button.setEnabled(False)

        controls = QHBoxLayout()
        controls.addWidget(self.status, 1)
        controls.addWidget(self.trivia_button)
        controls.addWidget(self.stop_button)
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.send_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.log, 1)
        layout.addLayout(controls)
        layout.addLayout(row)

        self.input.returnPressed.connect(self._submit)
        self.send_button.clicked.connect(self._submit)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        self.trivia_button.toggled.connect(self.trivia_toggled.emit)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.stop_requested.emit)

        self._busy = False
        self._entries: list[_Entry] = []

    def _submit(self) -> None:
        if self._busy:
            return
        text = self.input.text().strip()
        if not text:
            return
        self.message_submitted.emit(text)

    # --- 表示 ---
    def append_user(self, text: str) -> None:
        self._add(_Entry(USER_LABEL, text, "#2a6ebb", markdown=False))

    def append_mascot(self, text: str, note: str = "") -> None:
        self._add(_Entry(self._mascot_name, text, "#2e8b57", markdown=True, note=note))

    def mark_last_user_read(self) -> None:
        """直近の自分の発言に「既読」を付ける。"""
        for entry in reversed(self._entries):
            if entry.who == USER_LABEL:
                entry.read = True
                entry.html_cache = ""
                break
        self._render()

    def _add(self, entry: _Entry) -> None:
        self._entries.append(entry)
        del self._entries[:-MAX_LOG_ENTRIES]
        self._render()

    def _entry_html(self, e: _Entry) -> str:
        if not e.html_cache:
            if e.markdown:
                body = markdown_to_html(e.text)
            else:
                body = "<p>" + html.escape(e.text).replace("\n", "<br>") + "</p>"
            if e.read:
                body = body.rstrip()
                mark = '<span style="color:#999999; font-size:small;"> 既読</span>'
                body = body[:-4] + mark + "</p>" if body.endswith("</p>") else body + mark
            note = f' <span style="color:#999999;">{html.escape(e.note)}</span>' if e.note else ""
            e.html_cache = (
                f'<p style="margin-bottom:0"><b style="color:{e.color}">{html.escape(e.who)}</b>{note}</p>'
                f"{body}<p></p>"
            )
        return e.html_cache

    def _render(self) -> None:
        self.log.setHtml("".join(self._entry_html(e) for e in self._entries))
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

    def set_stop_enabled(self, enabled: bool) -> None:
        self.stop_button.setEnabled(enabled)

    def set_trivia_checked(self, on: bool) -> None:
        """シグナルを出さずにボタン表示だけ合わせる。"""
        self.trivia_button.blockSignals(True)
        self.trivia_button.setChecked(on)
        self.trivia_button.blockSignals(False)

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
