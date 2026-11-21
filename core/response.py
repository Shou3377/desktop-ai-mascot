"""AI 応答の構造化データとその検証。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable

MAX_MESSAGE_LENGTH = 1000


@dataclass(frozen=True)
class MascotResponse:
    message: str
    expression: str
    motion: str | None = None


def response_schema(expressions: Iterable[str], motions: Iterable[str]) -> dict:
    """Gemini の responseSchema (OpenAPI サブセット) を返す。"""
    return {
        "type": "OBJECT",
        "properties": {
            "message": {"type": "STRING"},
            "expression": {"type": "STRING", "enum": list(expressions)},
            "motion": {"type": "STRING", "enum": list(motions)},
        },
        "required": ["message", "expression"],
    }


_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def parse_response(
    raw: str,
    expressions: Iterable[str],
    default_expression: str = "normal",
    motions: Iterable[str] = ("idle",),
) -> MascotResponse:
    """モデル出力を検証して MascotResponse にする。

    JSON として解釈できない場合は全文をメッセージとして扱い、
    未知の表情・モーションはデフォルトへフォールバックする。
    """
    allowed_expr = set(expressions)
    allowed_motion = set(motions)
    text = (raw or "").strip()

    m = _FENCE_RE.match(text)
    candidate = m.group(1) if m else text

    data = None
    try:
        data = json.loads(candidate)
    except (json.JSONDecodeError, TypeError):
        data = None

    if not isinstance(data, dict):
        return MascotResponse(message=_clip(text) or "……", expression=default_expression)

    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        message = "……"
    expression = data.get("expression")
    if not isinstance(expression, str) or expression not in allowed_expr:
        expression = default_expression
    motion = data.get("motion")
    if not isinstance(motion, str) or motion not in allowed_motion:
        motion = None
    return MascotResponse(message=_clip(message.strip()), expression=expression, motion=motion)


def _clip(text: str) -> str:
    return text if len(text) <= MAX_MESSAGE_LENGTH else text[:MAX_MESSAGE_LENGTH] + "…"
