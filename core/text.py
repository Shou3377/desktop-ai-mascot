"""表示用 Markdown から読み上げ用テキストを作り、文単位に分割する。"""
from __future__ import annotations

import re

_CODE_BLOCK = re.compile(r"```.*?(?:```|$)", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`\n]*)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL = re.compile(r"https?://\S+")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+", re.MULTILINE)
_QUOTE = re.compile(r"^\s*>\s?", re.MULTILINE)
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}.*$", re.MULTILINE)
_HR = re.compile(r"^\s*(?:[-*_]\s*){3,}$", re.MULTILINE)
_EMPHASIS = re.compile(r"(\*\*|__|\*|_|~~)(?=\S)(.+?)(?<=\S)\1")
_TABLE_SEP = re.compile(r"[ \t]*\|[ \t]*")
_LEFTOVER = re.compile(r"[*_#`|~<>\\]")
_SPACES = re.compile(r"[ \t　]+")

_SENTENCE_END = re.compile(r"(?<=[。！？!?])")


def to_speech_text(markdown: str) -> str:
    """Markdown から読み上げに不要な記号・コード・URL を取り除く。

    行 (段落・箇条書き) は改行のまま残し、分割の手がかりにする。
    """
    t = markdown.replace("\r\n", "\n")
    t = _CODE_BLOCK.sub("\n", t)
    t = _INLINE_CODE.sub(r"\1", t)
    t = _IMAGE.sub(r"\1", t)
    t = _LINK.sub(r"\1", t)
    t = _URL.sub("", t)
    t = _TABLE_RULE.sub("", t)
    t = _HR.sub("", t)
    t = _HEADING.sub("", t)
    t = _LIST_MARK.sub("", t)
    t = _QUOTE.sub("", t)
    for _ in range(2):  # **_入れ子_** に対応
        t = _EMPHASIS.sub(r"\2", t)
    t = _TABLE_SEP.sub("、", t)
    t = _LEFTOVER.sub("", t)
    lines = [_SPACES.sub(" ", line).strip(" 、") for line in t.split("\n")]
    return "\n".join(line for line in lines if line)


def split_sentences(text: str, max_len: int = 120, min_len: int = 4) -> list[str]:
    """読み上げ単位に分割する。

    文末記号と改行で区切り、短すぎる断片は次と結合し、長すぎる文は読点で分ける。
    最初の 1 文が早く合成できるほど、喋り始めるまでの待ち時間が短くなる。
    """
    pieces: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line[-1] not in "。！？!?":
            line += "。"  # 見出し・箇条書きなどの行末で息継ぎさせる
        for s in _SENTENCE_END.split(line):
            s = s.strip()
            if not s:
                continue
            while len(s) > max_len:
                cut = s.rfind("、", 0, max_len)
                cut = cut + 1 if cut > 0 else max_len
                pieces.append(s[:cut])
                s = s[cut:].strip()
            if s:
                pieces.append(s)

    merged: list[str] = []
    buf = ""
    for p in pieces:
        buf += p
        if len(buf) >= min_len:
            merged.append(buf)
            buf = ""
    if buf:
        if merged and len(merged[-1]) + len(buf) <= max_len:
            merged[-1] += buf
        else:
            merged.append(buf)
    return merged
