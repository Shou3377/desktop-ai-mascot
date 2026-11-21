"""Wikipedia (MediaWiki Action API) で調べる。無料・API キー不要。

取得した本文は外部の非信頼データとして扱い、プロンプトでは区切って渡すこと。
"""
from __future__ import annotations

import requests

from integrations.http import USER_AGENT, LookupError_


class WikipediaClient:
    def __init__(
        self,
        lang: str = "ja",
        session: requests.Session | None = None,
        timeout: float = 10.0,
        max_chars: int = 2500,
    ) -> None:
        self._api = f"https://{lang}.wikipedia.org/w/api.php"
        self._session = session or requests.Session()
        self._timeout = timeout
        self._max_chars = max_chars

    def _get(self, params: dict) -> dict:
        try:
            r = self._session.get(
                self._api, params={**params, "format": "json"},
                headers={"User-Agent": USER_AGENT}, timeout=self._timeout,
            )
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            raise LookupError_(f"Wikipedia に接続できませんでした: {type(e).__name__}") from e

    def random_article(self, candidates: int = 10, min_chars: int = 300) -> dict | None:
        """ランダムな記事を 1 つ返す: {"title", "url", "text"}。見つからなければ None。

        ランダムな記事は書きかけ (スタブ) や曖昧さ回避が多いため、候補を複数取って
        曖昧さ回避・一覧記事を除き、本文の長い記事を選ぶ。
        """
        data = self._get({
            "action": "query", "generator": "random", "grnnamespace": 0, "grnlimit": candidates,
            "prop": "info|pageprops", "ppprop": "disambiguation",
        })
        pages = [
            p for p in ((data.get("query") or {}).get("pages") or {}).values()
            if "disambiguation" not in (p.get("pageprops") or {})
            and not any(word in p.get("title", "") for word in ("一覧", "年表"))
        ]
        pages.sort(key=lambda p: p.get("length", 0), reverse=True)
        for page in pages[:3]:
            detail = self._get({
                "action": "query", "prop": "extracts|info", "inprop": "url", "explaintext": 1,
                "exchars": self._max_chars, "pageids": page["pageid"],
            })
            info = next(iter(((detail.get("query") or {}).get("pages") or {}).values()), {})
            text = (info.get("extract") or "").strip()
            if len(text) >= min_chars:
                return {"title": info.get("title", page.get("title", "")), "url": info.get("fullurl", ""), "text": text}
        return None

    def lookup(self, query: str) -> str:
        """検索して、最も関連する記事の冒頭と、ほかの候補の題名をテキストで返す。"""
        query = query.strip()
        if not query:
            raise LookupError_("調べる言葉が空です。")
        hits = self._get({"action": "query", "list": "search", "srsearch": query, "srlimit": 5})
        results = (hits.get("query") or {}).get("search") or []
        if not results:
            return f"Wikipedia で「{query}」に一致する記事は見つかりませんでした。"
        title = results[0]["title"]
        data = self._get({
            "action": "query", "prop": "extracts|info", "inprop": "url", "explaintext": 1,
            "exchars": self._max_chars, "titles": title, "redirects": 1,
        })
        pages = (data.get("query") or {}).get("pages") or {}
        page = next(iter(pages.values()), {})
        lines = [
            f"Wikipedia 記事「{page.get('title', title)}」",
            f"URL: {page.get('fullurl', '')}",
            "",
            (page.get("extract") or "(本文を取得できませんでした)").strip(),
        ]
        others = [r["title"] for r in results[1:]]
        if others:
            lines += ["", "関連する記事: " + "、".join(others)]
        return "\n".join(lines)
