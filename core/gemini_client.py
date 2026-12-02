"""Gemini API (REST) クライアント。Qt には依存しない。LLM_PROVIDER=gemini のときに使う。"""
from __future__ import annotations

import time
from typing import Callable, Sequence

import requests

from core.config import Persona
from core.lookup import LookupResult
from core.notes import NoteExcerpt
from core.llm import (
    ChatTurn, LLMAPIError, LLMConfigError, LLMError, LLMNetworkError, LLMRateLimitError,
    LLMTimeoutError, Prompt, PromptBuilder,
)
from core.response import MascotResponse, parse_response

API_BASE = "https://generativelanguage.googleapis.com/v1beta"


# 互換のための別名 (呼び出し元は core.llm の例外を使う)
GeminiError = LLMError
GeminiConfigError = LLMConfigError
GeminiRateLimitError = LLMRateLimitError
GeminiTimeoutError = LLMTimeoutError
GeminiNetworkError = LLMNetworkError
GeminiAPIError = LLMAPIError


def to_gemini_payload(prompt: Prompt) -> dict:
    generation = {"responseMimeType": "application/json", "responseSchema": prompt.schema}
    if prompt.temperature is not None:
        generation["temperature"] = prompt.temperature
    return {
        "systemInstruction": {"parts": [{"text": prompt.system}]},
        "contents": [{"role": t.role, "parts": [{"text": t.text}]} for t in prompt.turns],
        "generationConfig": generation,
    }


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        persona: Persona,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        api_base: str = API_BASE,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._persona = persona
        self._prompts = PromptBuilder(persona)
        self._timeout = timeout
        self._session = session or requests.Session()
        self._max_retries = max_retries
        self._sleep = sleep
        self._api_base = api_base.rstrip("/")

    def build_payload(
        self,
        history: Sequence[ChatTurn],
        user_text: str,
        context: str | None = None,
        context_note: NoteExcerpt | None = None,
        allow_lookup: bool = False,
        lookup_result: LookupResult | None = None,
    ) -> dict:
        return to_gemini_payload(
            self._prompts.chat(history, user_text, context, context_note, allow_lookup, lookup_result)
        )

    def build_trivia_payload(
        self, recent_topics: Sequence[str], note: NoteExcerpt | None = None
    ) -> dict:
        return to_gemini_payload(self._prompts.trivia(recent_topics, note))

    def generate(
        self,
        history: Sequence[ChatTurn],
        user_text: str,
        context: str | None = None,
        context_note: NoteExcerpt | None = None,
        allow_lookup: bool = False,
        lookup_result: LookupResult | None = None,
    ) -> MascotResponse:
        return self._request(
            self.build_payload(history, user_text, context, context_note, allow_lookup, lookup_result)
        )

    def generate_trivia(
        self, recent_topics: Sequence[str] = (), note: NoteExcerpt | None = None
    ) -> MascotResponse:
        """雑学 BGM モード用に、雑学を 1 つ生成する (topic にテーマ名が入る)。

        note を渡すと、そのノートの内容を根拠にする。
        """
        return self._request(self.build_trivia_payload(recent_topics, note))

    def _request(self, payload: dict) -> MascotResponse:
        if not self._api_key:
            raise GeminiConfigError("GEMINI_API_KEY が設定されていません。.env を確認してください。")
        if not self._model:
            raise GeminiConfigError("GEMINI_MODEL が設定されていません。.env を確認してください。")

        url = f"{self._api_base}/models/{self._model}:generateContent"
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}

        attempt = 0
        while True:
            try:
                resp = self._session.post(url, json=payload, headers=headers, timeout=self._timeout)
            except requests.Timeout as e:
                raise GeminiTimeoutError("Gemini の応答がタイムアウトしました。") from e
            except requests.RequestException as e:
                raise GeminiNetworkError("Gemini に接続できませんでした。ネットワークを確認してください。") from e

            if resp.status_code in (429, 503) and attempt < self._max_retries:
                attempt += 1
                self._sleep(_retry_delay(resp, attempt))
                continue
            break

        if resp.status_code == 429:
            raise GeminiRateLimitError("Gemini のレート制限に達しました。しばらく待ってから話しかけてください。")
        if resp.status_code in (401, 403):
            raise GeminiConfigError("Gemini API キーが無効か、権限がありません。")
        if resp.status_code == 404:
            raise GeminiConfigError(f"モデル '{self._model}' が見つかりません。GEMINI_MODEL を確認してください。")
        if resp.status_code >= 400:
            raise GeminiAPIError(f"Gemini API エラー (HTTP {resp.status_code})")

        return self._parse(resp)

    def _parse(self, resp: requests.Response) -> MascotResponse:
        p = self._persona
        try:
            data = resp.json()
        except ValueError as e:
            raise GeminiAPIError("Gemini の応答を解釈できませんでした。") from e

        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            if reason:
                raise GeminiAPIError(f"応答がブロックされました ({reason})。")
            raise GeminiAPIError("Gemini から応答がありませんでした。")

        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        if not text.strip():
            raise GeminiAPIError("Gemini の応答が空でした。")
        return parse_response(text, p.expressions, p.default_expression, p.motions)


def _retry_delay(resp: requests.Response, attempt: int) -> float:
    header = resp.headers.get("Retry-After") if resp.headers else None
    if header:
        try:
            return min(float(header), 30.0)
        except ValueError:
            pass
    return min(2.0 ** attempt, 30.0)
