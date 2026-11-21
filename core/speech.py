"""読み上げキュー。

テキストを文単位に分割し、合成スレッドが先読みで合成、再生スレッドが順に再生する
(1 文目ができ次第喋り始め、再生中に次の文を合成する)。stop() でいつでも中断できる。

Qt に依存せず、イベントはコールバックで通知する。コールバックはワーカースレッドから
呼ばれるため、UI 側は Qt の signal を経由してメインスレッドで処理すること。

各コールバックには say() に渡した tag が渡されるので、どのセリフの音声かを判別できる。
  on_start(tag)        : 最初の文の再生開始直前 (セリフ表示のタイミング)
  on_end(tag)          : 再生終了 (中断・再生失敗時も、開始済みなら必ず呼ばれる)
  on_error(msg, tag)   : 合成または再生に失敗 (最初の文の合成失敗時は on_start/on_end なし)
  on_dropped(tag)      : 再生開始前に破棄された (stop / shutdown)
"""
from __future__ import annotations

import io
import os
import queue
import sys
import tempfile
import threading
import wave
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from core.text import split_sentences, to_speech_text


class Synthesizer(Protocol):
    def synthesize(self, text: str) -> bytes: ...


class AudioPlayer(Protocol):
    def play(self, wav: bytes) -> None:
        """WAV を再生し、再生終了 (または stop()) までブロックする。"""

    def stop(self) -> None:
        """再生中の play() を中断させる (別スレッドから呼ばれる)。"""


def wav_duration(wav: bytes) -> float:
    try:
        with wave.open(io.BytesIO(wav)) as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, ZeroDivisionError):
        return 0.0


class WinsoundPlayer:
    """Windows 標準の winsound で WAV を再生する (追加依存なし)。

    メモリ上の WAV は非同期再生できず中断もできないため、一時ファイルに書き出して
    非同期再生し、再生時間ぶん待つ。stop() で待機を打ち切って再生を止める。
    """

    def __init__(self) -> None:
        self._stop = threading.Event()

    def play(self, wav: bytes) -> None:
        import winsound

        duration = wav_duration(wav)
        if duration <= 0:
            return
        self._stop.clear()
        fd, path = tempfile.mkstemp(prefix="mascot_", suffix=".wav")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(wav)
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            if self._stop.wait(duration + 0.05):
                winsound.PlaySound(None, 0)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()


class NullPlayer:
    def play(self, wav: bytes) -> None:
        pass

    def stop(self) -> None:
        pass


def default_player() -> AudioPlayer:
    return WinsoundPlayer() if sys.platform == "win32" else NullPlayer()


def default_splitter(text: str) -> list[str]:
    return split_sentences(to_speech_text(text))


TagCallback = Callable[[Any], None]
ErrorCallback = Callable[[str, Any], None]

_STOP = object()


@dataclass(eq=False)
class _Utterance:
    gen: int
    tag: Any
    chunks: list[str]
    started: bool = False
    done: bool = False


@dataclass(eq=False)
class _Chunk:
    utt: _Utterance
    wav: bytes | None = field(default=None, repr=False)  # None は発話の終端


class SpeechQueue:
    def __init__(
        self,
        synthesizer: Synthesizer,
        player: AudioPlayer,
        on_start: TagCallback | None = None,
        on_end: TagCallback | None = None,
        on_error: ErrorCallback | None = None,
        on_dropped: TagCallback | None = None,
        splitter: Callable[[str], list[str]] = default_splitter,
        prefetch: int = 2,
    ) -> None:
        self._synth = synthesizer
        self._player = player
        self._on_start = on_start or (lambda tag: None)
        self._on_end = on_end or (lambda tag: None)
        self._on_error = on_error or (lambda msg, tag: None)
        self._on_dropped = on_dropped or (lambda tag: None)
        self._splitter = splitter
        self._text_q: queue.Queue = queue.Queue()
        self._audio_q: queue.Queue = queue.Queue(maxsize=max(1, prefetch))
        self._generation = 0
        self._lock = threading.Lock()
        self._synth_thread = threading.Thread(target=self._synth_loop, name="speech-synth", daemon=True)
        self._play_thread = threading.Thread(target=self._play_loop, name="speech-play", daemon=True)
        self._synth_thread.start()
        self._play_thread.start()

    # --- 公開 API ---
    def say(self, text: str, interrupt: bool = True, tag: Any = None) -> bool:
        """読み上げを予約する。interrupt=True なら再生中・予約中の音声を止めてから予約する。

        読み上げる文が無ければ何もせず False を返す。
        """
        chunks = self._splitter(text)
        if not chunks:
            return False
        if interrupt:
            self.stop()
        with self._lock:
            gen = self._generation
        self._text_q.put(_Utterance(gen, tag, chunks))
        return True

    def stop(self) -> None:
        """再生中の音声を止め、予約もすべて破棄する。"""
        with self._lock:
            self._generation += 1
        # 先に再生を止めて再生スレッドを解放する (満杯の音声キューへの put が詰まらないように)
        try:
            self._player.stop()
        except Exception:
            pass
        for q in (self._text_q, self._audio_q):
            keep = []
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, _Utterance):
                    self._finish(item)
                elif isinstance(item, _Chunk):
                    self._finish(item.utt)
                else:  # 制御用 (wait_idle の Event / 終了指示) は残す
                    keep.append(item)
            for item in keep:
                q.put(item)

    # 旧 API 互換
    clear = stop

    def shutdown(self, timeout: float = 2.0) -> None:
        self.stop()
        self._text_q.put(_STOP)
        self._synth_thread.join(timeout)
        self._play_thread.join(timeout)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """テスト用: それまでに予約した音声の処理が終わるまで待つ。"""
        done = threading.Event()
        self._text_q.put(done)
        return done.wait(timeout)

    # --- 内部 ---
    def _stale(self, utt: _Utterance) -> bool:
        with self._lock:
            return utt.gen != self._generation

    def _finish(self, utt: _Utterance) -> None:
        """発話を終了扱いにし、開始済みなら on_end、未開始なら on_dropped を一度だけ呼ぶ。"""
        with self._lock:
            if utt.done:
                return
            utt.done = True
            started = utt.started
        (self._on_end if started else self._on_dropped)(utt.tag)

    def _put_audio(self, item) -> None:
        self._audio_q.put(item)

    def _synth_loop(self) -> None:
        while True:
            item = self._text_q.get()
            if item is _STOP or isinstance(item, threading.Event):
                self._put_audio(item)  # 再生スレッドへ順番どおりに渡す
                if item is _STOP:
                    return
                continue
            utt: _Utterance = item
            for i, chunk in enumerate(utt.chunks):
                if self._stale(utt):
                    self._finish(utt)
                    break
                try:
                    wav = self._synth.synthesize(chunk)
                except Exception as e:  # 合成失敗でも会話は続ける
                    if i == 0:
                        with self._lock:
                            utt.done = True
                        self._on_error(str(e), utt.tag)
                    else:
                        self._on_error(str(e), utt.tag)
                        self._put_audio(_Chunk(utt))
                    break
                self._put_audio(_Chunk(utt, wav))
            else:
                self._put_audio(_Chunk(utt))

    def _play_loop(self) -> None:
        while True:
            item = self._audio_q.get()
            if item is _STOP:
                return
            if isinstance(item, threading.Event):
                item.set()
                continue
            utt = item.utt
            if self._stale(utt) or item.wav is None:
                self._finish(utt)
                continue
            with self._lock:
                first = not utt.started and not utt.done
                if first:
                    utt.started = True
            if utt.done:
                continue
            if first:
                self._on_start(utt.tag)
            try:
                self._player.play(item.wav)
            except Exception as e:
                self._on_error(f"音声の再生に失敗しました: {e}", utt.tag)
            if self._stale(utt):
                self._finish(utt)
