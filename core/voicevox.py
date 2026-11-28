"""VOICEVOX Engine (ローカル HTTP API) クライアント。"""
from __future__ import annotations

import requests


class VoicevoxError(Exception):
    pass


MIN_SPEED = 0.5
MAX_SPEED = 2.0


def clamp_speed(value: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 1.0
    if v != v:  # NaN
        return 1.0
    return round(min(MAX_SPEED, max(MIN_SPEED, v)), 2)


# 声の高さ (VOICEVOX の pitchScale)。0 が標準、マイナスで低く、プラスで高くなる。
# 大きく変えると声が崩れるため、VOICEVOX エディタと同じく ±0.15 までに抑える。
MIN_PITCH = -0.15
MAX_PITCH = 0.15


def clamp_pitch(value: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    if v != v:  # NaN
        return 0.0
    return round(min(MAX_PITCH, max(MIN_PITCH, v)), 2) + 0.0  # -0.0 を 0.0 にする


class VoicevoxClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:50021",
        speaker_id: int = 1,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        speed: float = 1.0,
        pitch: float = 0.0,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._speaker = speaker_id
        self._timeout = timeout
        self._session = session or requests.Session()
        self._speed = clamp_speed(speed)
        self._pitch = clamp_pitch(pitch)

    @property
    def speed(self) -> float:
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        """読み上げ速度 (0.5〜2.0 倍)。次に合成する文から反映される。"""
        self._speed = clamp_speed(value)

    @property
    def pitch(self) -> float:
        return self._pitch

    @pitch.setter
    def pitch(self, value: float) -> None:
        """声の高さ (-0.15〜0.15、0 が標準)。次に合成する文から反映される。"""
        self._pitch = clamp_pitch(value)

    def synthesize(self, text: str) -> bytes:
        """テキストを WAV バイト列に変換する。"""
        params = {"text": text, "speaker": self._speaker}
        try:
            q = self._session.post(f"{self._base}/audio_query", params=params, timeout=self._timeout)
            q.raise_for_status()
            query = q.json()
            query["speedScale"] = self._speed
            query["pitchScale"] = self._pitch
            s = self._session.post(
                f"{self._base}/synthesis",
                params={"speaker": self._speaker},
                json=query,
                timeout=self._timeout,
            )
            s.raise_for_status()
        except requests.ConnectionError as e:
            raise VoicevoxError("VOICEVOX Engine に接続できません。起動しているか確認してください。") from e
        except requests.Timeout as e:
            raise VoicevoxError("VOICEVOX の音声合成がタイムアウトしました。") from e
        except (requests.RequestException, ValueError) as e:
            raise VoicevoxError(f"VOICEVOX の音声合成に失敗しました: {e}") from e
        if not s.content:
            raise VoicevoxError("VOICEVOX から空の音声が返されました。")
        return s.content
