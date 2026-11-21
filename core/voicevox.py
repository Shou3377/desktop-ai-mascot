"""VOICEVOX Engine (ローカル HTTP API) クライアント。"""
from __future__ import annotations

import requests


class VoicevoxError(Exception):
    pass


class VoicevoxClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:50021",
        speaker_id: int = 1,
        timeout: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._speaker = speaker_id
        self._timeout = timeout
        self._session = session or requests.Session()

    def synthesize(self, text: str) -> bytes:
        """テキストを WAV バイト列に変換する。"""
        params = {"text": text, "speaker": self._speaker}
        try:
            q = self._session.post(f"{self._base}/audio_query", params=params, timeout=self._timeout)
            q.raise_for_status()
            query = q.json()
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
