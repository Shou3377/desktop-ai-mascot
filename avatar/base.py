"""アバターの抽象インターフェース。呼び出し元は描画方式 (PNG / Live2D) を知らない。"""
from abc import ABC, abstractmethod


class Avatar(ABC):
    @abstractmethod
    def set_expression(self, expression: str) -> None: ...

    @abstractmethod
    def start_talking(self) -> None: ...

    @abstractmethod
    def stop_talking(self) -> None: ...

    def set_height(self, height: int | None) -> None:
        """表示の高さ (px) を変える。None なら素材の原寸。対応しない実装では何もしない。"""
