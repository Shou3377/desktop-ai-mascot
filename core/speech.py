"""読み上げキュー。合成と再生を 1 本のワーカースレッドで順番に行う。

Qt に依存せず、イベントはコールバックで通知する。コールバックはワーカースレッドから
呼ばれるため、UI 側は Qt の signal を経由してメインスレッドで処理すること。

各コールバックには say() に渡した tag が渡されるので、どのセリフの音声かを判別できる。
  on_start(tag)        : 再生開始直前 (セリフ表示のタイミング)
  on_end(tag)          : 再生終了 (再生失敗時も呼ばれる)
  on_error(msg, tag)   : 合成または再生に失敗
  on_dropped(tag)      : 再生されずに破棄された (clear / shutdown)
"""
from __future__ import annotations

import queue
import sys
import threading
from typing import Any, Callable, Protocol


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


TagCallback = Callable[[Any], None]
ErrorCallback = Callable[[str, Any], None]

_STOP = object()


class SpeechQueue:
    def __init__(
        self,
        synthesizer: Synthesizer,
        player: AudioPlayer,
        on_start: TagCallback | None = None,
        on_end: TagCallback | None = None,
        on_error: ErrorCallback | None = None,
        on_dropped: TagCallback | None = None,
    ) -> None:
        self._synth = synthesizer
        self._player = player
        self._on_start = on_start or (lambda tag: None)
        self._on_end = on_end or (lambda tag: None)
        self._on_error = on_error or (lambda msg, tag: None)
        self._on_dropped = on_dropped or (lambda tag: None)
        self._queue: queue.Queue = queue.Queue()
        self._generation = 0
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="speech-worker", daemon=True)
        self._thread.start()

    def say(self, text: str, interrupt: bool = True, tag: Any = None) -> bool:
        """読み上げを予約する。interrupt=True なら未再生の予約を破棄する。

        空文字なら何もせず False を返す。
        """
        text = text.strip()
        if not text:
            return False
        if interrupt:
            self.clear()
        with self._lock:
            gen = self._generation
        self._queue.put((gen, text, tag))
        return True

    def clear(self) -> None:
        """未再生の予約を破棄する (再生中の音声は最後まで流れる)。"""
        with self._lock:
            self._generation += 1
        keep = []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, tuple):
                self._on_dropped(item[2])
            else:  # 制御用 (wait_idle の Event 等) は残す
                keep.append(item)
        for item in keep:
            self._queue.put(item)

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
            gen, text, tag = item
            with self._lock:
                stale = gen != self._generation
            if stale:
                self._on_dropped(tag)
                continue
            try:
                wav = self._synth.synthesize(text)
            except Exception as e:  # 合成失敗でも会話は続ける
                self._on_error(str(e), tag)
                continue
            with self._lock:
                stale = gen != self._generation
            if stale:
                self._on_dropped(tag)
                continue
            self._on_start(tag)
            try:
                self._player.play(wav)
            except Exception as e:
                self._on_error(f"音声の再生に失敗しました: {e}", tag)
            finally:
                self._on_end(tag)
