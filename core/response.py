"""AI 応答の構造化データとその検証。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable

from core.lookup import SOURCES as LOOKUP_SOURCES
from core.lookup import LookupRequest

MAX_MESSAGE_LENGTH = 10000


@dataclass(frozen=True)
class MascotResponse:
    message: str
    expression: str
    motion: str | None = None
    topic: str | None = None  # 雑学モードのテーマ名
    lookup: LookupRequest | None = None  # AI が「調べたい」と求めた内容


def response_schema(
    expressions: Iterable[str],
    motions: Iterable[str],
    with_topic: bool = False,
    with_lookup: bool = False,
) -> dict:
    """Gemini の responseSchema (OpenAPI サブセット) を返す。"""
    schema = {
        "type": "OBJECT",
        "properties": {
            "message": {"type": "STRING"},
            "expression": {"type": "STRING", "enum": list(expressions)},
            "motion": {"type": "STRING", "enum": list(motions)},
        },
        "required": ["message", "expression"],
    }
    if with_topic:
        schema["properties"]["topic"] = {"type": "STRING"}
        schema["required"].append("topic")
    if with_lookup:
        schema["properties"]["lookup"] = {
            "type": "OBJECT",
            "properties": {
                "source": {"type": "STRING", "enum": ["none", *LOOKUP_SOURCES]},
                "query": {"type": "STRING"},
            },
            "required": ["source"],
        }
    return schema


def _parse_lookup(value) -> LookupRequest | None:
    if not isinstance(value, dict):
        return None
    source = value.get("source")
    if not isinstance(source, str) or source not in LOOKUP_SOURCES:
        return None  # "none" や未知の値は「調べない」
    query = value.get("query")
    query = query.strip()[:200] if isinstance(query, str) else ""
    if source in ("wikipedia", "hackernews_search") and not query:
        return None
    return LookupRequest(source, query)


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
        data = _find_object(candidate)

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
    topic = data.get("topic")
    topic = topic.strip()[:50] if isinstance(topic, str) and topic.strip() else None
    return MascotResponse(
        message=_clip(message.strip()), expression=expression, motion=motion, topic=topic,
        lookup=_parse_lookup(data.get("lookup")),
    )


def _find_object(text: str) -> dict | None:
    """前後に余計な文字がある JSON (例: {{ ... }} や説明文つき) から、message を持つオブジェクトを探す。

    文法で出力を縛れないローカル LLM は、JSON を二重の波括弧で囲むなど形を崩すことがある。
    """
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict) and "message" in value:
            return value
        start = text.find("{", start + 1)
    return None


def _clip(text: str) -> str:
    return text if len(text) <= MAX_MESSAGE_LENGTH else text[:MAX_MESSAGE_LENGTH] + "…"
