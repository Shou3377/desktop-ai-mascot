"""アプリ設定の読み込み (.env と人格設定ファイル)。"""
from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping


def _app_dir() -> Path:
    """ユーザーが編集するファイル (.env, config/, assets/, data/) を置くフォルダ。

    exe (PyInstaller) で動かしているときは exe のあるフォルダ、開発時はプロジェクトのルート。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


PROJECT_ROOT = _app_dir()
# exe に同梱した既定ファイルの場所 (exe 横に config/ が無いときの予備)
BUNDLED_ROOT = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))
# 立ち絵は大きな画像が多いため、既定では高さ 400px に縮小して表示する (0 で原寸)
DEFAULT_AVATAR_HEIGHT = 400


@dataclass(frozen=True)
class Persona:
    name: str
    system_prompt: str
    expressions: tuple[str, ...]
    default_expression: str = "normal"
    motions: tuple[str, ...] = ("idle",)
    default_motion: str = "idle"
    history_turns: int = 20
    trivia_prompt: str = ""
    trivia_notes_prompt: str = ""
    trivia_wikipedia_prompt: str = ""
    lookup_prompt: str = ""
    lookup_result_prompt: str = ""


@dataclass(frozen=True)
class AppConfig:
    llm_provider: str  # "strata" (ローカルの Sync-Strata) または "gemini"
    strata_base_url: str
    strata_model: str
    strata_api_key: str
    strata_timeout: float
    strata_reasoning_effort: str
    strata_reasoning_budget: int
    gemini_api_key: str
    gemini_model: str
    gemini_timeout: float
    send_delay_ms: int
    read_delay_ms: int
    trivia_gap_ms: int
    notes_dirs: tuple[Path, ...]
    notes_exclude: tuple[str, ...]
    notes_max_chars: int
    web_lookup_enabled: bool
    trivia_source: str
    voicevox_base_url: str
    voicevox_speaker_id: int
    voicevox_enabled: bool
    voicevox_speed: float
    voicevox_pitch: float
    avatar_height: int
    database_path: Path
    assets_dir: Path
    persona: Persona = field(repr=False)


class ConfigError(Exception):
    """設定ファイルの内容が不正。"""


def load_persona(path: Path) -> Persona:
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError as e:
        raise ConfigError(f"人格設定ファイルが見つかりません: {path}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"人格設定ファイルの形式が不正です: {e}") from e

    p = data.get("persona", {})
    expressions = tuple(p.get("expressions") or ("normal",))
    default_expression = p.get("default_expression", "normal")
    if default_expression not in expressions:
        expressions = (default_expression, *expressions)
    motions = tuple(p.get("motions") or ("idle",))
    default_motion = p.get("default_motion", "idle")
    if default_motion not in motions:
        motions = (default_motion, *motions)
    name = str(p.get("name", "マスコット"))

    def prompt(key: str) -> str:
        return str(p.get(key, "")).strip().replace("{name}", name)

    return Persona(
        name=name,
        system_prompt=prompt("system_prompt"),
        expressions=expressions,
        default_expression=default_expression,
        motions=motions,
        default_motion=default_motion,
        history_turns=int(p.get("history_turns", 20)),
        trivia_prompt=prompt("trivia_prompt"),
        trivia_notes_prompt=prompt("trivia_notes_prompt"),
        trivia_wikipedia_prompt=prompt("trivia_wikipedia_prompt"),
        lookup_prompt=prompt("lookup_prompt"),
        lookup_result_prompt=prompt("lookup_result_prompt"),
    )


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() not in ("0", "false", "no", "off")


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


LLM_PROVIDERS = ("strata", "gemini")


def _llm_provider(value: str | None) -> str:
    v = (value or "").strip().lower().replace("-", "").replace("_", "")
    if v in ("syncstrata", "strata"):
        return "strata"
    return v if v in LLM_PROVIDERS else "strata"


TRIVIA_SOURCES = ("auto", "notes", "wikipedia", "ai")
# 雑学のネタ元の表示名 (auto は「ノートがあればノート、無ければ AI の知識」)
TRIVIA_SOURCE_LABELS = {"notes": "ノート", "wikipedia": "Wikipedia（ランダムな記事）", "ai": "AI の知識"}


def _trivia_source(value: str | None) -> str:
    v = (value or "").strip().lower()
    return v if v in TRIVIA_SOURCES else "auto"


def _path(value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_config(env: Mapping[str, str] | None = None, load_dotenv_file: bool = True) -> AppConfig:
    """環境変数 (と .env) から設定を作る。env を渡すとテスト用にそれを使う。"""
    if env is None:
        if load_dotenv_file:
            from dotenv import load_dotenv

            load_dotenv(PROJECT_ROOT / ".env")
        env = os.environ

    default_persona = PROJECT_ROOT / "config" / "persona.toml"
    if not default_persona.is_file():
        default_persona = BUNDLED_ROOT / "config" / "persona.toml"
    persona_path = _path(env.get("PERSONA_FILE"), default_persona)
    return AppConfig(
        llm_provider=_llm_provider(env.get("LLM_PROVIDER")),
        strata_base_url=(env.get("STRATA_BASE_URL") or "http://127.0.0.1:8080/v1").strip().rstrip("/"),
        strata_model=(env.get("STRATA_MODEL") or "").strip(),
        strata_api_key=(env.get("STRATA_API_KEY") or "").strip(),
        strata_timeout=_float(env.get("STRATA_TIMEOUT"), 180.0),
        strata_reasoning_effort=(
            "low" if env.get("STRATA_REASONING_EFFORT") is None else env["STRATA_REASONING_EFFORT"]
        ).strip().lower(),
        strata_reasoning_budget=max(0, _int(env.get("STRATA_REASONING_BUDGET"), 1024)),
        gemini_api_key=(env.get("GEMINI_API_KEY") or "").strip(),
        gemini_model=(env.get("GEMINI_MODEL") or "").strip(),
        gemini_timeout=_float(env.get("GEMINI_TIMEOUT"), 30.0),
        send_delay_ms=max(0, _int(env.get("SEND_DELAY_MS"), 2000)),
        read_delay_ms=max(0, _int(env.get("READ_DELAY_MS"), 1000)),
        trivia_gap_ms=max(0, _int(env.get("TRIVIA_GAP_MS"), 1500)),
        notes_dirs=tuple(
            _path(d.strip().strip('"'), PROJECT_ROOT)
            for d in (env.get("NOTES_DIR") or "").split(";")
            if d.strip().strip('"')
        ),
        notes_exclude=tuple(x.strip() for x in (env.get("NOTES_EXCLUDE") or "").split(",") if x.strip()),
        notes_max_chars=max(500, _int(env.get("NOTES_MAX_CHARS"), 4000)),
        web_lookup_enabled=_bool(env.get("WEB_LOOKUP_ENABLED"), True),
        trivia_source=_trivia_source(env.get("TRIVIA_SOURCE")),
        voicevox_base_url=(env.get("VOICEVOX_BASE_URL") or "http://127.0.0.1:50021").rstrip("/"),
        voicevox_speaker_id=_int(env.get("VOICEVOX_SPEAKER_ID"), 1),
        voicevox_enabled=_bool(env.get("VOICEVOX_ENABLED"), True),
        voicevox_speed=_float(env.get("VOICEVOX_SPEED"), 1.0),
        voicevox_pitch=_float(env.get("VOICEVOX_PITCH"), 0.0),
        avatar_height=max(0, _int(env.get("AVATAR_HEIGHT"), DEFAULT_AVATAR_HEIGHT)),
        database_path=_path(env.get("DATABASE_PATH"), PROJECT_ROOT / "data" / "mascot.db"),
        assets_dir=_path(env.get("ASSETS_DIR"), PROJECT_ROOT / "assets" / "png"),
        persona=load_persona(persona_path),
    )
