"""透過 PNG による立ち絵アバター。

assets/png/<expression>.png を表示し、発話中は talking.png を表示する
(mouth_interval_ms > 0 なら表情と交互に切り替えて口パクする)。
素材が無い表情は QPainter で描いた仮画像で代替するため、素材なしでも動作確認できる。
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QWidget

from avatar.base import Avatar

TALKING = "talking"
PLACEHOLDER_SIZE = 220
MIN_HEIGHT = 50
MAX_HEIGHT = 2000


class PngAvatar(Avatar):
    def __init__(
        self,
        assets_dir: Path,
        expressions: Iterable[str],
        default_expression: str = "normal",
        size: int = PLACEHOLDER_SIZE,
        mouth_interval_ms: int = 0,  # 0: 喋っている間は talking.png を出し続ける / >0: 表情と交互に切り替える
        parent: QWidget | None = None,
        height: int | None = None,
    ) -> None:
        self._default = default_expression
        self._size = size
        self._pixmaps: dict[str, QPixmap] = {}  # 素材 (原寸)
        self._scaled: dict[str, QPixmap] = {}  # 表示サイズに拡大縮小したもの (キャッシュ)
        self._height: int | None = None
        self.placeholder_used: list[str] = []
        for name in dict.fromkeys([default_expression, *expressions, TALKING]):
            self._pixmaps[name] = self._load(assets_dir / f"{name}.png", name)

        self.widget = QLabel(parent)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.widget.setStyleSheet("background: transparent;")
        self.widget.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._expression = default_expression
        self._talking = False
        self._mouth_open = False
        self._mouth_interval_ms = max(0, mouth_interval_ms)
        self._timer = QTimer(self.widget)
        self._timer.setInterval(self._mouth_interval_ms)
        self._timer.timeout.connect(self._toggle_mouth)
        self.set_height(height)

    # --- Avatar API ---
    def set_expression(self, expression: str) -> None:
        self._expression = expression if expression in self._pixmaps and expression != TALKING else self._default
        self._render()

    def start_talking(self) -> None:
        if self._talking:
            return
        self._talking = True
        self._mouth_open = True
        if self._mouth_interval_ms > 0:  # 交互切り替えモードのときだけ
            self._timer.start()
        self._render()

    def stop_talking(self) -> None:
        self._talking = False
        self._mouth_open = False
        self._timer.stop()
        self._render()

    def set_height(self, height: int | None) -> None:
        """表示の高さ (論理 px) を変える。None / 0 以下なら素材の原寸。"""
        self._height = max(MIN_HEIGHT, min(MAX_HEIGHT, int(height))) if height and height > 0 else None
        self._scaled.clear()
        self._render()

    @property
    def height(self) -> int | None:
        return self._height

    # --- 状態参照 (テスト・UI 用) ---
    @property
    def expression(self) -> str:
        return self._expression

    @property
    def is_talking(self) -> bool:
        return self._talking

    @property
    def current_frame(self) -> str:
        return TALKING if self._mouth_open else self._expression

    # --- 内部 ---
    def _toggle_mouth(self) -> None:
        self._mouth_open = not self._mouth_open
        self._render()

    def _frame(self, name: str) -> QPixmap:
        if self._height is None:
            return self._pixmaps[name]
        pm = self._scaled.get(name)
        if pm is None:
            # 高 DPI 画面でもぼやけないよう、物理ピクセルで作ってから倍率を設定する
            dpr = max(1.0, self.widget.devicePixelRatioF())
            target = max(1, round(self._height * dpr))
            if name in self.placeholder_used:
                pm = draw_placeholder(name, target)  # 仮画像は描き直したほうがきれい
            else:
                pm = self._pixmaps[name].scaledToHeight(target, Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self._scaled[name] = pm
        return pm

    def _render(self) -> None:
        pm = self._frame(self.current_frame)
        self.widget.setPixmap(pm)
        self.widget.setFixedSize(pm.deviceIndependentSize().toSize())

    def _load(self, path: Path, name: str) -> QPixmap:
        if path.is_file():
            pm = QPixmap(str(path))
            if not pm.isNull():
                return pm
        self.placeholder_used.append(name)
        return draw_placeholder(name, self._size)


def draw_placeholder(expression: str, size: int = PLACEHOLDER_SIZE) -> QPixmap:
    """素材未準備時の仮画像 (半透明背景の丸い顔)。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 220.0

    colors = {
        "happy": "#ffe08a", "sad": "#b9d4ff", "angry": "#ffb3a7",
        "surprised": "#ffd6f5", TALKING: "#c8f7c5",
    }
    p.setPen(QPen(QColor("#555555"), 3 * s))
    p.setBrush(QColor(colors.get(expression, "#d9f2e6")))
    p.drawEllipse(QRectF(15 * s, 15 * s, 190 * s, 190 * s))

    p.setBrush(QColor("#333333"))
    ey = 90 * s
    if expression == "happy":
        p.setBrush(Qt.BrushStyle.NoBrush)
        for x in (75, 145):
            p.drawArc(QRectF((x - 12) * s, ey - 6 * s, 24 * s, 20 * s), 0, 180 * 16)
    elif expression == "surprised":
        for x in (75, 145):
            p.drawEllipse(QPointF(x * s, ey), 10 * s, 13 * s)
    else:
        for x in (75, 145):
            p.drawEllipse(QPointF(x * s, ey), 7 * s, 9 * s)
    if expression in ("sad", "angry"):
        d = -1 if expression == "sad" else 1
        p.drawLine(QPointF(60 * s, (70 - 6 * d) * s), QPointF(88 * s, (70 + 6 * d) * s))
        p.drawLine(QPointF(160 * s, (70 - 6 * d) * s), QPointF(132 * s, (70 + 6 * d) * s))

    p.setBrush(Qt.BrushStyle.NoBrush)
    mouth = QPainterPath()
    if expression == TALKING:
        p.setBrush(QColor("#a33b3b"))
        p.drawEllipse(QPointF(110 * s, 145 * s), 18 * s, 14 * s)
    elif expression == "surprised":
        p.drawEllipse(QPointF(110 * s, 148 * s), 9 * s, 11 * s)
    elif expression == "happy":
        mouth.moveTo(80 * s, 135 * s)
        mouth.quadTo(110 * s, 170 * s, 140 * s, 135 * s)
        p.drawPath(mouth)
    elif expression in ("sad", "angry"):
        mouth.moveTo(85 * s, 155 * s)
        mouth.quadTo(110 * s, 135 * s, 135 * s, 155 * s)
        p.drawPath(mouth)
    else:
        p.drawLine(QPointF(92 * s, 145 * s), QPointF(128 * s, 145 * s))

    p.setPen(QColor("#444444"))
    f = p.font()
    f.setPixelSize(max(10, int(12 * s)))
    p.setFont(f)
    p.drawText(QRectF(0, 185 * s, size, 30 * s), Qt.AlignmentFlag.AlignCenter, expression)
    p.end()
    return pm
