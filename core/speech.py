"""読み上げキュー。合成と再生を 1 本のワーカースレッドで順番に行う。

Qt に依存せず、イベントはコールバックで通知する。コールバックはワーカースレッドから
呼ばれるため、UI 側は Qt の signal を経由してメインスレッドで処理すること。
"""
from __future__ import annotations

import queue
import sys
import threading
from typing import Callable, Protocol


class Synthesizer(Protocol):
    def synthesize(self, text: str) -> bytes: ...


class AudioPlayer(Protocol):
    def play(self, wav: bytes) -> None:
        """WAV を再生し、再生終了までブロックする。"""

    def stop(self) -> None: ...


class WinsoundPlayer:
    """Windows 標準の winsound で WAV を再生する (追加依存なし)。"""

    def play(self, wav: bytes) -> None:
        import winsound

        winsound.PlaySound(wav, winsound.SND_MEMORY | winsound.SND_NODEFAULT)

    def stop(self) -> None:
        import winsound

        winsound.PlaySound(None, winsound.SND_PURGE)


class NullPlayer:
    def play(self, wav: bytes) -> None:
        pass

    def stop(self) -> None:
        pass


def default_player() -> AudioPlayer:
    return WinsoundPlayer() if sys.platform == "win32" else NullPlayer()


Callback = Callable[[], None]
ErrorCallback = Callable[[str], None]

_STOP = object()


class SpeechQueue:
    def __init__(
        self,
        synthesizer: Synthesizer,
        player: AudioPlayer,
        on_start: Callback | None = None,
        on_end: Callback | None = None,
        on_error: ErrorCallback | None = None,
    ) -> None:
        self._synth = synthesizer
        self._player = player
        self._on_start = on_start or (lambda: None)
        self._on_end = on_end or (lambda: None)
        self._on_error = on_error or (lambda msg: None)
        self._queue: queue.Queue = queue.Queue()
        self._generation = 0
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="speech-worker", daemon=True)
        self._thread.start()

    def say(self, text: str, interrupt: bool = True) -> None:
        """読み上げを予約する。interrupt=True なら未再生の予約を破棄する。"""
        text = text.strip()
        if not text:
            return
        if interrupt:
            self.clear()
        with self._lock:
            gen = self._generation
        self._queue.put((gen, text))

    def clear(self) -> None:
        """未再生の予約を破棄する (再生中の音声は最後まで流れる)。"""
        with self._lock:
            self._generation += 1
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def shutdown(self, timeout: float = 2.0) -> None:
        self.clear()
        self._queue.put(_STOP)
        try:
            self._player.stop()
        except Exception:
            pass
        self._thread.join(timeout)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """テスト用: キューが空になるまで待つ。"""
        done = threading.Event()
        self._queue.put(done)
        return done.wait(timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            if isinstance(item, threading.Event):
                item.set()
                continue
            gen, text = item
            with self._lock:
                if gen != self._generation:
                    continue
            try:
                wav = self._synth.synthesize(text)
            except Exception as e:  # 合成失敗でも会話は続ける
                self._on_error(str(e))
                continue
            with self._lock:
                if gen != self._generation:
                    continue
            self._on_start()
            try:
                self._player.play(wav)
            except Exception as e:
                self._on_error(f"音声の再生に失敗しました: {e}")
            finally:
                self._on_end()
