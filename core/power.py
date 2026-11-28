"""PC が自動でスリープしないようにする (雑学 BGM の再生中に使う)。

Windows の SetThreadExecutionState を使う。画面の消灯は妨げない (寝る前に聞く用途のため)。
ノート PC のふたを閉じたときの動作は Windows の電源設定に従うため、ここでは変えられない。
"""
from __future__ import annotations

import sys

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class KeepAwake:
    """on() でスリープ抑止、off() で解除。同じスレッド (Qt のメインスレッド) から呼ぶこと。"""

    def __init__(self, set_state=None) -> None:
        if set_state is None and sys.platform == "win32":
            import ctypes

            set_state = ctypes.windll.kernel32.SetThreadExecutionState
        self._set_state = set_state  # None: Windows 以外では何もしない
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def on(self) -> None:
        if self._active or self._set_state is None:
            return
        if self._set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
            self._active = True

    def off(self) -> None:
        if not self._active or self._set_state is None:
            return
        self._set_state(ES_CONTINUOUS)
        self._active = False
