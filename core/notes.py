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
    """雑学の根拠にする文章の抜粋 (ローカルノート、または Wikipedia の記事)。"""

    path: str  # ノートフォルダからの相対パス (表示・重複回避用)。Wikipedia なら "wikipedia:記事名"
    title: str
    text: str  # Gemini に渡す抜粋
    kind: str = "note"  # "note" または "wikipedia"
    url: str = ""  # 出典の URL (Wikipedia のとき)

    @property
    def label(self) -> str:
        if self.kind == "wikipedia":
            return self.title
        p = self.path
        return p[: -len(Path(p).suffix)] if Path(p).suffix else p

    @classmethod
    def from_wikipedia(cls, article: dict) -> "NoteExcerpt":
        return cls(f"wikipedia:{article['title']}", article["title"], article["text"], "wikipedia", article.get("url", ""))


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
    """1 つ以上のノートフォルダからノートを選ぶ。

    複数フォルダのときは、まずフォルダを均等に選んでからノートを選ぶ
    (ノート数の多いフォルダばかりにならないように)。
    ノートの識別子 (path) は、フォルダが 1 つなら相対パス、複数なら「フォルダ名/相対パス」。
    """

    def __init__(
        self,
        roots: Path | str | Sequence[Path | str],
        exclude: Iterable[str] = (),
        extensions: Sequence[str] = DEFAULT_EXTENSIONS,
        max_chars: int = 4000,
        rng: random.Random | None = None,
    ) -> None:
        if isinstance(roots, (str, Path)):
            roots = [roots]
        self.roots = [Path(r) for r in roots]
        self._prefixes = self._make_prefixes(self.roots)
        self._exclude = {e.strip().lower() for e in exclude if e.strip()}
        self._extensions = tuple(e.lower() for e in extensions)
        self._max_chars = max(500, max_chars)
        self._rng = rng or random.Random()

    @property
    def root(self) -> Path:
        return self.roots[0]

    def describe(self) -> str:
        return "; ".join(str(r) for r in self.roots)

    @staticmethod
    def _make_prefixes(roots: list[Path]) -> list[str]:
        if len(roots) == 1:
            return [""]
        names = [r.name or str(r) for r in roots]
        prefixes = []
        for i, name in enumerate(names):
            # 同名フォルダ (例: 別の場所の notes) は親フォルダ名で区別する
            if names.count(name) > 1:
                name = f"{roots[i].parent.name}-{name}"
            prefixes.append(name + "/")
        return prefixes

    def _scan(self, root: Path) -> list[Path]:
        if not root.is_dir():
            return []
        notes = []
        for path in root.rglob("*"):
            rel = path.relative_to(root)
            if any(part.startswith(".") or part.lower() in self._exclude for part in rel.parts[:-1]):
                continue
            if path.is_file() and path.suffix.lower() in self._extensions and not path.name.startswith("."):
                notes.append(path)
        return sorted(notes)

    def list_notes(self) -> list[Path]:
        """全フォルダの対象ノート (毎回走査するので、ノートの追加・削除がすぐ反映される)。"""
        return [p for root in self.roots for p in self._scan(root)]

    def pick(self, avoid: Iterable[str] = ()) -> NoteExcerpt | None:
        """ノートを 1 つランダムに選んで抜粋を返す。avoid の識別子はなるべく避ける。

        使えるノートが無ければ None。
        """
        avoid_set = set(avoid)
        groups = [(i, self._scan(root)) for i, root in enumerate(self.roots)]
        groups = [(i, notes) for i, notes in groups if notes]
        self._rng.shuffle(groups)
        # 避けたいノート以外が残っているフォルダを優先する
        groups.sort(key=lambda g: all(self._id(g[0], p) in avoid_set for p in g[1]))
        for i, notes in groups:
            fresh = [p for p in notes if self._id(i, p) not in avoid_set]
            candidates = fresh or notes
            self._rng.shuffle(candidates)
            for path in candidates[:20]:
                excerpt = self._load(i, path)
                if excerpt is not None:
                    return excerpt
        return None

    def _id(self, index: int, path: Path) -> str:
        return self._prefixes[index] + path.relative_to(self.roots[index]).as_posix()

    def _load(self, index: int, path: Path) -> NoteExcerpt | None:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        text = clean_note(raw)
        if len(text) < MIN_NOTE_CHARS:
            return None
        return NoteExcerpt(self._id(index, path), path.stem, make_excerpt(text, self._max_chars, self._rng))
