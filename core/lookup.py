"""AI が求めた調べもの (Wikipedia / Hacker News) を実行する。

AI の返事に含まれる lookup 要求 {source, query} は、ここで定義した許可済みの
source だけを受け付ける。モデルの出力を URL やコマンドとして直接実行はしない。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from integrations.http import LookupError_

# AI が指定できる調べものの種類 → 表示名
SOURCES = {
    "wikipedia": "Wikipedia",
    "hackernews_top": "Hacker News のトップ記事",
    "hackernews_search": "Hacker News",
}
MAX_RESULT_CHARS = 6000


@dataclass(frozen=True)
class LookupRequest:
    source: str
    query: str = ""

    @property
    def label(self) -> str:
        name = SOURCES.get(self.source, self.source)
        return f"{name}で「{self.query}」" if self.query and self.source != "hackernews_top" else name


@dataclass(frozen=True)
class LookupResult:
    request: LookupRequest
    text: str
    ok: bool = True


class _Wikipedia(Protocol):
    def lookup(self, query: str) -> str: ...


class _HackerNews(Protocol):
    def top_stories(self, limit: int = 10) -> str: ...

    def search(self, query: str, limit: int = 10) -> str: ...


class WebLookup:
    def __init__(self, wikipedia: _Wikipedia, hackernews: _HackerNews) -> None:
        self._wikipedia = wikipedia
        self._hackernews = hackernews

    def run(self, request: LookupRequest) -> LookupResult:
        """調べものを実行する。失敗しても例外にせず、失敗した旨を結果として返す。"""
        try:
            if request.source == "wikipedia":
                text = self._wikipedia.lookup(request.query)
            elif request.source == "hackernews_top":
                text = self._hackernews.top_stories()
            elif request.source == "hackernews_search":
                text = self._hackernews.search(request.query)
            else:
                return LookupResult(request, f"「{request.source}」では調べられません。", ok=False)
        except LookupError_ as e:
            return LookupResult(request, f"{request.label}を調べようとしましたが失敗しました: {e}", ok=False)
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "\n…(以下省略)"
        return LookupResult(request, text)


def default_web_lookup() -> WebLookup:
    from integrations.hackernews import HackerNewsClient
    from integrations.wikipedia import WikipediaClient

    return WebLookup(WikipediaClient(), HackerNewsClient())
