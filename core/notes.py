"""雑学の根拠にするローカルノート (Obsidian 等の Markdown) の読み込み。

ノート本文は外部の非信頼データとして扱い、プロンプトでは区切って渡すこと。
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

DEFAULT_EXTENSIONS = (".md", ".txt")
MIN_NOTE_CHARS = 100

_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
_MERMAID = re.compile(r"```mermaid.*?```", re.DOTALL)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_OBSIDIAN_COMMENT = re.compile(r"%%.*?%%", re.DOTALL)
_EMBED = re.compile(r"!\[\[[^\]]*\]\]")
_WIKILINK_ALIAS = re.compile(r"\[\[[^\]|]*\|([^\]]*)\]\]")
_WIKILINK = re.compile(r"\[\[([^\]#|]*)(?:#[^\]]*)?\]\]")
_BLANK_LINES = re.compile(r"\n{3,}")
_HEADING_LINE = re.compile(r"^#{1,6}\s")


@dataclass(frozen=True)
class NoteExcerpt:
    path: str  # ノートフォルダからの相対パス (表示・重複回避用)
    title: str
    text: str  # Gemini に渡す抜粋

    @property
    def label(self) -> str:
        p = self.path
        return p[: -len(Path(p).suffix)] if Path(p).suffix else p


def clean_note(text: str) -> str:
    """frontmatter・図・コメント・Obsidian 記法を取り除く。"""
    t = text.replace("\r\n", "\n").lstrip("﻿")
    t = _FRONTMATTER.sub("", t)
    t = _MERMAID.sub("", t)
    t = _HTML_COMMENT.sub("", t)
    t = _OBSIDIAN_COMMENT.sub("", t)
    t = _EMBED.sub("", t)
    t = _WIKILINK_ALIAS.sub(r"\1", t)
    t = _WIKILINK.sub(r"\1", t)
    return _BLANK_LINES.sub("\n\n", t).strip()


def split_sections(text: str) -> list[str]:
    """見出し行の手前で分割する (コードブロック内の # は見出し扱いしない)。"""
    sections: list[list[str]] = [[]]
    in_code = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        if not in_code and _HEADING_LINE.match(line) and any(s.strip() for s in sections[-1]):
            sections.append([])
        sections[-1].append(line)
    return ["\n".join(s).strip() for s in sections if "\n".join(s).strip()]


def make_excerpt(text: str, max_chars: int, rng: random.Random) -> str:
    """長いノートは、ランダムな位置から連続した節を max_chars まで切り出す。"""
    if len(text) <= max_chars:
        return text
    sections = split_sections(text)
    start = rng.randrange(len(sections))
    parts: list[str] = []
    size = 0
    for sec in sections[start:]:
        if parts and size + len(sec) > max_chars:
            break
        parts.append(sec)
        size += len(sec) + 2
    excerpt = "\n\n".join(parts)
    return excerpt if len(excerpt) <= max_chars else excerpt[:max_chars] + "…"


class NoteLibrary:
    def __init__(
        self,
        root: Path,
        exclude: Iterable[str] = (),
        extensions: Sequence[str] = DEFAULT_EXTENSIONS,
        max_chars: int = 4000,
        rng: random.Random | None = None,
    ) -> None:
        self.root = Path(root)
        self._exclude = {e.strip().lower() for e in exclude if e.strip()}
        self._extensions = tuple(e.lower() for e in extensions)
        self._max_chars = max(500, max_chars)
        self._rng = rng or random.Random()

    def list_notes(self) -> list[Path]:
        """対象ノートの一覧 (毎回走査するので、ノートの追加・削除がすぐ反映される)。"""
        if not self.root.is_dir():
            return []
        notes = []
        for path in self.root.rglob("*"):
            rel = path.relative_to(self.root)
            if any(part.startswith(".") or part.lower() in self._exclude for part in rel.parts[:-1]):
                continue
            if path.is_file() and path.suffix.lower() in self._extensions and not path.name.startswith("."):
                notes.append(path)
        return sorted(notes)

    def pick(self, avoid: Iterable[str] = ()) -> NoteExcerpt | None:
        """ノートを 1 つランダムに選んで抜粋を返す。avoid の相対パスはなるべく避ける。

        使えるノートが無ければ None。
        """
        notes = self.list_notes()
        avoid_set = set(avoid)
        fresh = [p for p in notes if self._rel(p) not in avoid_set]
        candidates = fresh or notes
        self._rng.shuffle(candidates)
        for path in candidates[:20]:
            excerpt = self._load(path)
            if excerpt is not None:
                return excerpt
        return None

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _load(self, path: Path) -> NoteExcerpt | None:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        text = clean_note(raw)
        if len(text) < MIN_NOTE_CHARS:
            return None
        return NoteExcerpt(self._rel(path), path.stem, make_excerpt(text, self._max_chars, self._rng))
