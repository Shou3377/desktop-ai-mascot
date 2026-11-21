"""アバターの抽象インターフェース。呼び出し元は描画方式 (PNG / Live2D) を知らない。"""
from abc import ABC, abstractmethod


class Avatar(ABC):
    @abstractmethod
    def set_expression(self, expression: str) -> None: ...

    @abstractmethod
    def start_talking(self) -> None: ...

    @abstractmethod
    def stop_talking(self) -> None: ...
