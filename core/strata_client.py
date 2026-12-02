"""Sync-Strata (ローカル LLM) のクライアント。Qt には依存しない。

Sync-Strata のエンジンは OpenAI 互換の /v1/chat/completions を持つ (既定 http://127.0.0.1:8080/v1)。
返事の形は response_format (json_schema) で指定する。エンジン側は文法で縛らず「指示して検証する」方式で、
検証に通らないと HTTP 502 (structured_output_failed) を返すため、そのときは形式指定なしで 1 回だけ
聞き直し、core.response.parse_response の復旧処理 (テキスト全文 + 既定の表情) に任せる。

モデルは返事の前に考える (reasoning) が、上限が無いと数千トークン考え続けて返事が遅くなるため、
既定で reasoning_effort=low と考える長さの上限 (reasoning_budget_tokens) を付ける。
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Sequence

import requests

from core.config import Persona
from core.llm import (
    ChatTurn, LLMAPIError, LLMConfigError, LLMNetworkError, LLMRateLimitError, LLMTimeoutError,
    Prompt, PromptBuilder,
)
from core.lookup import LookupResult
from core.notes import NoteExcerpt
from core.response import MascotResponse, parse_response

DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
DEFAULT_REASONING_EFFORT = "low"
DEFAULT_REASONING_BUDGET = 1024
SCHEMA_NAME = "mascot_response"


def to_json_schema(node):
    """response_schema の形式 (型名が大文字) を標準の JSON Schema (小文字) にする。"""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key == "type" and isinstance(value, str):
                out[key] = value.lower()
            elif key == "properties" and isinstance(value, dict):
                out[key] = {name: to_json_schema(sub) for name, sub in value.items()}
            else:
                out[key] = to_json_schema(value)
        return out
    if isinstance(node, list):
        return [to_json_schema(v) for v in node]
    return node


def to_chat_messages(prompt: Prompt) -> list[dict]:
    role = {"user": "user", "model": "assistant"}
    return [{"role": "system", "content": prompt.system}] + [
        {"role": role[t.role], "content": t.text} for t in prompt.turns
    ]


class StrataClient:
    def __init__(
        self,
        persona: Persona,
        base_url: str = DEFAULT_BASE_URL,
        model: str = "",
        api_key: str = "",
        timeout: float = 180.0,
        reasoning_effort: str = DEFAULT_REASONING_EFFORT,
        reasoning_budget: int = DEFAULT_REASONING_BUDGET,
        session: requests.Session | None = None,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._persona = persona
        self._prompts = PromptBuilder(persona)
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._model = model.strip()  # 空ならエンジンに読み込まれているモデルを自動で使う
        self._api_key = api_key.strip()
        self._timeout = timeout
        self._reasoning_effort = reasoning_effort.strip()  # 空ならエンジンの既定
        self._reasoning_budget = max(0, reasoning_budget)  # 0 なら上限なし
        self._session = session or requests.Session()
        self._max_retries = max_retries
        self._sleep = sleep
        self._lock = threading.Lock()

    # --- ペイロード組み立て (テストから確認できるよう公開) ---

    def build_payload(self, prompt: Prompt, model: str, structured: bool = True) -> dict:
        payload: dict = {"model": model, "messages": to_chat_messages(prompt), "stream": False}
        if structured:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": SCHEMA_NAME, "schema": to_json_schema(prompt.schema)},
            }
        if prompt.temperature is not None:
            payload["temperature"] = prompt.temperature
        if self._reasoning_effort:
            payload["reasoning_effort"] = self._reasoning_effort
        if self._reasoning_budget:
            payload["reasoning_budget_tokens"] = self._reasoning_budget
        return payload

    # --- ChatModel プロトコル ---

    def generate(
        self,
        history: Sequence[ChatTurn],
        user_text: str,
        context: str | None = None,
        context_note: NoteExcerpt | None = None,
        allow_lookup: bool = False,
        lookup_result: LookupResult | None = None,
    ) -> MascotResponse:
        return self._ask(
            self._prompts.chat(history, user_text, context, context_note, allow_lookup, lookup_result)
        )

    def generate_trivia(
        self, recent_topics: Sequence[str] = (), note: NoteExcerpt | None = None
    ) -> MascotResponse:
        return self._ask(self._prompts.trivia(recent_topics, note))

    # --- 通信 ---

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _send(self, method: str, path: str, **kw) -> requests.Response:
        url = f"{self._base_url}{path}"
        try:
            return self._session.request(method, url, headers=self._headers(), timeout=self._timeout, **kw)
        except requests.Timeout as e:
            raise LLMTimeoutError("Sync-Strata の応答がタイムアウトしました。") from e
        except requests.RequestException as e:
            raise LLMNetworkError(
                "Sync-Strata に接続できませんでした。Sync-Strata を起動してモデルを読み込んでください。"
            ) from e

    def _resolve_model(self) -> str:
        with self._lock:
            if self._model:
                return self._model
            resp = self._send("GET", "/models")
            self._check_status(resp)
            try:
                models = resp.json().get("data") or []
            except (ValueError, AttributeError) as e:
                raise LLMAPIError("Sync-Strata のモデル一覧を解釈できませんでした。") from e
            loaded = [m for m in models if (m.get("status") or {}).get("value") == "loaded"]
            pick = (loaded or models or [None])[0]
            if not pick or not pick.get("id"):
                raise LLMConfigError("Sync-Strata にモデルがありません。アプリでモデルを入れてください。")
            self._model = str(pick["id"])
            return self._model

    def _ask(self, prompt: Prompt) -> MascotResponse:
        model = self._resolve_model()
        resp = self._post_chat(self.build_payload(prompt, model))
        if resp.status_code == 502 and _error_code(resp) == "structured_output_failed":
            # 形式の検証に落ちたときは、形式指定なしでもう一度だけ聞き、こちらで復旧する
            resp = self._post_chat(self.build_payload(prompt, model, structured=False))
        self._check_status(resp)
        return self._parse(resp)

    def _post_chat(self, payload: dict) -> requests.Response:
        attempt = 0
        while True:
            resp = self._send("POST", "/chat/completions", json=payload)
            if resp.status_code in (429, 503) and attempt < self._max_retries:
                attempt += 1
                self._sleep(_retry_delay(resp, attempt))
                continue
            return resp

    def _check_status(self, resp: requests.Response) -> None:
        status = resp.status_code
        if status < 400:
            return
        if status == 429:
            raise LLMRateLimitError("Sync-Strata が混み合っています。しばらく待ってから話しかけてください。")
        if status in (401, 403):
            raise LLMConfigError("Sync-Strata に API キーが要ります。STRATA_API_KEY を確認してください。")
        if status == 404:
            raise LLMConfigError(
                f"Sync-Strata でモデル '{self._model}' が見つかりません。STRATA_MODEL を確認してください。"
            )
        if status == 503:
            raise LLMAPIError("Sync-Strata のエンジンが準備中です。少し待ってから話しかけてください。")
        detail = _error_message(resp)
        raise LLMAPIError(f"Sync-Strata エラー (HTTP {status})" + (f": {detail}" if detail else ""))

    def _parse(self, resp: requests.Response) -> MascotResponse:
        p = self._persona
        try:
            data = resp.json()
        except ValueError as e:
            raise LLMAPIError("Sync-Strata の応答を解釈できませんでした。") from e
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices:
            raise LLMAPIError("Sync-Strata から応答がありませんでした。")
        # reasoning_content (考えている途中の文) は使わず、content だけを返事にする
        text = ((choices[0] or {}).get("message") or {}).get("content") or ""
        if not isinstance(text, str) or not text.strip():
            raise LLMAPIError("Sync-Strata の応答が空でした。")
        return parse_response(text, p.expressions, p.default_expression, p.motions)


def _error_body(resp: requests.Response) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {}
    err = body.get("error") if isinstance(body, dict) else None
    return err if isinstance(err, dict) else {}


def _error_code(resp: requests.Response) -> str:
    err = _error_body(resp)
    return str(err.get("code") or err.get("type") or "")


def _error_message(resp: requests.Response) -> str:
    return str(_error_body(resp).get("message") or "")[:200]


def _retry_delay(resp: requests.Response, attempt: int) -> float:
    header = resp.headers.get("Retry-After") if resp.headers else None
    if header:
        try:
            return min(float(header), 30.0)
        except ValueError:
            pass
    return min(2.0 ** attempt, 30.0)
