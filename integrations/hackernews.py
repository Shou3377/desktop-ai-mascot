"""Hacker News を見る。無料・API キー不要。

- トップ記事: 公式 API (https://github.com/HackerNews/API)
- キーワード検索: Algolia の HN Search API (https://hn.algolia.com/api)

記事タイトル等は外部の非信頼データとして扱い、プロンプトでは区切って渡すこと。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import requests

from integrations.http import USER_AGENT, LookupError_

FIREBASE = "https://hacker-news.firebaseio.com/v0"
ALGOLIA = "https://hn.algolia.com/api/v1"


def hn_link(item_id) -> str:
    return f"https://news.ycombinator.com/item?id={item_id}"


def format_story(rank: int, title: str, points, comments, url: str | None, item_id) -> str:
    line = f"{rank}. {title}（{points or 0} points, コメント {comments or 0} 件）"
    if url:
        line += f"\n   記事: {url}"
    return line + f"\n   HN: {hn_link(item_id)}"


class HackerNewsClient:
    def __init__(self, session: requests.Session | None = None, timeout: float = 10.0) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout

    def _get(self, url: str, params: dict | None = None):
        try:
            r = self._session.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=self._timeout)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            raise LookupError_(f"Hacker News に接続できませんでした: {type(e).__name__}") from e

    def top_stories(self, limit: int = 10) -> str:
        ids = (self._get(f"{FIREBASE}/topstories.json") or [])[:limit]
        if not ids:
            return "Hacker News のトップ記事を取得できませんでした。"
        # 記事は 1 件ずつしか取れないので並列に取得する
        with ThreadPoolExecutor(max_workers=8) as pool:
            items = list(pool.map(self._safe_item, ids))
        lines = ["Hacker News のトップ記事（現在のランキング順）"]
        for rank, item in enumerate((i for i in items if i), start=1):
            lines.append(format_story(
                rank, item.get("title", "(無題)"), item.get("score"), item.get("descendants"),
                item.get("url"), item.get("id"),
            ))
        return "\n".join(lines)

    def _safe_item(self, item_id):
        try:
            return self._get(f"{FIREBASE}/item/{item_id}.json")
        except LookupError_:
            return None

    def search(self, query: str, limit: int = 10) -> str:
        query = query.strip()
        if not query:
            return self.top_stories(limit)
        data = self._get(f"{ALGOLIA}/search", {"query": query, "tags": "story", "hitsPerPage": limit})
        hits = (data or {}).get("hits") or []
        if not hits:
            return f"Hacker News で「{query}」に一致する記事は見つかりませんでした。"
        lines = [f"Hacker News で「{query}」を検索した結果（関連度順）"]
        for rank, h in enumerate(hits, start=1):
            date = (h.get("created_at") or "")[:10]
            lines.append(format_story(
                rank, f"{h.get('title', '(無題)')}（{date}）", h.get("points"), h.get("num_comments"),
                h.get("url"), h.get("objectID"),
            ))
        return "\n".join(lines)
